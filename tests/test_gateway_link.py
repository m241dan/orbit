"""How contained runs reach orbit: the gateway's URL, asked of the runtime before every
contained run, through the desk."""

from collections.abc import Mapping

import pytest

from orbit.agent.application.desk import NO_GATEWAY, AgentDesk, Agents
from orbit.agent.application.gateway_link import GatewayLink, GatewayPolicy
from orbit.agent.application.ports import CallHandler, RuntimeFailed, TokenCheck, ToolLister
from orbit.agent.domain.egress import RUNTIME_HOSTS, EgressList
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.habitats import HabitatOrigin, start_habitat
from orbit.agent.domain.roles import Role
from orbit.agent.domain.runner_networks import GatewayTarget
from orbit.agent.domain.runtimes import CLAUDE
from orbit.agent.external.file_uploads import FileUploads
from orbit.agent.external.mcp_host import is_never_issued, list_every_tool
from orbit.agent.external.pypdf_reader import PypdfReader
from orbit.protocol import Event
from tests.agent_fakes import FakeHost, FakeTempDirs
from tests.habitat_fakes import GATEWAY_URL, FakeBuildRuntime

HOST_URL = "http://127.0.0.1:18779/mcp"


class PortedHost(FakeHost):
    """A host serving at :data:`HOST_URL`."""

    async def start(
        self,
        handler: CallHandler,
        lister: ToolLister = list_every_tool,
        is_issued: TokenCheck = is_never_issued,
    ) -> str:
        await super().start(handler, lister, is_issued)
        return HOST_URL


async def ignore(event: Event) -> None:
    """Publish nothing."""


def make_desk(
    gateway: GatewayLink | None, host: FakeHost, roles: Mapping[str, Role] | None = None
) -> AgentDesk:
    agents = Agents(
        host,
        {},
        lambda: "token",
        dict(roles or {}),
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
    assert runtime.gateways == [GatewayTarget("orbit", 18779, "w1")]


async def test_the_gateway_is_asked_for_again_each_time_and_its_new_url_is_returned() -> None:
    runtime = FakeBuildRuntime()
    link = GatewayLink(runtime, "orbit", "w1")

    first = await link.find_url(HOST_URL)
    runtime.gateway_url = "http://orbit-gateway-restarted:8080/mcp"
    second = await link.find_url(HOST_URL)

    assert (first, second) == (GATEWAY_URL, "http://orbit-gateway-restarted:8080/mcp")
    assert runtime.gateways == [GatewayTarget("orbit", 18779, "w1")] * 2


async def test_a_gateway_the_runtime_refuses_is_asked_for_again_next_time() -> None:
    runtime = FakeBuildRuntime()
    runtime.gateway_failure = "The runner refused: no --gateway-image"
    link = GatewayLink(runtime, "orbit", "w1")

    with pytest.raises(RuntimeFailed, match="no --gateway-image"):
        await link.find_url(HOST_URL)
    runtime.gateway_failure = None

    assert await link.find_url(HOST_URL) == GATEWAY_URL
    assert len(runtime.gateways) == 2


ALLOW_LIST = HabitatSettings(network="allow-list", public_registries=("pypi.org",))
"""Habitats with an allow-list of one public registry."""

RECORD = start_habitat("w1", HabitatOrigin("repository", "Dockerfile", None), ("db.example",))
"""A habitat whose runs may reach ``db.example``."""


async def test_a_policy_tells_the_gateway_the_workspaces_list_and_the_report_token() -> None:
    runtime = FakeBuildRuntime()
    policy = GatewayPolicy(ALLOW_LIST, "git.example", "tok")
    link = GatewayLink(runtime, "orbit", "w1", policy)

    await link.find_url(HOST_URL, RECORD, {"claude"})

    hosts = {"api.anthropic.com", "platform.claude.com", "pypi.org", "git.example", "db.example"}
    assert runtime.gateways == [
        GatewayTarget("orbit", 18779, "w1", EgressList(frozenset(hosts)), "tok")
    ]


async def test_a_policy_without_a_habitat_record_lists_no_habitat_host() -> None:
    runtime = FakeBuildRuntime()
    link = GatewayLink(runtime, "orbit", "w1", GatewayPolicy(ALLOW_LIST, None, "tok"))

    await link.find_url(HOST_URL)

    [target] = runtime.gateways
    assert target.egress == EgressList(frozenset({"pypi.org"}))


async def test_the_desk_tells_the_gateway_its_habitat_and_its_roles_runtimes() -> None:
    runtime = FakeBuildRuntime()
    policy = GatewayPolicy(ALLOW_LIST, None, "tok")
    roles = {"coder": Role(instructions="Write the code.", runtime=CLAUDE)}
    desk = make_desk(GatewayLink(runtime, "orbit", "w1", policy), PortedHost(), roles)
    desk.habitat_record = lambda: RECORD

    await desk.find_gateway_url()

    [target] = runtime.gateways
    assert target.egress == EgressList(
        frozenset({"pypi.org", "db.example", *RUNTIME_HOSTS[CLAUDE]})
    )


async def test_the_desk_starts_its_host_then_asks_for_the_gateway_relaying_to_it() -> None:
    runtime = FakeBuildRuntime()
    host = PortedHost()
    desk = make_desk(GatewayLink(runtime, "orbit", "w1"), host)

    assert await desk.find_gateway_url() == GATEWAY_URL
    assert host.starts == 1
    assert runtime.gateways == [GatewayTarget("orbit", 18779, "w1")]


async def test_a_desk_without_a_gateway_has_no_url_for_contained_runs() -> None:
    host = PortedHost()
    desk = make_desk(None, host)

    with pytest.raises(RuntimeFailed) as raised:
        await desk.find_gateway_url()

    assert str(raised.value) == NO_GATEWAY
    assert host.starts == 0
