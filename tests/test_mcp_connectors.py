import asyncio
import json
import os
import sys
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import timedelta
from pathlib import Path

import pytest

from orbit.agent.application.ports import (
    CredentialsRefused,
    McpConnector,
    UpstreamFailed,
    UpstreamSession,
)
from orbit.agent.domain.mcp_servers import McpServer
from orbit.agent.external import mcp_client, mcp_http, mcp_stdio
from orbit.agent.external.mcp_client import ClientConnection
from orbit.agent.external.mcp_connectors import TransportConnector
from orbit.agent.external.mcp_http import HttpConnector, HttpSession
from orbit.agent.external.mcp_stdio import StdioConnector, StdioSession
from orbit.agent.external.processes import process_alive
from tests.mcp_fakes import STAND_IN_TOOLS, FakeConnector
from tests.mcp_http_stand_in import HttpStandIn, served
from tests.mcp_stand_in import SLOW_CALLED
from tests.process_checks import drop_shell_variables
from tests.waiting import eventually

STAND_IN = str(Path(__file__).with_name("mcp_stand_in.py"))
ENVIRON = {"PATH": "/usr/bin:/bin", "HOME": "/home/me", "SECRET": "leaked", "USER": "me"}
AUTHORIZATION = {"Authorization": "Bearer secret"}
STAND_IN_COMMAND = (sys.executable, "-I", STAND_IN)
SHORT_TIMEOUT = timedelta(seconds=0.4)

type Connect = Callable[[Path, Mapping[str, str]], Awaitable[UpstreamSession]]
"""Connects to the stand-in in a directory, with its own variables, and its headers."""

type Reached = Callable[[Path], bool]
"""Whether a call to ``slow``, on the session opened in a directory, has reached its server."""


def stand_in(*mode: str, timeout: int = 300) -> McpServer:
    return McpServer(command=(*STAND_IN_COMMAND, *mode), timeout_seconds=timeout)


@pytest.fixture
def brief_exit_grace(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give a server whose connection dropped a tenth of a second to stop serving, for the tests
    whose server stays up and so wait the whole grace out."""
    grace = timedelta(seconds=0.1)
    monkeypatch.setattr(mcp_client, "EXIT_GRACE", grace)
    monkeypatch.setattr(mcp_stdio, "EXIT_GRACE", grace)


def stdio_connector() -> StdioConnector:
    return StdioConnector({**ENVIRON, "PATH": _path()})


def _path() -> str:
    return os.environ["PATH"]


def _watch_fake_slow_calls(connector: FakeConnector) -> Reached:
    return lambda cwd: any(session.waiting.is_set() for session in connector.sessions)


async def _transport(kind: str, stack: AsyncExitStack) -> tuple[McpConnector, McpServer, Reached]:
    """The stand-in reached over HTTP is served until ``stack`` closes."""
    if kind == "stdio":
        return stdio_connector(), stand_in(), lambda cwd: (cwd / SLOW_CALLED).exists()
    fake = FakeConnector()
    if kind == "fake":
        return fake, stand_in(), _watch_fake_slow_calls(fake)
    if kind == "fake-url":
        return fake, McpServer(url="http://127.0.0.1:1/mcp"), _watch_fake_slow_calls(fake)
    http = await stack.enter_async_context(served(HttpStandIn()))
    return HttpConnector(), McpServer(url=http.url), lambda cwd: http.slow_called.is_set()


@asynccontextmanager
async def connecting(kind: str) -> AsyncIterator[tuple[Connect, Reached]]:
    """Close every session as the block ends."""
    async with AsyncExitStack() as stack:
        connector, server, reached = await _transport(kind, stack)
        sessions: list[UpstreamSession] = []

        async def opened(cwd: Path, given: Mapping[str, str]) -> UpstreamSession:
            env, headers = (given, {}) if server.command is not None else ({}, given)
            session = await connector.open(server, str(cwd), env, headers)
            sessions.append(session)
            return session

        try:
            yield opened, reached
        finally:
            for session in sessions:
                await session.close()


@pytest.fixture(params=["stdio", "http", "fake"])
async def connect(request: pytest.FixtureRequest) -> AsyncIterator[Connect]:
    async with connecting(request.param) as (opened, _):
        yield opened


@pytest.fixture(params=["stdio", "http", "fake"])
async def watched(request: pytest.FixtureRequest) -> AsyncIterator[tuple[Connect, Reached]]:
    async with connecting(request.param) as connected:
        yield connected


@pytest.fixture(params=["stdio", "fake"])
async def start(request: pytest.FixtureRequest) -> AsyncIterator[Connect]:
    async with connecting(request.param) as (opened, _):
        yield opened


@pytest.fixture(params=["http", "fake-url"])
async def reach(request: pytest.FixtureRequest) -> AsyncIterator[Connect]:
    async with connecting(request.param) as (opened, _):
        yield opened


async def test_a_session_lists_every_tool_the_server_offers_in_its_order(
    connect: Connect, tmp_path: Path
) -> None:
    session = await connect(tmp_path, {})
    assert await session.list_tools() == STAND_IN_TOOLS


async def test_a_call_returns_the_tools_text(connect: Connect, tmp_path: Path) -> None:
    session = await connect(tmp_path, {})
    reply = await session.call_tool("get issue!", {"number": 7})
    assert reply.text == "Issue 7: it's broken."
    assert not reply.is_error


async def test_a_tools_own_error_is_an_error_reply(connect: Connect, tmp_path: Path) -> None:
    session = await connect(tmp_path, {})
    reply = await session.call_tool("oops", {})
    assert reply.text == "it went wrong"
    assert reply.is_error


async def test_a_server_that_breaks_fails_the_call_and_those_after(
    connect: Connect, tmp_path: Path
) -> None:
    session = await connect(tmp_path, {})
    with pytest.raises(UpstreamFailed, match=r"it exited with status 3|it answered with HTTP 500"):
        await session.call_tool("fail", {})
    with pytest.raises(UpstreamFailed):
        await session.call_tool("get_issue", {"number": 1})


async def test_a_started_server_runs_in_the_directory_with_its_variables(
    start: Connect, tmp_path: Path
) -> None:
    session = await start(tmp_path, {"GITHUB_TOKEN": "secret"})
    seen = json.loads((await session.call_tool("whoami", {})).text)
    assert seen["cwd"] == str(tmp_path)
    assert seen["env"]["GITHUB_TOKEN"] == "secret"


async def test_a_server_at_a_url_is_sent_its_headers(reach: Connect, tmp_path: Path) -> None:
    session = await reach(tmp_path, AUTHORIZATION)
    seen = json.loads((await session.call_tool("whoami", {})).text)
    headers = {name.lower(): value for name, value in seen["headers"].items()}
    assert headers["authorization"] == "Bearer secret"


async def test_a_closed_session_fails_its_calls(connect: Connect, tmp_path: Path) -> None:
    session = await connect(tmp_path, {})
    await session.close()
    with pytest.raises(UpstreamFailed):
        await session.call_tool("get_issue", {"number": 1})


async def test_a_call_cancelled_is_cancelled(
    watched: tuple[Connect, Reached], tmp_path: Path
) -> None:
    connect, reached = watched
    session = await connect(tmp_path, {})
    calling = asyncio.ensure_future(session.call_tool("slow", {}))
    await eventually(lambda: reached(tmp_path))
    calling.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(calling, 5)


async def test_each_server_is_connected_to_the_way_its_reached(tmp_path: Path) -> None:
    stdio, http = FakeConnector(), FakeConnector()
    connector = TransportConnector(stdio, http)
    at_url = McpServer(url="https://semgrep.example.com/mcp")
    await connector.open(stand_in(), str(tmp_path), {"A": "b"}, {})
    await connector.open(at_url, str(tmp_path), {}, AUTHORIZATION)
    assert [opened.server for opened in stdio.opened] == [stand_in()]
    assert [(opened.server, opened.headers) for opened in http.opened] == [(at_url, AUTHORIZATION)]


async def open_stand_in(
    server: McpServer, cwd: Path, env: Mapping[str, str] | None = None
) -> UpstreamSession:
    return await stdio_connector().open(server, str(cwd), env or {}, {})


async def test_the_process_gets_only_path_home_and_its_own_variables(tmp_path: Path) -> None:
    session = await open_stand_in(stand_in(), tmp_path, {"GITHUB_TOKEN": "secret"})
    try:
        seen = json.loads((await session.call_tool("whoami", {})).text)
    finally:
        await session.close()
    given = {"PATH": _path(), "HOME": "/home/me", "GITHUB_TOKEN": "secret"}
    assert drop_shell_variables(seen["env"]) == given


async def test_a_missing_directory_is_made(tmp_path: Path) -> None:
    where = tmp_path / "mcp" / "github"
    session = await open_stand_in(stand_in(), where)
    await session.close()
    assert where.is_dir()


async def test_closing_stops_the_server(tmp_path: Path) -> None:
    session = await open_stand_in(stand_in(), tmp_path)
    pid = json.loads((await session.call_tool("whoami", {})).text)["pid"]
    await session.close()
    assert not process_alive(pid)


async def test_a_program_that_isnt_there_fails_to_start(tmp_path: Path) -> None:
    server = McpServer(command=("no-such-mcp-server",))
    with pytest.raises(UpstreamFailed, match="Could not start 'no-such-mcp-server': no such"):
        await open_stand_in(server, tmp_path)


async def test_a_server_that_exits_at_once_says_how(tmp_path: Path) -> None:
    with pytest.raises(UpstreamFailed, match=r"^it exited with status 1$"):
        await open_stand_in(McpServer(command=("false",)), tmp_path)


async def test_a_server_that_crashes_on_a_call_says_how(tmp_path: Path) -> None:
    session = await open_stand_in(stand_in(), tmp_path)
    try:
        with pytest.raises(UpstreamFailed, match=r"^it exited with status 3$"):
            await session.call_tool("fail", {})
    finally:
        await session.close()


@pytest.mark.usefixtures("brief_exit_grace")
async def test_a_server_that_hangs_up_before_starting_dropped_the_connection(
    tmp_path: Path,
) -> None:
    with pytest.raises(UpstreamFailed, match=r"^the connection to it dropped$"):
        await open_stand_in(stand_in("hang-up"), tmp_path)


@pytest.mark.usefixtures("brief_exit_grace")
async def test_a_server_that_hangs_up_on_a_call_dropped_the_connection(tmp_path: Path) -> None:
    session = await open_stand_in(stand_in(), tmp_path)
    try:
        with pytest.raises(UpstreamFailed, match=r"^the connection to it dropped$"):
            await session.call_tool("hang up", {})
    finally:
        await session.close()


async def test_a_call_unanswered_within_the_timeout_fails(tmp_path: Path) -> None:
    session = StdioSession(STAND_IN_COMMAND, str(tmp_path), {"PATH": _path()}, SHORT_TIMEOUT)
    await session.start()
    try:
        with pytest.raises(UpstreamFailed, match=r"^it didn't answer within 0.4 seconds$"):
            await session.call_tool("slow", {})
    finally:
        await session.close()


async def test_a_server_refusing_to_list_its_tools_fails_with_its_message(tmp_path: Path) -> None:
    session = await open_stand_in(stand_in("refuse-list"), tmp_path)
    try:
        with pytest.raises(UpstreamFailed, match="no such method or tool"):
            await session.list_tools()
    finally:
        await session.close()


async def test_a_tool_list_orbit_cant_read_fails_the_listing(tmp_path: Path) -> None:
    session = await open_stand_in(stand_in("malformed-list"), tmp_path)
    try:
        with pytest.raises(UpstreamFailed, match=r"^it sent a reply orbit can't read$"):
            await session.list_tools()
    finally:
        await session.close()


async def test_a_call_result_orbit_cant_read_fails_the_call(tmp_path: Path) -> None:
    session = await open_stand_in(stand_in(), tmp_path)
    try:
        with pytest.raises(UpstreamFailed, match=r"^it sent a reply orbit can't read$"):
            await session.call_tool("malformed", {})
    finally:
        await session.close()


async def test_a_call_to_a_tool_the_server_lacks_is_an_error_reply(tmp_path: Path) -> None:
    session = await open_stand_in(stand_in(), tmp_path)
    try:
        reply = await session.call_tool("no_such_tool", {})
    finally:
        await session.close()
    assert reply.is_error
    assert "no such method or tool" in reply.text


async def test_content_other_than_text_comes_back_as_json(tmp_path: Path) -> None:
    session = await open_stand_in(stand_in(), tmp_path)
    try:
        reply = await session.call_tool("picture", {})
    finally:
        await session.close()
    assert reply.text.splitlines()[0] == "A picture:"
    assert json.loads(reply.text.splitlines()[1])["mimeType"] == "image/png"


async def test_lines_that_arent_messages_are_passed_over(tmp_path: Path) -> None:
    session = await open_stand_in(stand_in("garbage"), tmp_path)
    try:
        assert len(await session.list_tools()) == len(STAND_IN_TOOLS)
    finally:
        await session.close()


async def test_only_so_many_pages_of_tools_are_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mcp_client, "MAX_TOOL_PAGES", 2)
    session = await open_stand_in(stand_in(), tmp_path)
    try:
        assert await session.list_tools() == STAND_IN_TOOLS[:4]
    finally:
        await session.close()


async def test_a_server_reached_by_a_url_isnt_started(tmp_path: Path) -> None:
    with pytest.raises(UpstreamFailed, match="reached by a url"):
        await open_stand_in(McpServer(url="http://127.0.0.1:1/mcp"), tmp_path)


async def test_cancelling_a_start_stops_the_server(tmp_path: Path) -> None:
    pid_file = tmp_path / "pid"
    starting = asyncio.ensure_future(open_stand_in(stand_in("silent", str(pid_file)), tmp_path))
    await eventually(pid_file.exists)
    pid = int(pid_file.read_text())
    starting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(starting, 10)
    assert not process_alive(pid)


async def open_http(server: McpServer, headers: Mapping[str, str] | None = None) -> UpstreamSession:
    return await HttpConnector().open(server, "/nowhere", {}, headers or {})


async def test_the_headers_are_sent_with_every_request() -> None:
    async with served(HttpStandIn(token="secret")) as http:
        session = await open_http(McpServer(url=http.url), AUTHORIZATION)
        try:
            await session.list_tools()
            await session.call_tool("get_issue", {"number": 1})
        finally:
            await session.close()
    assert len(http.headers) >= 4
    assert {headers["authorization"] for headers in http.headers} == {"Bearer secret"}


@pytest.mark.parametrize(("headers", "status"), [({}, 401), ({"Authorization": "Bearer no"}, 403)])
async def test_a_server_refusing_orbits_credentials_says_so(
    headers: dict[str, str], status: int
) -> None:
    async with served(HttpStandIn(token="secret")) as http:
        with pytest.raises(CredentialsRefused) as raised:
            await open_http(McpServer(url=http.url), headers)
    assert raised.value.status == status
    assert str(raised.value) == f"it refused orbit's credentials (HTTP {status})"


async def test_a_server_that_isnt_listening_cant_be_connected_to() -> None:
    async with served(HttpStandIn()) as http:
        pass
    with pytest.raises(UpstreamFailed, match=r"^orbit couldn't connect to it: "):
        await open_http(McpServer(url=http.url))


async def test_a_failed_tls_handshake_fails_the_connection() -> None:
    async with served(HttpStandIn()) as http:
        url = http.url.replace("http://", "https://")
        with pytest.raises(UpstreamFailed, match=r"^orbit couldn't connect to it: "):
            await open_http(McpServer(url=url))


@pytest.mark.usefixtures("brief_exit_grace")
async def test_a_server_that_stops_fails_the_calls_after() -> None:
    async with served(HttpStandIn()) as http:
        session = await open_http(McpServer(url=http.url))
        await http.stop()
        try:
            with pytest.raises(UpstreamFailed):
                await session.call_tool("get_issue", {"number": 1})
            with pytest.raises(UpstreamFailed):
                await session.call_tool("get_issue", {"number": 1})
        finally:
            await session.close()


async def test_a_call_unanswered_within_the_timeout_fails_over_http(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mcp_http, "BACKSTOP", timedelta(seconds=0.1))
    async with served(HttpStandIn()) as http:
        session = HttpSession(http.url, {}, SHORT_TIMEOUT)
        await session.start()
        try:
            with pytest.raises(UpstreamFailed, match=r"^it didn't answer within 0.4 seconds$"):
                await session.call_tool("slow", {})
        finally:
            await session.close()


def record_timeouts(monkeypatch: pytest.MonkeyPatch) -> list[timedelta]:
    timeouts: list[timedelta] = []
    initialise = ClientConnection.__init__

    def recording(self: ClientConnection, timeout: timedelta) -> None:
        timeouts.append(timeout)
        initialise(self, timeout)

    monkeypatch.setattr(ClientConnection, "__init__", recording)
    return timeouts


async def test_each_session_is_given_its_servers_timeout(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    timeouts = record_timeouts(monkeypatch)
    started = await open_stand_in(stand_in(timeout=7), tmp_path)
    await started.close()
    async with served(HttpStandIn()) as http:
        reached = await open_http(McpServer(url=http.url, timeout_seconds=7))
        await reached.close()
    assert timeouts == [timedelta(seconds=7), timedelta(seconds=7)]


async def test_a_server_that_drops_initialising_dropped_the_connection() -> None:
    stand_in = HttpStandIn()
    stand_in.drop_initialize = True
    async with served(stand_in) as http:
        with pytest.raises(UpstreamFailed, match=r"^the connection to it dropped$"):
            await open_http(McpServer(url=http.url))


async def test_a_server_started_by_a_command_isnt_reached_over_http() -> None:
    with pytest.raises(UpstreamFailed, match="started by a command"):
        await open_http(stand_in())
