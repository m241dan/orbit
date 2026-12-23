import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from pathlib import PurePath
from typing import Any, Literal

from orbit.agent.application.failures import unexpected
from orbit.agent.application.ports import (
    Credentials,
    CredentialsRefused,
    CredentialsUnreadable,
    McpConnector,
    Publish,
    Reply,
    UpstreamFailed,
    UpstreamSession,
)
from orbit.agent.application.tool_call_approvals import Ruling, ToolCall, ToolCallApprovals
from orbit.agent.domain.mcp_proxy import (
    SEPARATOR,
    FailureReason,
    FilledServer,
    ProxiedTool,
    RefusedCredentials,
    UnsetVariable,
    UpstreamTool,
    fill_server,
    find_grant,
    find_proxied,
    find_server_variables,
    list_proxied_tools,
    needs_approval,
    word_call_failure,
    word_declined,
    word_failure_notice,
    word_missing_tool_notices,
    word_refusal,
)
from orbit.agent.domain.mcp_servers import McpServer
from orbit.agent.domain.refusals import failed_to
from orbit.agent.domain.roles import Role, ServerGrant
from orbit.execution.background import Background
from orbit.execution.cancelling import stop_all
from orbit.execution.sleeping import Sleep, sleep_for
from orbit.protocol import INTERNAL, ErrorOccurred, Notice, ToolCallDecision
from orbit.tracing import (
    AttributeKey,
    NoTelemetry,
    Span,
    SpanEventName,
    SpanName,
    Telemetry,
    no_span,
)

type Outcome = Literal["ok", "tool_error", "failed", "refused", "declined", "stopped"]

STOPPED = Reply("Orbit stopped this call: the agent's run ended or orbit is closing.", True)
CLOSING = "orbit is closing"

_NO_TELEMETRY = NoTelemetry()


@dataclass(frozen=True)
class McpProxying:
    servers: Mapping[str, McpServer]
    connector: McpConnector
    credentials: Credentials
    folder: str
    sleep: Sleep = sleep_for


@dataclass(frozen=True)
class Caller:
    agent_id: str
    role_name: str
    role: Role
    cwd: str
    span: Span


@dataclass(frozen=True)
class _Failure:
    reason: FailureReason


class _Connection:
    def __init__(self, session: UpstreamSession, tools: tuple[UpstreamTool, ...], idle: Background):
        self.session = session
        self.tools = tools
        self.idle = idle
        self.calls = 0

    async def close(self) -> None:
        await self.idle.close()
        await self.session.close()


type _Key = tuple[str, str | None]

type _Link = asyncio.Task[_Connection | _Failure]


@dataclass(frozen=True)
class _Opened:
    key: _Key
    link: _Link
    connection: _Connection


@dataclass(frozen=True)
class _Found:
    opened: _Opened
    tool: ProxiedTool


type _Answered = tuple[Reply, Outcome]


class ToolProxy:
    """Calls that need the user's approval are declined when there are no ``approvals`` to hold
    them in."""

    def __init__(
        self,
        proxying: McpProxying,
        roles: Callable[[], Mapping[str, Role]],
        publish: Publish,
        telemetry: Telemetry = _NO_TELEMETRY,
        approvals: ToolCallApprovals | None = None,
    ) -> None:
        self._proxying = proxying
        self._roles = roles
        self._publish = publish
        self._telemetry = telemetry
        self._approvals = approvals
        self._links: dict[_Key, _Link] = {}
        self._calls_by_agent: dict[str, set[asyncio.Task[Reply]]] = {}
        self._closing_connections: set[asyncio.Task[None]] = set()
        self._failing_servers: set[str] = set()
        self._role_checked_servers: set[str] = set()
        self._closed = False

    async def list_tools(self, caller: Caller) -> tuple[ProxiedTool, ...]:
        """The proxied tools ``caller``'s role allows; a server that can't be connected to gives
        none."""
        grants = [grant for grant in caller.role.tools.mcp if self._proxied(grant.server)]
        found = await asyncio.gather(*(self._connect(caller, grant.server) for grant in grants))
        return tuple(
            tool
            for grant, opened in zip(grants, found, strict=True)
            for tool in _select_allowed(grant, opened)
        )

    async def call(self, caller: Caller, name: str, arguments: dict[str, Any]) -> Reply:
        """Cancelled, the call upstream is cancelled too; stopped by :meth:`release` or
        :meth:`close`, it's answered with an error."""
        if self._closed:
            return Reply(word_call_failure(name.partition(SEPARATOR)[0], CLOSING), is_error=True)
        task = asyncio.ensure_future(self._call(caller, name, arguments))
        calls = self._calls_by_agent.setdefault(caller.agent_id, set())
        calls.add(task)
        task.add_done_callback(calls.discard)
        try:
            await asyncio.wait({task})
        except asyncio.CancelledError:
            task.cancel()
            raise
        return STOPPED if task.cancelled() else task.result()

    def release(self, agent_id: str) -> None:
        """Stop agent ``agent_id``'s calls in flight and close its own connections, as its run
        ends."""
        for task in self._calls_by_agent.pop(agent_id, set()):
            task.cancel()
        for key, link in list(self._links.items()):
            if key[1] == agent_id:
                self._forget(key, link)

    async def close(self) -> None:
        """Stop every call in flight, answering it with an error, and close every connection;
        nothing is connected to from now on."""
        self._closed = True
        await stop_all([task for calls in self._calls_by_agent.values() for task in calls])
        for key, link in list(self._links.items()):
            self._forget(key, link)
        await asyncio.gather(*list(self._closing_connections), return_exceptions=True)

    def _proxied(self, server: str) -> bool:
        return server in self._proxying.servers

    async def _call(self, caller: Caller, name: str, arguments: dict[str, Any]) -> Reply:
        server = name.partition(SEPARATOR)[0]
        grant = find_grant(caller.role, server)
        if grant is None or not self._proxied(server):
            return self._refuse(caller, name)
        attributes = {AttributeKey.MCP_SERVER: server, AttributeKey.MCP_TOOL: name}
        with self._telemetry.span(SpanName.MCP_CALL, attributes, links=[caller.span]) as span:
            try:
                reply, outcome = await self._answer(caller, grant, name, arguments, span)
            except asyncio.CancelledError:
                span.set_attributes({AttributeKey.MCP_OUTCOME: "stopped"})
                raise
            span.set_attributes({AttributeKey.MCP_OUTCOME: outcome})
            if outcome in ("failed", "refused"):
                span.error(reply.text)
            return reply

    async def _answer(
        self, caller: Caller, grant: ServerGrant, name: str, arguments: dict[str, Any], span: Span
    ) -> _Answered:
        found = await self._find_tool(caller, grant, name)
        if not isinstance(found, _Found):
            return found
        if not needs_approval(self._proxying.servers[grant.server], found.tool.tool.name):
            return await self._run(found.opened, found.tool, arguments)
        if await self._hold_call(caller, found.tool, arguments, span) != "allowed":
            return Reply(word_declined(name), is_error=True), "declined"
        again = await self._find_tool(caller, grant, name)
        if not isinstance(again, _Found):
            return again
        return await self._run(again.opened, again.tool, arguments)

    async def _find_tool(self, caller: Caller, grant: ServerGrant, name: str) -> _Found | _Answered:
        server = grant.server
        opened = await self._connect(caller, server)
        if isinstance(opened, _Failure):
            return Reply(word_call_failure(server, opened.reason), is_error=True), "failed"
        tool = find_proxied(list_proxied_tools(server, grant, opened.connection.tools), name)
        if tool is None:
            return self._refuse(caller, name), "refused"
        return _Found(opened, tool)

    async def _hold_call(
        self, caller: Caller, tool: ProxiedTool, arguments: dict[str, Any], span: Span
    ) -> ToolCallDecision:

        def noted(ruling: Ruling) -> None:
            wait = round(ruling.held / timedelta(milliseconds=1))
            span.set_attributes(
                {
                    AttributeKey.MCP_APPROVAL: ruling.decision,
                    AttributeKey.MCP_APPROVAL_WAIT_MS: wait,
                }
            )

        if self._approvals is None:
            noted(Ruling("declined", timedelta(0)))
            return "declined"
        call = ToolCall(caller.agent_id, caller.role_name, tool.server, tool.name, arguments)
        return await self._approvals.ask(call, noted)

    async def _run(
        self, opened: _Opened, tool: ProxiedTool, arguments: dict[str, Any]
    ) -> _Answered:
        connection = opened.connection
        connection.calls += 1
        try:
            await connection.idle.stop()
            reply = await connection.session.call_tool(tool.tool.name, arguments)
        except UpstreamFailed as exc:
            self._forget(opened.key, opened.link)
            return await self._failed(tool.server, _explain_failure(exc)), "failed"
        finally:
            connection.calls -= 1
            self._rest(opened)
        self._failing_servers.discard(tool.server)
        return reply, "tool_error" if reply.is_error else "ok"

    def _refuse(self, caller: Caller, name: str) -> Reply:
        caller.span.event(SpanEventName.MCP_REFUSED, {AttributeKey.MCP_TOOL: name})
        return Reply(word_refusal(caller.role_name, name), is_error=True)

    async def _failed(self, server: str, reason: FailureReason) -> Reply:
        if server not in self._failing_servers:
            self._failing_servers.add(server)
            await self._publish(Notice(message=word_failure_notice(server, reason)))
        return Reply(word_call_failure(server, reason), is_error=True)

    async def _connect(self, caller: Caller, server: str) -> _Opened | _Failure:
        if self._closed:
            return _Failure(CLOSING)
        key: _Key = (server, None if self._proxying.servers[server].shared else caller.agent_id)
        link = self._links.get(key) or self._open_link(key, caller)
        await asyncio.wait({link})
        return await self._resolve_link(key, link)

    async def _resolve_link(self, key: _Key, link: _Link) -> _Opened | _Failure:
        if link.cancelled():
            return _Failure(CLOSING)
        try:
            result = link.result()
        except Exception:
            self._forget(key, link)
            raise
        if isinstance(result, _Failure):
            self._forget(key, link)
            await self._failed(key[0], result.reason)
            return result
        opened = _Opened(key, link, result)
        self._rest(opened)
        return opened

    def _open_link(self, key: _Key, caller: Caller) -> _Link:
        with no_span():
            link = asyncio.ensure_future(self._open(key, caller))
        self._links[key] = link
        return link

    async def _open(self, key: _Key, caller: Caller) -> _Connection | _Failure:
        server = key[0]
        settings = self._proxying.servers[server]
        filled = self._fill_settings(settings)
        if isinstance(filled, _Failure):
            return filled
        cwd = caller.cwd if key[1] is not None else str(PurePath(self._proxying.folder, server))
        try:
            session = await self._proxying.connector.open(settings, cwd, filled.env, filled.headers)
        except UpstreamFailed as exc:
            return _Failure(_explain_failure(exc))
        return await self._list_upstream(server, session)

    def _fill_settings(self, settings: McpServer) -> FilledServer | _Failure:
        try:
            values = {
                name: value
                for name in find_server_variables(settings)
                if (value := self._proxying.credentials(name)) is not None
            }
        except CredentialsUnreadable as exc:
            return _Failure(str(exc))
        filled = fill_server(settings, values)
        return _Failure(filled.message) if isinstance(filled, UnsetVariable) else filled

    async def _list_upstream(self, server: str, session: UpstreamSession) -> _Connection | _Failure:
        try:
            tools = await session.list_tools()
        except UpstreamFailed as exc:
            await session.close()
            return _Failure(_explain_failure(exc))
        except BaseException:
            await session.close()
            raise
        await self._check_tools(server, tools)
        return _Connection(session, tools, Background(self._crashed))

    async def _check_tools(self, server: str, tools: tuple[UpstreamTool, ...]) -> None:
        if server in self._role_checked_servers:
            return
        self._role_checked_servers.add(server)
        for notice in word_missing_tool_notices(server, self._roles(), tools):
            await self._publish(Notice(message=notice))

    def _rest(self, opened: _Opened) -> None:
        if opened.connection.calls == 0 and self._links.get(opened.key) is opened.link:
            opened.connection.idle.start(self._close_idle(opened))

    async def _close_idle(self, opened: _Opened) -> None:
        await self._proxying.sleep(self._proxying.servers[opened.key[0]].idle)
        self._forget(opened.key, opened.link)

    def _forget(self, key: _Key, link: _Link) -> None:
        if self._links.get(key) is not link:
            return
        del self._links[key]
        with no_span():
            closing = asyncio.ensure_future(_end(link))
        self._closing_connections.add(closing)
        closing.add_done_callback(self._closing_connections.discard)

    async def _crashed(self, exc: Exception) -> None:
        message = unexpected(failed_to("close an idle MCP connection", exc), exc)
        await self._publish(ErrorOccurred(code=INTERNAL, message=message))


def _explain_failure(failure: UpstreamFailed) -> FailureReason:
    if isinstance(failure, CredentialsRefused):
        return RefusedCredentials(failure.status)
    return str(failure)


def _select_allowed(grant: ServerGrant, opened: _Opened | _Failure) -> tuple[ProxiedTool, ...]:
    if isinstance(opened, _Failure):
        return ()
    return list_proxied_tools(grant.server, grant, opened.connection.tools)


async def _end(link: _Link) -> None:
    link.cancel()
    await asyncio.wait({link})
    if link.cancelled() or link.exception() is not None:
        return
    connection = link.result()
    if isinstance(connection, _Connection):
        await connection.close()
