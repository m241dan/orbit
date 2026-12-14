"""How contained runs reach orbit: the gateway's URL, asked of the runtime once per workspace
and kept, through the desk."""

import asyncio

import pytest

from orbit.agent.application.desk import NO_GATEWAY, AgentDesk, Agents
from orbit.agent.application.gateway_link import GatewayLink
from orbit.agent.application.ports import CallHandler, RuntimeFailed, ToolLister
from orbit.agent.external.file_uploads import FileUploads
from orbit.agent.external.mcp_host import list_every_tool
from orbit.agent.external.pypdf_reader import PypdfReader
from orbit.protocol import Event
from tests.agent_fakes import FakeHost, FakeTempDirs
from tests.habitat_fakes import GATEWAY_URL, FakeBuildRuntime

HOST_URL = "http://127.0.0.1:18779/mcp"


class PortedHost(FakeHost):
    """A host serving at :data:`HOST_URL`."""

    async def start(self, handler: CallHandler, lister: ToolLister = list_every_tool) -> str:
        await super().start(handler, lister)
        return HOST_URL


async def ignore(event: Event) -> None:
    """Publish nothing."""


def make_desk(gateway: GatewayLink | None, host: FakeHost) -> AgentDesk:
    agents = Agents(
        host,
        {},
        lambda: "token",
        {},
        root="/work/root",
        temp_dirs=FakeTempDirs(),
        uploads=FileUploads("/work/root"),
        pdfs=PypdfReader(),
        gateway=gateway,
    )
    return AgentDesk(agents, ignore)


async def test_the_gateway_is_asked_for_the_hosts_port_and_the_workspace() -> None:
    runtime = FakeBuildRuntime()
    link = GatewayLink(runtime, "orbit", "w1")

    assert await link.find_url(HOST_URL) == GATEWAY_URL
    assert runtime.gateways == [("orbit", 18779, "w1")]


async def test_the_gateways_url_is_kept_once_asked_even_by_callers_at_once() -> None:
    runtime = FakeBuildRuntime()
    link = GatewayLink(runtime, "orbit", "w1")

    urls = await asyncio.gather(link.find_url(HOST_URL), link.find_url(HOST_URL))
    again = await link.find_url(HOST_URL)

    assert [*urls, again] == [GATEWAY_URL] * 3
    assert len(runtime.gateways) == 1


async def test_a_gateway_the_runtime_refuses_is_asked_for_again_next_time() -> None:
    runtime = FakeBuildRuntime()
    runtime.gateway_failure = "The runner refused: no --gateway-image"
    link = GatewayLink(runtime, "orbit", "w1")

    with pytest.raises(RuntimeFailed, match="no --gateway-image"):
        await link.find_url(HOST_URL)
    runtime.gateway_failure = None

    assert await link.find_url(HOST_URL) == GATEWAY_URL
    assert len(runtime.gateways) == 2


async def test_the_desk_starts_its_host_then_asks_for_the_gateway_relaying_to_it() -> None:
    runtime = FakeBuildRuntime()
    host = PortedHost()
    desk = make_desk(GatewayLink(runtime, "orbit", "w1"), host)

    assert await desk.find_gateway_url() == GATEWAY_URL
    assert host.starts == 1
    assert runtime.gateways == [("orbit", 18779, "w1")]


async def test_a_desk_without_a_gateway_has_no_url_for_contained_runs() -> None:
    host = PortedHost()
    desk = make_desk(None, host)

    with pytest.raises(RuntimeFailed) as raised:
        await desk.find_gateway_url()

    assert str(raised.value) == NO_GATEWAY
    assert host.starts == 0
