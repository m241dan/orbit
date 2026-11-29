"""A client of the Agent Client Protocol (ACP): JSON-RPC 2.0 over an agent process's stdin and
stdout, sending requests and notifications and receiving the agent's notifications. It knows
nothing of any one agent."""

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any, Self

from orbit.execution.cancelling import stop

# How much of the end of the agent's stderr a connection keeps.
STDERR_TAIL = 64 * 1024


class AcpError(Exception):
    """The agent answered a request with an error: its ``code``, ``message`` and ``data`` (the
    error's ``data`` object, or empty)."""

    def __init__(self, code: int, message: str, data: dict[str, Any]) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


class AcpClosed(Exception):
    """The agent's stdout ended before it answered a request, or it can no longer be written
    to."""


def parse_line(raw: bytes) -> dict[str, Any] | None:
    """The JSON object on the line ``raw``, or ``None`` when it holds none."""
    try:
        message = json.loads(raw)
    except ValueError:
        return None
    return message if isinstance(message, dict) else None


def parse_error(error: Any) -> AcpError:
    """The error a JSON-RPC response's ``error`` member stands for."""
    fields = error if isinstance(error, dict) else {}
    code = fields.get("code")
    data = fields.get("data")
    return AcpError(
        code=code if isinstance(code, int) else 0,
        message=str(fields.get("message", "")),
        data=data if isinstance(data, dict) else {},
    )


def is_well_formed_option(option: Any) -> bool:
    """Whether ``option`` is a permission option whose ``kind`` and ``optionId`` are strings."""
    return (
        isinstance(option, dict)
        and isinstance(option.get("kind"), str)
        and isinstance(option.get("optionId"), str)
    )


def choose_rejection(params: dict[str, Any]) -> dict[str, Any]:
    """The reply to a ``session/request_permission`` with ``params``: the option whose kind is
    ``reject_once`` selected, failing that ``reject_always``, and cancelled with neither. An
    option whose ``kind`` or ``optionId`` isn't a string counts as absent."""
    options = params.get("options")
    kinds = {
        option["kind"]: option["optionId"]
        for option in (options if isinstance(options, list) else [])
        if is_well_formed_option(option)
    }
    chosen = kinds.get("reject_once") or kinds.get("reject_always")
    outcome = {"outcome": "selected", "optionId": chosen} if chosen else {"outcome": "cancelled"}
    return {"outcome": outcome}


class AcpConnection:
    """A JSON-RPC 2.0 connection to an ACP agent, writing to its ``stdin`` and reading from its
    ``stdout``, keeping the tail of its stderr. Open one with :meth:`open`."""

    def __init__(self, stdin: asyncio.StreamWriter, stdout: asyncio.StreamReader) -> None:
        self._stdin = stdin
        self._stdout = stdout
        self._write_lock = asyncio.Lock()
        self._next_id = 1
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        # The agent's notifications, then None once its stdout has ended.
        self._notifications: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._closed = False
        self._stderr_tail = b""

    @classmethod
    @contextlib.asynccontextmanager
    async def open(cls, process: asyncio.subprocess.Process) -> AsyncIterator[Self]:
        """A connection over ``process``'s stdin and stdout, both piped, reading its stdout, and
        draining its stderr when that's piped too, until this is left."""
        assert process.stdin and process.stdout
        connection = cls(process.stdin, process.stdout)
        reader = asyncio.create_task(connection._read())
        drain = asyncio.create_task(connection._drain(process.stderr))
        try:
            yield connection
        finally:
            try:
                await stop(reader)
            finally:
                await stop(drain)

    def read_stderr(self) -> str:
        """The last of what the agent has written to its stderr, at most :data:`STDERR_TAIL`
        bytes of it, decoded and stripped; empty when its stderr isn't piped."""
        return self._stderr_tail.decode(errors="replace").strip()

    async def request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        """The ``result`` of the agent's response to the request ``method`` with ``params``.

        Raises :class:`AcpError` when the agent answers with an error, and :class:`AcpClosed`
        when its stdout ends first or it can no longer be written to.
        """
        if self._closed:
            raise AcpClosed(f"The agent's output ended before it answered {method}")
        request_id = self._next_id
        self._next_id += 1
        response: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = response
        try:
            await self._write({"id": request_id, "method": method, "params": params})
            return await response
        finally:
            self._pending.pop(request_id, None)

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        """Send the notification ``method`` with ``params``.

        Raises :class:`AcpClosed` when the agent's stdout has ended or it can no longer be
        written to.
        """
        if self._closed:
            raise AcpClosed(f"The agent's output ended before {method} could be sent")
        await self._write({"method": method, "params": params})

    async def cancel(
        self, session_id: str, pending: asyncio.Future[dict[str, Any]], grace: timedelta
    ) -> dict[str, Any] | None:
        """The result of the ``session/prompt`` request ``pending`` once ``session/cancel`` has
        been sent for ``session_id``, or ``None`` when it doesn't finish within ``grace``, ends
        in :class:`AcpError` or :class:`AcpClosed`, or was cancelled.

        It never stops the agent, and waits in whatever task runs it, so it can be shielded from
        a caller being cancelled. A caller awaiting ``pending`` cancels it when cancelled itself,
        and its request then stops waiting for the response; to get the agent's
        ``{"stopReason": "cancelled"}``, await ``pending`` through :func:`asyncio.shield`.
        """
        # An agent that can't take the cancel has exited, which ends ``pending`` too.
        with contextlib.suppress(AcpClosed):
            await self.notify("session/cancel", {"sessionId": session_id})
        done, _ = await asyncio.wait({pending}, timeout=grace.total_seconds())
        if not done or pending.cancelled() or isinstance(pending.exception(), AcpError | AcpClosed):
            return None
        return pending.result()

    async def read_messages(self) -> AsyncIterator[dict[str, Any]]:
        """The notifications the agent sends, and the permission requests it was refused, in the
        order they arrive, until its stdout ends."""
        while (message := await self._notifications.get()) is not None:
            yield message
        # Leave the end for any later reader too.
        self._notifications.put_nowait(None)

    async def _write(self, message: dict[str, Any]) -> None:
        """Write ``message`` as one JSON-RPC line, never interleaved with another.

        Raises :class:`AcpClosed` when the agent can no longer be written to.
        """
        line = json.dumps({"jsonrpc": "2.0", **message}) + "\n"
        async with self._write_lock:
            try:
                self._stdin.write(line.encode())
                await self._stdin.drain()
            except ConnectionError as error:
                raise AcpClosed(
                    f"The agent can't be sent {message.get('method', 'a reply')}"
                ) from error

    async def _read(self) -> None:
        """Route each message on the agent's stdout until it ends, then close the connection."""
        try:
            async for raw in self._stdout:
                message = parse_line(raw)
                if message is not None:
                    await self._route(message)
        finally:
            self._close()

    async def _drain(self, stderr: asyncio.StreamReader | None) -> None:
        """Read ``stderr`` until it ends, keeping only its tail, so the agent never blocks
        writing to it."""
        if stderr is None:
            return
        while chunk := await stderr.read(STDERR_TAIL):
            self._stderr_tail = (self._stderr_tail + chunk)[-STDERR_TAIL:]

    async def _route(self, message: dict[str, Any]) -> None:
        """Queue a notification, settle the request a response answers, or answer the agent's
        own request."""
        if "method" not in message:
            self._settle(message)
        elif "id" not in message:
            self._notifications.put_nowait(message)
        else:
            await self._answer(message)

    async def _answer(self, request: dict[str, Any]) -> None:
        """Reject a permission ``request``, queueing it too, or answer any other request that its
        method isn't found. A reply the agent can no longer take is dropped."""
        method = request["method"]
        if method == "session/request_permission":
            self._notifications.put_nowait(request)
            params = request.get("params")
            reply = {"result": choose_rejection(params if isinstance(params, dict) else {})}
        else:
            reply = {"error": {"code": -32601, "message": f"Method not found: {method}"}}
        with contextlib.suppress(AcpClosed):
            await self._write({"id": request["id"], **reply})

    def _settle(self, response: dict[str, Any]) -> None:
        """Settle the waiting request ``response`` answers, if there is one."""
        request_id = response.get("id")
        waiting = self._pending.pop(request_id, None) if isinstance(request_id, int) else None
        if waiting is None or waiting.done():
            return
        if "error" in response:
            waiting.set_exception(parse_error(response["error"]))
        else:
            result = response.get("result")
            waiting.set_result(result if isinstance(result, dict) else {})

    def _close(self) -> None:
        """Fail every request still waiting with :class:`AcpClosed`, and end the messages."""
        self._closed = True
        waiting = [response for response in self._pending.values() if not response.done()]
        for response in waiting:
            response.set_exception(AcpClosed("The agent's output ended before it answered"))
        self._notifications.put_nowait(None)
