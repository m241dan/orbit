import asyncio
import contextlib
import json
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any, Self

from orbit.agent.application.ports import ProcessInput, RunningProcess
from orbit.agent.external.cli_turns import StderrTail
from orbit.execution.cancelling import stop


class AcpError(Exception):
    def __init__(self, code: int, message: str, data: dict[str, Any]) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


class AcpClosed(Exception):
    """Raised when the agent's stdout ends before it answers a request, or it can no longer be
    written to."""


def parse_line(raw: bytes) -> dict[str, Any] | None:
    try:
        message = json.loads(raw)
    except ValueError:
        return None
    return message if isinstance(message, dict) else None


def parse_error(error: Any) -> AcpError:
    fields = error if isinstance(error, dict) else {}
    code = fields.get("code")
    data = fields.get("data")
    return AcpError(
        code=code if isinstance(code, int) else 0,
        message=str(fields.get("message", "")),
        data=data if isinstance(data, dict) else {},
    )


def is_well_formed_option(option: Any) -> bool:
    return (
        isinstance(option, dict)
        and isinstance(option.get("kind"), str)
        and isinstance(option.get("optionId"), str)
    )


def choose_rejection(params: dict[str, Any]) -> dict[str, Any]:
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
    def __init__(self, stdin: ProcessInput, stdout: asyncio.StreamReader) -> None:
        self._stdin = stdin
        self._stdout = stdout
        self._write_lock = asyncio.Lock()
        self._next_id = 1
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._notifications: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._closed = False
        self._stderr_tail = StderrTail()

    @classmethod
    @contextlib.asynccontextmanager
    async def open(cls, process: RunningProcess) -> AsyncIterator[Self]:
        """A connection over ``process``'s piped stdin and stdout, which stops reading its stdout
        and stderr when this is left."""
        assert process.stdin and process.stdout
        connection = cls(process.stdin, process.stdout)
        reader = asyncio.create_task(connection._read())
        drain = asyncio.create_task(connection._stderr_tail.drain(process.stderr))
        try:
            yield connection
        finally:
            try:
                await stop(reader)
            finally:
                await stop(drain)

    def read_stderr(self) -> str:
        return self._stderr_tail.read()

    async def request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        """The ``result`` of the agent's response. Raises :class:`AcpError` when the agent answers
        with an error, and :class:`AcpClosed` when the connection closes first."""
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
        """Send the notification ``method`` with ``params``. Raises :class:`AcpClosed` when the
        connection has closed."""
        if self._closed:
            raise AcpClosed(f"The agent's output ended before {method} could be sent")
        await self._write({"method": method, "params": params})

    async def cancel(
        self, session_id: str, pending: asyncio.Future[dict[str, Any]], grace: timedelta
    ) -> dict[str, Any] | None:
        """The result of the ``session/prompt`` request ``pending`` once ``session/cancel`` is
        sent, or ``None`` when it fails or doesn't finish within ``grace``. To get the agent's
        ``{"stopReason": "cancelled"}``, await ``pending`` through :func:`asyncio.shield`.
        """
        with contextlib.suppress(AcpClosed):
            await self.notify("session/cancel", {"sessionId": session_id})
        done, _ = await asyncio.wait({pending}, timeout=grace.total_seconds())
        if not done or pending.cancelled() or isinstance(pending.exception(), AcpError | AcpClosed):
            return None
        return pending.result()

    async def read_messages(self) -> AsyncIterator[dict[str, Any]]:
        """The notifications the agent sends, and the permission requests it was refused, until
        its stdout ends."""
        while (message := await self._notifications.get()) is not None:
            yield message
        self._notifications.put_nowait(None)

    async def _write(self, message: dict[str, Any]) -> None:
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
        try:
            async for raw in self._stdout:
                message = parse_line(raw)
                if message is not None:
                    await self._route(message)
        finally:
            self._close()

    async def _route(self, message: dict[str, Any]) -> None:
        if "method" not in message:
            self._settle(message)
        elif "id" not in message:
            self._notifications.put_nowait(message)
        else:
            await self._answer(message)

    async def _answer(self, request: dict[str, Any]) -> None:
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
        self._closed = True
        waiting = [response for response in self._pending.values() if not response.done()]
        for response in waiting:
            response.set_exception(AcpClosed("The agent's output ended before it answered"))
        self._notifications.put_nowait(None)
