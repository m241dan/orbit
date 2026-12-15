"""A workspace's habitat built and proven behind the gateway's proxy: its build and proof steps on
its run network, the proxy passed to them, and in ``mirrors-only`` the mirrors too; a proposal
naming a public host refused in ``mirrors-only`` rather than held for the owner; and the gateway
told what runs may reach as the workspace opens and once the owner confirms new hosts."""

from typing import Any

from orbit.agent import WorkspaceHost
from orbit.agent.application.gateway_link import GatewayLink, GatewayPolicy
from orbit.agent.domain.containers import RunNetwork
from orbit.agent.domain.egress import EgressList
from orbit.agent.domain.habitat_proposals import word_held
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.protocol import ConfirmHabitat, HabitatChanged, RunTasks, TurnEndReason
from tests.agent_fakes import (
    Call,
    FakeCopies,
    PortedHost,
    send,
)
from tests.habitat_fakes import FakeBuildRuntime, PlacedSteps
from tests.habitat_hosts import ON, builder_tasks, built, opening, tree_tracking
from tests.waiting import eventually

PROXY = "http://orbit-gateway-fake:3128"
PROXY_ENV = {
    "HTTPS_PROXY": PROXY,
    "HTTP_PROXY": PROXY,
    "NO_PROXY": "orbit-gateway-fake",
    "https_proxy": PROXY,
    "http_proxy": PROXY,
    "no_proxy": "orbit-gateway-fake",
}
"""The variables sending traffic through the fake gateway's proxy."""

MIRROR_ENV = {"PIP_INDEX_URL": "https://pypi.example.com/simple"}
MIRRORS_ONLY = ON.model_copy(
    update={
        "network": "mirrors-only",
        "mirror_hosts": ("pypi.example.com",),
        "mirror_env": MIRROR_ENV,
    }
)
ALLOW_LIST = ON.model_copy(update={"network": "allow-list", "public_registries": ()})
COPY = "/copies/copy-1"


def gated(runtime: FakeBuildRuntime, settings: HabitatSettings = ON, **parts: Any) -> WorkspaceHost:
    """The workspace ``w1`` opening with ``settings``, building with ``runtime``, its runs
    reaching orbit through ``runtime``'s gateway, told what they may reach as ``settings``
    say; the other ``parts`` go to :func:`opening`."""
    gateway = GatewayLink(runtime, "orbit", "w1", GatewayPolicy(settings, None, "tok"))
    session, _, _ = opening(
        runtime, PlacedSteps(), habitats=settings, gateway=gateway, host=PortedHost(), **parts
    )
    return session


async def test_a_build_and_its_proof_run_on_the_run_network_through_the_proxy() -> None:
    runtime = FakeBuildRuntime()
    session = gated(runtime)

    await built(session)

    [build] = runtime.builds
    assert (build.network, dict(build.build_args)) == (RunNetwork("w1"), PROXY_ENV)
    assert {(spec.network, frozenset(spec.env.items())) for _, spec in runtime.started} == {
        (RunNetwork("w1"), frozenset(PROXY_ENV.items()))
    }
    await session.close()


async def test_mirrors_only_gives_the_mirrors_to_the_build_and_every_proof_container() -> None:
    runtime = FakeBuildRuntime()
    session = gated(runtime, MIRRORS_ONLY)

    await built(session)

    [build] = runtime.builds
    assert dict(build.build_args) == {**MIRROR_ENV, **PROXY_ENV}
    assert {dict(spec.env)["PIP_INDEX_URL"] for _, spec in runtime.started} == {
        MIRROR_ENV["PIP_INDEX_URL"]
    }
    await session.close()


async def test_the_gateway_is_told_the_workspaces_list_before_it_builds_and_at_start() -> None:
    runtime = FakeBuildRuntime()
    session = gated(runtime, ALLOW_LIST)

    await built(session)

    assert runtime.gateways
    assert {target.workspace_id for target in runtime.gateways} == {"w1"}
    await session.close()


async def test_a_gateway_that_fails_breaks_the_build_before_it_runs() -> None:
    runtime = FakeBuildRuntime()
    runtime.gateway_failure = "no --gateway-image"
    session = gated(runtime)

    events = await built(session)

    assert runtime.builds == []
    [*_, broken] = [e for e in events if isinstance(e, HabitatChanged)]
    assert broken.state == "broken"
    assert "no --gateway-image" in (broken.failure or "")
    await session.close()


async def proposing(
    runtime: FakeBuildRuntime, settings: HabitatSettings, replies: list[str]
) -> WorkspaceHost:
    """A host with ``settings`` whose builder proposed a Containerfile needing ``pypi.org``,
    each reply it got noted in ``replies``, once its task ended."""
    tree = tree_tracking("README.md")

    async def proposes(call: Call) -> TurnEndReason:
        await call("get_task")
        tree.copy_changes[COPY] = {"Containerfile": "FROM wolfi-base\n"}
        reply = await call(
            "propose_habitat",
            dockerfile_path="Containerfile",
            allowed_hosts=["pypi.org"],
            notes="Wolfi.",
        )
        replies.append(reply.text)
        return "completed"

    session = gated(runtime, settings, tree=tree, scripts=(proposes,), copies=FakeCopies())
    await built(session)
    await send(session, RunTasks())
    await eventually(lambda: builder_tasks(session)[0].status not in ("queued", "running"))
    return session


async def test_a_mirrors_only_proposal_naming_a_public_host_is_refused_not_held() -> None:
    runtime, replies = FakeBuildRuntime(), list[str]()
    session = await proposing(runtime, MIRRORS_ONLY, replies)

    assert replies[0].startswith(
        "Orbit refused your proposal: Only mirror hosts can be allowed while the network is"
        " mirrors-only: pypi.org."
    )
    assert session._proposals is not None and session._proposals.awaiting is None
    await session.close()


async def test_an_allow_list_proposal_naming_a_public_host_is_held_for_the_owner() -> None:
    runtime, replies = FakeBuildRuntime(), list[str]()
    session = await proposing(runtime, ALLOW_LIST, replies)

    assert replies[0].startswith(word_held())
    awaiting = session._proposals.awaiting if session._proposals is not None else None
    assert awaiting is not None and awaiting.allowed_hosts == ("pypi.org",)
    await session.close()


async def test_confirming_a_host_tells_the_gateway_the_workspaces_new_list() -> None:
    runtime, replies = FakeBuildRuntime(), list[str]()
    session = await proposing(runtime, ALLOW_LIST, replies)
    told = len(runtime.gateways)

    await send(session, ConfirmHabitat(workspace_id="w1", allowed_hosts=("pypi.org",)))
    await eventually(lambda: len(runtime.gateways) > told)

    egress = runtime.gateways[told].egress
    assert isinstance(egress, EgressList)
    assert "pypi.org" in egress.hosts
    await session.close()
