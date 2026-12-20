"""How contained runs reach orbit and every other host: the gateway's URL, asked of the runtime
before every contained run, through the desk, and the variables sending their traffic through
its proxy, the mirrors' among them in ``mirrors-only``; a host that can't start fails them as
the runtime's failures do."""

from collections.abc import Mapping
from dataclasses import replace

import pytest

from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.desk import NO_GATEWAY, AgentDesk, Agents
from orbit.agent.application.gateway_link import GatewayLink, GatewayPolicy
from orbit.agent.application.ports import (
    CallHandler,
    RuntimeFailed,
    TokenCheck,
    ToolLister,
)
from orbit.agent.application.run_site import RunSite
from orbit.agent.domain.egress import RUNTIME_HOSTS, EgressList
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.habitats import HabitatOrigin, start_habitat
from orbit.agent.domain.roles import Role
from orbit.agent.domain.run_proxy import word_host_failure
from orbit.agent.domain.runner_networks import GatewayTarget
from orbit.agent.domain.runtimes import CLAUDE
from orbit.agent.domain.step_images import DigestSteps
from orbit.agent.domain.verification import StepFailed, StepOutcome, VerificationStep
from orbit.agent.external.file_uploads import FileUploads
from orbit.agent.external.mcp_host import is_never_issued, list_every_tool
from orbit.agent.external.pypdf_reader import PypdfReader
from orbit.protocol import Event
from tests.agent_fakes import UNBOUND, FailingHost, FakeHost, FakeTempDirs, UnboundHost
from tests.habitat_fakes import GATEWAY_URL, FakeBuildRuntime, FakeCheckouts, PlacedSteps

PROXY_ENV = {
    "HTTPS_PROXY": "http://orbit-gateway-fake:3128",
    "HTTP_PROXY": "http://orbit-gateway-fake:3128",
    "NO_PROXY": "orbit-gateway-fake,localhost,127.0.0.1,::1",
    "https_proxy": "http://orbit-gateway-fake:3128",
    "http_proxy": "http://orbit-gateway-fake:3128",
    "no_proxy": "orbit-gateway-fake,localhost,127.0.0.1,::1",
}
"""The variables sending runs' traffic through the fake gateway's proxy."""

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

    assert (await link.find_route(HOST_URL)).url == GATEWAY_URL
    assert runtime.gateways == [GatewayTarget("orbit", 18779, "w1")]


async def test_the_gateway_is_asked_for_again_each_time_and_its_new_url_is_returned() -> None:
    runtime = FakeBuildRuntime()
    link = GatewayLink(runtime, "orbit", "w1")

    first = (await link.find_route(HOST_URL)).url
    runtime.gateway_url = "http://orbit-gateway-restarted:8080/mcp"
    second = (await link.find_route(HOST_URL)).url

    assert (first, second) == (GATEWAY_URL, "http://orbit-gateway-restarted:8080/mcp")
    assert runtime.gateways == [GatewayTarget("orbit", 18779, "w1")] * 2


async def test_a_gateway_the_runtime_refuses_is_asked_for_again_next_time() -> None:
    runtime = FakeBuildRuntime()
    runtime.gateway_failure = "The runner refused: no --gateway-image"
    link = GatewayLink(runtime, "orbit", "w1")

    with pytest.raises(RuntimeFailed, match="no --gateway-image"):
        await link.find_route(HOST_URL)
    runtime.gateway_failure = None

    assert (await link.find_route(HOST_URL)).url == GATEWAY_URL
    assert len(runtime.gateways) == 2


ALLOW_LIST = HabitatSettings(network="allow-list", public_registries=("pypi.org",))
"""Habitats with an allow-list of one public registry."""

RECORD = start_habitat("w1", HabitatOrigin("repository", "Dockerfile", None), ("db.example",))
"""A habitat whose runs may reach ``db.example``."""


async def test_a_policy_tells_the_gateway_the_workspaces_list_and_the_report_token() -> None:
    runtime = FakeBuildRuntime()
    policy = GatewayPolicy(ALLOW_LIST, "git.example", "tok")
    link = GatewayLink(runtime, "orbit", "w1", policy)

    await link.find_route(HOST_URL, RECORD, {"claude"})

    hosts = {"api.anthropic.com", "platform.claude.com", "pypi.org", "git.example", "db.example"}
    assert runtime.gateways == [
        GatewayTarget("orbit", 18779, "w1", EgressList(frozenset(hosts)), "tok")
    ]


async def test_a_policy_without_a_habitat_record_lists_no_habitat_host() -> None:
    runtime = FakeBuildRuntime()
    link = GatewayLink(runtime, "orbit", "w1", GatewayPolicy(ALLOW_LIST, None, "tok"))

    await link.find_route(HOST_URL)

    [target] = runtime.gateways
    assert target.egress == EgressList(frozenset({"pypi.org"}))


async def test_the_desk_tells_the_gateway_its_habitat_and_its_roles_runtimes() -> None:
    runtime = FakeBuildRuntime()
    policy = GatewayPolicy(ALLOW_LIST, None, "tok")
    roles = {"coder": Role(instructions="Write the code.", runtime=CLAUDE)}
    desk = make_desk(GatewayLink(runtime, "orbit", "w1", policy), PortedHost(), roles)
    desk.habitat_record = lambda: RECORD

    await desk.find_gateway_route()

    [target] = runtime.gateways
    assert target.egress == EgressList(
        frozenset({"pypi.org", "db.example", *RUNTIME_HOSTS[CLAUDE]})
    )


async def test_the_desk_starts_its_host_then_asks_for_the_gateway_relaying_to_it() -> None:
    runtime = FakeBuildRuntime()
    host = PortedHost()
    desk = make_desk(GatewayLink(runtime, "orbit", "w1"), host)

    assert (await desk.find_gateway_route()).url == GATEWAY_URL
    assert host.starts == 1
    assert runtime.gateways == [GatewayTarget("orbit", 18779, "w1")]


async def test_a_desk_without_a_gateway_has_no_url_for_contained_runs() -> None:
    host = PortedHost()
    desk = make_desk(None, host)

    with pytest.raises(RuntimeFailed) as raised:
        await desk.find_gateway_route()

    assert str(raised.value) == NO_GATEWAY
    assert host.starts == 0


async def test_a_route_sends_runs_through_the_gateways_proxy_but_for_orbit_itself() -> None:
    link = GatewayLink(FakeBuildRuntime(), "orbit", "w1", GatewayPolicy(ALLOW_LIST, None, "tok"))

    route = await link.find_route(HOST_URL)

    assert route.env == PROXY_ENV


async def test_a_route_without_a_policy_still_sends_runs_through_the_proxy() -> None:
    route = await GatewayLink(FakeBuildRuntime(), "orbit", "w1").find_route(HOST_URL)

    assert route.env == PROXY_ENV


MIRRORS_ONLY = HabitatSettings(
    network="mirrors-only",
    mirror_hosts=("pypi.example.com",),
    mirror_env={"PIP_INDEX_URL": "https://pypi.example.com/simple"},
)
"""Habitats reaching only a mirror of PyPI, named to pip by ``PIP_INDEX_URL``."""


async def test_a_mirrors_only_route_names_the_mirrors_beside_the_proxy() -> None:
    link = GatewayLink(FakeBuildRuntime(), "orbit", "w1", GatewayPolicy(MIRRORS_ONLY, None, "t"))

    route = await link.find_route(HOST_URL)

    assert route.env == {**PROXY_ENV, "PIP_INDEX_URL": "https://pypi.example.com/simple"}


async def test_the_mirrors_are_named_only_in_mirrors_only() -> None:
    settings = MIRRORS_ONLY.model_copy(update={"network": "allow-list"})
    link = GatewayLink(FakeBuildRuntime(), "orbit", "w1", GatewayPolicy(settings, None, "t"))

    route = await link.find_route(HOST_URL)

    assert route.env == PROXY_ENV


async def test_a_desks_run_env_readies_the_gateway_and_none_without_one() -> None:
    runtime = FakeBuildRuntime()
    desk = make_desk(GatewayLink(runtime, "orbit", "w1"), PortedHost())

    assert await desk.find_run_env() == PROXY_ENV
    assert runtime.gateways == [GatewayTarget("orbit", 18779, "w1")]
    assert await make_desk(None, PortedHost()).find_run_env() == {}


async def test_a_host_that_cannot_bind_fails_the_route_as_the_runtime_would() -> None:
    runtime = FakeBuildRuntime()
    desk = make_desk(GatewayLink(runtime, "orbit", "w1"), UnboundHost())

    with pytest.raises(RuntimeFailed) as raised:
        await desk.find_run_env()

    assert str(raised.value) == word_host_failure(UNBOUND)
    assert runtime.gateways == []


async def test_a_host_whose_server_fails_fails_the_route_with_its_failure() -> None:
    desk = make_desk(GatewayLink(FakeBuildRuntime(), "orbit", "w1"), FailingHost())

    with pytest.raises(RuntimeFailed) as raised:
        await desk.find_gateway_route()

    assert str(raised.value) == word_host_failure("Orbit's MCP server failed to start.")


async def test_a_step_whose_host_cannot_start_fails_with_the_hosts_failure() -> None:
    runtime = FakeBuildRuntime()
    desk = make_desk(GatewayLink(runtime, "orbit", "w1"), UnboundHost())
    record = replace(RECORD, state="proven", slice_digest="sha256:a")
    site = ContainerSite(
        RunSite(runtime),
        "w1",
        "/state/mirrors/w1.git",
        lambda: record,
        FakeCheckouts(),
        find_env=desk.find_run_env,
    )
    run = StepImages(site).make_runner(PlacedSteps(), DigestSteps("sha256:a"))

    outcome = await run(VerificationStep(name="Lint", command=("ruff", "check")), "/c")

    assert outcome == StepFailed(word_host_failure(UNBOUND))
    assert runtime.started == []


THREE_STEPS = tuple(
    VerificationStep(name=name, command=(name,)) for name in ("Lint", "Types", "Tests")
)
"""A verification of three steps."""


def gated_images(runtime: FakeBuildRuntime) -> StepImages:
    """Step images for ``w1``'s proven habitat, starting containers through ``runtime`` with
    the variables a desk finds through ``runtime``'s gateway."""
    desk = make_desk(GatewayLink(runtime, "orbit", "w1"), PortedHost())
    record = replace(RECORD, state="proven", slice_digest="sha256:a")
    site = ContainerSite(
        RunSite(runtime),
        "w1",
        "/m.git",
        lambda: record,
        FakeCheckouts(),
        find_env=desk.find_run_env,
    )
    return StepImages(site)


async def run_verification(images: StepImages) -> list[StepOutcome]:
    """How each of :data:`THREE_STEPS` came out, run as one run by ``images``."""
    run = images.make_runner(PlacedSteps(), DigestSteps("sha256:a"))
    return [await run(step, "/c") for step in THREE_STEPS]


async def test_a_verification_asks_the_gateway_once_and_every_step_gets_its_proxy() -> None:
    runtime = FakeBuildRuntime()

    await run_verification(gated_images(runtime))

    assert len(runtime.gateways) == 1
    assert [dict(spec.env) for _, spec in runtime.started] == [PROXY_ENV] * 3


async def test_each_new_verification_asks_the_gateway_afresh() -> None:
    runtime = FakeBuildRuntime()
    images = gated_images(runtime)

    await run_verification(images)
    await run_verification(images)

    assert len(runtime.gateways) == 2


async def test_a_gateway_that_fails_fails_the_verification_with_its_message_asked_once() -> None:
    runtime = FakeBuildRuntime()
    runtime.gateway_failure = "The runner refused: no --gateway-image"

    outcomes = await run_verification(gated_images(runtime))

    assert outcomes == [StepFailed("The runner refused: no --gateway-image")] * 3
    assert (len(runtime.gateways), runtime.started) == (1, [])
