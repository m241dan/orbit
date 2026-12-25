import asyncio
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Sequence
from datetime import timedelta
from typing import Any

from mcp.client.session import ClientSession
from mcp.shared.exceptions import MCPError
from mcp.types import (
    CONNECTION_CLOSED,
    REQUEST_TIMEOUT,
    ContentBlock,
    PaginatedRequestParams,
    TextContent,
    Tool,
)
from pydantic import ValidationError

from orbit.agent.application.ports import Reply, UpstreamFailed
from orbit.agent.domain.mcp_proxy import UpstreamTool
from orbit.agent.domain.refusals import reason
from orbit.execution.cancelling import stop_all

MAX_TOOL_PAGES = 100

CLOSED = "the connection to it was closed"

UNREADABLE = "it sent a reply orbit can't read"

EXIT_GRACE = timedelta(seconds=1)

type Exited = Callable[[], Awaitable[UpstreamFailed | None]]
"""Why the server stopped serving, given a moment to; ``None`` if it hasn't."""


class ClientConnection(ABC):
    def __init__(self, timeout: timedelta) -> None:
        self._timeout = timeout
        self._ready: asyncio.Future[ClientSession] = asyncio.get_running_loop().create_future()
        self._serving: asyncio.Task[str] | None = None

    async def start(self) -> None:
        """Start serving and initialise the connection. Raises :class:`UpstreamFailed` if it
        can't; cancelled, serving is stopped."""
        serving = self._serving = asyncio.ensure_future(self._serve())
        waits: set[asyncio.Future[Any]] = {self._ready, serving}
        try:
            await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
        except asyncio.CancelledError:
            await stop_all([serving])
            raise
        if not self._ready.done():
            raise self._explain_stopped()

    async def list_tools(self) -> tuple[UpstreamTool, ...]:
        """The tools the server offers, up to :data:`MAX_TOOL_PAGES` pages of them. Raises
        :class:`UpstreamFailed` if the server fails, answers with an error, or answers with a
        list that can't be read."""
        try:
            tools = await self._list_pages(None, MAX_TOOL_PAGES)
        except MCPError as exc:
            raise await self._explain_error(exc, self._await_stopped) from None
        except ValidationError:
            raise UpstreamFailed(UNREADABLE) from None
        return tuple(_convert_tool(tool) for tool in tools)

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Reply:
        """The server's answer to a call to ``name`` with ``arguments``, an error if the tool,
        or the server, says the call is one. Raises :class:`UpstreamFailed` if the server
        fails, or answers with a result that can't be read."""
        session = self._ready.result()
        try:
            result = await session.call_tool(name, arguments)
        except MCPError as exc:
            if exc.code not in (REQUEST_TIMEOUT, CONNECTION_CLOSED):
                return Reply(exc.message, is_error=True)
            raise await self._explain_error(exc, self._await_stopped) from None
        except ValidationError:
            raise UpstreamFailed(UNREADABLE) from None
        return Reply(_join_text(result.content), is_error=bool(result.is_error))

    async def close(self) -> None:
        """Stop serving, if it still is, and wait for it to have stopped."""
        assert self._serving is not None
        await stop_all([self._serving])

    @abstractmethod
    async def _serve(self) -> str:
        """Run the transport and a session on it, initialised with :meth:`_initialise`, until the
        server stops serving, and return how it stopped. Raises if it can't be reached or
        initialised."""

    def _explain_failure(self, error: BaseException) -> UpstreamFailed:
        return UpstreamFailed(reason(error))

    async def _initialise(self, session: ClientSession, exited: Exited) -> None:
        """Initialise ``session`` and make it the one requests go on. Raises
        :class:`UpstreamFailed` if the server doesn't answer, or refuses, why as ``exited`` says
        if it's stopped serving."""
        try:
            await session.initialize()
        except MCPError as exc:
            raise await self._explain_error(exc, exited) from None
        self._ready.set_result(session)

    async def _list_pages(self, cursor: str | None, left: int) -> list[Tool]:
        params = PaginatedRequestParams(cursor=cursor)
        page = await self._ready.result().list_tools(params=params)
        if page.next_cursor is None or left == 1:
            return list(page.tools)
        return [*page.tools, *await self._list_pages(page.next_cursor, left - 1)]

    async def _explain_error(self, error: MCPError, exited: Exited) -> UpstreamFailed:
        ended = await exited() if error.code == CONNECTION_CLOSED else None
        if ended is not None:
            return ended
        if error.code == REQUEST_TIMEOUT:
            return UpstreamFailed(self._word_timed_out())
        if error.code == CONNECTION_CLOSED:
            return UpstreamFailed("the connection to it dropped")
        return UpstreamFailed(error.message)

    def _word_timed_out(self) -> str:
        return f"it didn't answer within {self._timeout.total_seconds():g} seconds"

    async def _await_stopped(self) -> UpstreamFailed | None:
        assert self._serving is not None
        await asyncio.wait({self._serving}, timeout=EXIT_GRACE.total_seconds())
        return self._explain_stopped() if self._serving.done() else None

    def _explain_stopped(self) -> UpstreamFailed:
        assert self._serving is not None
        if self._serving.cancelled():
            return UpstreamFailed(CLOSED)
        error = self._serving.exception()
        if error is None:
            return UpstreamFailed(self._serving.result())
        cause = _find_cause(error)
        return cause if isinstance(cause, UpstreamFailed) else self._explain_failure(cause)


async def await_no_exit() -> UpstreamFailed | None:
    return None


def _convert_tool(tool: Tool) -> UpstreamTool:
    return UpstreamTool(tool.name, tool.description, tool.input_schema)


def _join_text(content: Sequence[ContentBlock]) -> str:
    return "\n".join(
        block.text if isinstance(block, TextContent) else block.model_dump_json(by_alias=True)
        for block in content
    )


def _find_cause(error: BaseException) -> BaseException:
    return _find_cause(error.exceptions[0]) if isinstance(error, BaseExceptionGroup) else error
