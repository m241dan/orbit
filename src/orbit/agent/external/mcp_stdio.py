import asyncio
import contextlib
import os
from collections.abc import Mapping, Sequence
from datetime import timedelta
from pathlib import Path

import anyio
from anyio.streams.memory import MemoryObjectReceiveStream, MemoryObjectSendStream
from mcp.client.session import ClientSession
from mcp.shared.message import SessionMessage
from mcp.types import jsonrpc_message_adapter

from orbit.agent.application.ports import UpstreamFailed, UpstreamSession
from orbit.agent.domain.mcp_servers import McpServer
from orbit.agent.external.mcp_client import EXIT_GRACE, ClientConnection
from orbit.agent.external.processes import spawned, start_failure

MCP_DIR = "mcp"

INHERITED = ("PATH", "HOME")

MAX_MCP_LINE_BYTES = 16 * 1024 * 1024


def find_mcp_folder(state_dir: Path, workspace_id: str) -> Path:
    return state_dir / MCP_DIR / workspace_id


class StdioConnector:
    def __init__(self, environ: Mapping[str, str] = os.environ) -> None:
        self._inherited = {name: environ[name] for name in INHERITED if name in environ}

    async def open(
        self, server: McpServer, cwd: str, env: Mapping[str, str], headers: Mapping[str, str]
    ) -> UpstreamSession:
        """A connection to ``server``, started in ``cwd``, made if it's missing, with ``env``
        over the variables it inherits. Raises :class:`UpstreamFailed` if it has no command, or
        can't be started or initialised."""
        if server.command is None:
            raise UpstreamFailed("it's reached by a url, not a command")
        session = StdioSession(server.command, cwd, {**self._inherited, **env}, server.timeout)
        await session.start()
        return session


class StdioSession(ClientConnection):
    """A connection to the server ``command`` starts, whose whole process group is stopped when
    the connection closes, as :func:`~orbit.agent.external.processes.spawned` stops agents."""

    def __init__(
        self, command: Sequence[str], cwd: str, env: Mapping[str, str], timeout: timedelta
    ) -> None:
        super().__init__(timeout)
        self._command = command
        self._cwd = cwd
        self._env = dict(env)

    async def _serve(self) -> str:
        try:
            await asyncio.to_thread(os.makedirs, self._cwd, exist_ok=True)
            async with spawned(
                self._command,
                cwd=self._cwd,
                env=self._env,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                limit=MAX_MCP_LINE_BYTES,
            ) as process:
                return await self._speak_with(process)
        except OSError as exc:
            raise UpstreamFailed(start_failure(self._command, self._cwd, exc)) from None

    async def _speak_with(self, process: asyncio.subprocess.Process) -> str:
        assert process.stdin is not None and process.stdout is not None
        incoming, received = anyio.create_memory_object_stream[SessionMessage | Exception](0)
        outgoing, sent = anyio.create_memory_object_stream[SessionMessage](0)
        pipes = [
            asyncio.ensure_future(_read(process.stdout, incoming)),
            asyncio.ensure_future(_write(sent, process.stdin)),
        ]
        try:
            async with ClientSession(
                received, outgoing, read_timeout_seconds=self._timeout.total_seconds()
            ) as session:
                await self._initialise(session, lambda: _exit(process))
                status = await process.wait()
        finally:
            for pipe in pipes:
                pipe.cancel()
            await asyncio.gather(*pipes, return_exceptions=True)
        return _word_exited(status)


async def _read(
    stdout: asyncio.StreamReader, incoming: MemoryObjectSendStream[SessionMessage | Exception]
) -> None:
    async with incoming:
        while line := await stdout.readline():
            await incoming.send(_parse_message(line))


async def _write(
    sent: MemoryObjectReceiveStream[SessionMessage], stdin: asyncio.StreamWriter
) -> None:
    with contextlib.suppress(OSError):
        async with sent:
            async for message in sent:
                encoded = message.message.model_dump_json(by_alias=True, exclude_unset=True)
                stdin.write(encoded.encode() + b"\n")
                await stdin.drain()


def _parse_message(line: bytes) -> SessionMessage | Exception:
    try:
        return SessionMessage(jsonrpc_message_adapter.validate_json(line, by_name=False))
    except ValueError as exc:
        return exc


def _word_exited(status: int) -> str:
    return f"it exited with status {status}"


async def _exit(process: asyncio.subprocess.Process) -> UpstreamFailed | None:
    try:
        status = await asyncio.wait_for(process.wait(), EXIT_GRACE.total_seconds())
    except TimeoutError:
        return None
    return UpstreamFailed(_word_exited(status))
