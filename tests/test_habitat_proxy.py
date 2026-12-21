"""A workspace's habitat built and proven behind the gateway's proxy: its build and proof steps on
its run network, the proxy passed to them, and in ``mirrors-only`` the mirrors too; a proposal
naming a public host refused in ``mirrors-only`` rather than held for the owner; and the gateway
told what runs may reach as the workspace opens and once the owner confirms new hosts, a failure
to tell it, or to start the host it relays to, recorded on the span and carried past."""

from dataclasses import replace
from typing import Any

from orbit.agent.api import PlaneParts, WorkspaceHost
from orbit.agent.application.gateway_link import GatewayLink, GatewayPolicy
from orbit.agent.domain.containers import RunNetwork
from orbit.agent.domain.egress import EgressList
from orbit.agent.domain.habitat_proposals import word_held
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.run_proxy import word_gateway_failure, word_host_failure
from orbit.protocol import (
    CommandAccepted,
    CommandRefused,
    ConfirmHabitat,
    Event,
    HabitatChanged,
    RunTasks,
    TurnEndReason,
)
from orbit.tracing import SpanName
from tests.agent_fakes import (
    ACCEPTED,
    COMMAND_ID,
    UNBOUND,
    Call,
    FakeCopies,
    FakeHost,
    PortedHost,
    Stop,
    UnboundHost,
    events_until,
    send,
    served,
    until_marked,
)
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts, PlacedSteps
from tests.habitat_hosts import ON, builder_tasks, built, opening, proven_store, tree_tracking
from tests.telemetry_helpers import Traced
from tests.waiting import eventually

PROXY = "http://orbit-gateway-fake:3128"
PROXY_ENV = {
    "HTTPS_PROXY": PROXY,
    "HTTP_PROXY": PROXY,
    "NO_PROXY": "orbit-gateway-fake,localhost,127.0.0.1,::1",
    "https_proxy": PROXY,
    "http_proxy": PROXY,
    "no_proxy": "orbit-gateway-fake,localhost,127.0.0.1,::1",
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


def gated(
    runtime: FakeBuildRuntime,
    settings: HabitatSettings = ON,
    host: FakeHost | None = None,
    **parts: Any,
) -> WorkspaceHost:
    """The workspace ``w1`` opening with ``settings``, building with ``runtime``, its runs
    reaching orbit, served by ``host``, a :class:`PortedHost` by default, through
    ``runtime``'s gateway, told what they may reach as ``settings`` say; the other ``parts``
    go to :func:`opening`, its control plane traced with their ``telemetry`` too, if given."""
    gateway = GatewayLink(runtime, "orbit", "w1", GatewayPolicy(settings, None, "tok"))
    serving = PortedHost() if host is None else host
    session, _, _ = opening(
        runtime, PlacedSteps(), habitats=settings, gateway=gateway, host=serving, **parts
    )
    if "telemetry" in parts:
        served(session, parts=PlaneParts(telemetry=parts["telemetry"]))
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


async def test_opening_a_habitat_already_proven_tells_the_gateway_its_hosts() -> None:
    runtime, store = FakeBuildRuntime(), proven_store()
    assert store.habitat_kept is not None
    store.habitat_kept = replace(store.habitat_kept, allowed_hosts=("example.org",))
    session = gated(runtime, ALLOW_LIST, store=store)

    await built(session)
    await session.close()

    assert runtime.builds == []
    [*_, told] = runtime.gateways
    assert isinstance(told.egress, EgressList)
    assert "example.org" in told.egress.hosts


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


async def test_a_host_that_cannot_start_breaks_the_build_with_its_failure() -> None:
    runtime = FakeBuildRuntime()
    session = gated(runtime, host=UnboundHost())

    events = await built(session)

    assert runtime.builds == []
    [*_, broken] = [e for e in events if isinstance(e, HabitatChanged)]
    assert broken.state == "broken"
    assert word_host_failure(UNBOUND) in (broken.failure or "")
    await session.close()


def is_answer(event: Event) -> bool:
    """Whether ``event`` is the outcome of the command :func:`send` sent."""
    return isinstance(event, CommandAccepted | CommandRefused) and event.command_id == COMMAND_ID


def span_errors(traced: Traced, name: str) -> list[str | None]:
    """The errors recorded on the spans called ``name`` that ``traced`` exported."""
    return [span.status.description for span in traced.spans(name)]


async def test_opening_on_a_host_that_cannot_start_records_it_and_rechecks_the_habitat() -> None:
    traced, rechecks = Traced(), list[None]()

    async def recheck() -> None:
        rechecks.append(None)

    session = gated(FakeBuildRuntime(), host=UnboundHost(), telemetry=traced.telemetry)
    assert session._work is not None
    session._work.recheck_habitat = recheck  # type: ignore[method-assign]
    await built(session)
    await eventually(lambda: bool(rechecks))
    await session.close()

    assert span_errors(traced, SpanName.HABITAT_GATEWAY) == [
        word_gateway_failure(word_host_failure(UNBOUND))
    ]


async def proposing(
    runtime: FakeBuildRuntime, settings: HabitatSettings, replies: list[str], **parts: Any
) -> WorkspaceHost:
    """A host with ``settings`` whose builder proposed a Containerfile needing ``pypi.org``,
    each reply it got noted in ``replies``, once its task ended; the other ``parts`` go to
    :func:`gated`."""
    tree, made_in = tree_tracking("README.md"), FakeCheckouts()

    async def proposes(call: Call) -> TurnEndReason:
        await call("get_task")
        made_in.copy_changes[COPY] = {"Containerfile": "FROM wolfi-base\n"}
        reply = await call(
            "propose_habitat",
            dockerfile_path="Containerfile",
            allowed_hosts=["pypi.org"],
            notes="Wolfi.",
        )
        replies.append(reply.text)
        return "completed"

    given = {"tree": tree, "checkouts": made_in, "copies": FakeCopies(), **parts}
    session = gated(runtime, settings, scripts=(proposes,), **given)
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


async def test_confirming_a_host_tells_the_gateway_before_its_build_runs() -> None:
    runtime, replies = FakeBuildRuntime(), list[str]()
    session = await proposing(runtime, ALLOW_LIST, replies)
    builder = session._builder
    assert builder is not None
    await until_marked(session)  # Past the answers to the commands sent so far.
    told = len(runtime.gateways)

    async with builder._turn:  # Holds the confirmed proposal's build until it's released.
        await send(session, ConfirmHabitat(workspace_id="w1", allowed_hosts=("pypi.org",)))
        await events_until(session, Stop("answered", is_answer))
        [*_, latest] = runtime.gateways[told:]
    await session.close()

    assert isinstance(latest.egress, EgressList)
    assert "pypi.org" in latest.egress.hosts


async def test_confirming_while_the_gateway_fails_is_accepted_and_records_the_failure() -> None:
    traced, runtime, replies = Traced(), FakeBuildRuntime(), list[str]()
    session = await proposing(runtime, ALLOW_LIST, replies, telemetry=traced.telemetry)
    runtime.gateway_failure = "no --gateway-image"
    await until_marked(session)  # Past the answers to the commands sent so far.

    await send(session, ConfirmHabitat(workspace_id="w1", allowed_hosts=("pypi.org",)))
    events = await events_until(session, Stop("answered", is_answer))
    await session.close()

    assert events[-1] == ACCEPTED
    assert word_gateway_failure("no --gateway-image") in span_errors(traced, SpanName.COMMAND)
