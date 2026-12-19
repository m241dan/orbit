"""``BuildHabitat``: the owner asking for a workspace's habitat to be built and proven, accepted
once the build starts, and refused, with exactly one outcome, when habitats are off, the
workspace has no Dockerfile or isn't served, a build runs, or the host is closing."""

import asyncio

import pytest

from orbit.agent import WorkspaceHost
from orbit.agent.application.habitat_builder import ASKED
from orbit.agent.domain.refusals import STOPPING, Refused
from orbit.protocol import (
    BUSY,
    INVALID,
    NOT_CONFIGURED,
    UNKNOWN,
    BuildHabitat,
    CommandAccepted,
    CommandRefused,
    Event,
)
from orbit.protocol.habitats import (
    HABITAT_BUILD_RUNNING,
    HABITATS_OFF,
    NO_HABITAT_DOCKERFILE,
    word_habitat_refusal,
)
from orbit.tracing import AttributeKey, SpanName
from tests.agent_fakes import (
    ACCEPTED,
    COMMAND_ID,
    Stop,
    events_until,
    habitat_building,
    refused,
    send,
    session_for,
    until_marked,
)
from tests.habitat_fakes import FakeBuildRuntime, PlacedSteps
from tests.habitat_hosts import built, opening, states, tree_tracking
from tests.habitat_path import HOST_PATH
from tests.telemetry_helpers import Traced
from tests.waiting import eventually

BUILD_W1 = BuildHabitat(workspace_id="w1")


def _answers(event: Event) -> bool:
    """Whether ``event`` is the outcome of the command :func:`send` sent."""
    return isinstance(event, CommandAccepted | CommandRefused) and event.command_id == COMMAND_ID


async def answer_to(session: WorkspaceHost, command: BuildHabitat) -> list[Event]:
    """The events ``session`` publishes once ``command`` is sent, up to its outcome."""
    await send(session, command)
    return await events_until(session, Stop("answered", _answers))


def outcomes(events: list[Event]) -> list[Event]:
    """The outcomes among ``events`` of the commands :func:`send` sent."""
    return [event for event in events if _answers(event)]


async def test_with_habitats_off_a_build_is_refused_saying_how_to_enable_them() -> None:
    session, _, _ = session_for(workspace_id="w1", habitats=HOST_PATH)

    events = await answer_to(session, BUILD_W1)

    assert events[-1] == refused(NOT_CONFIGURED, word_habitat_refusal(HABITATS_OFF))
    await session.close()


async def test_a_workspace_without_a_dockerfile_refuses_a_build() -> None:
    runtime = FakeBuildRuntime()
    session, _, _ = opening(runtime, PlacedSteps(), tree=tree_tracking("src/main.py"))
    await built(session)

    events = await answer_to(session, BUILD_W1)

    assert events[-1] == refused(NOT_CONFIGURED, word_habitat_refusal(NO_HABITAT_DOCKERFILE))
    assert runtime.builds == []
    await session.close()


async def test_habitats_on_without_a_runtime_refuse_a_build_for_want_of_a_dockerfile() -> None:
    session, _, _ = opening(FakeBuildRuntime(), PlacedSteps(), habitat_runtime=None)

    events = await answer_to(session, BUILD_W1)

    assert events[-1] == refused(NOT_CONFIGURED, word_habitat_refusal(NO_HABITAT_DOCKERFILE))
    await session.close()


async def test_a_build_asked_for_while_one_runs_is_refused_as_busy() -> None:
    steps = PlacedSteps()
    steps.gate = asyncio.Event()
    session, _, _ = opening(FakeBuildRuntime(), steps)
    await until_marked(session)
    await eventually(lambda: len(steps.runs) == 1)

    events = await answer_to(session, BUILD_W1)

    assert outcomes(events) == [refused(BUSY, word_habitat_refusal(HABITAT_BUILD_RUNNING))]
    steps.gate.set()
    await session.close()


async def test_a_build_asked_for_is_accepted_and_builds_and_proves_the_habitat_again() -> None:
    runtime = FakeBuildRuntime()
    traced = Traced()
    session, _, _ = opening(runtime, PlacedSteps(), telemetry=traced.telemetry)
    await built(session)

    events = await answer_to(session, BUILD_W1)
    await eventually(lambda: not habitat_building(session), poll=0)
    later = await until_marked(session)

    await session.close()

    assert outcomes(events) == [ACCEPTED]
    assert len(runtime.builds) == 2
    assert states(events + later)[-3:] == ["building", "proving", "proven"]
    reasons = [
        dict(span.attributes or {})[AttributeKey.HABITAT_BUILD_REASON]
        for span in traced.spans(SpanName.HABITAT_BUILD)
    ]
    assert reasons == ["opened", ASKED]


async def test_a_second_build_asked_for_at_once_is_refused_as_the_first_starts() -> None:
    runtime = FakeBuildRuntime()
    session, _, _ = opening(runtime, PlacedSteps())
    await built(session)

    await send(session, BUILD_W1)
    await send(session, BUILD_W1)
    events = await events_until(session, Stop("refused", lambda e: isinstance(e, CommandRefused)))
    await eventually(lambda: not habitat_building(session), poll=0)

    assert outcomes(events) == [
        ACCEPTED,
        refused(BUSY, word_habitat_refusal(HABITAT_BUILD_RUNNING)),
    ]
    assert len(runtime.builds) == 2
    await session.close()


async def test_a_build_of_a_workspace_not_served_is_refused_as_unknown() -> None:
    session, _, _ = opening(FakeBuildRuntime(), PlacedSteps())

    events = await answer_to(session, BuildHabitat(workspace_id="nope"))

    outcome = events[-1]
    assert isinstance(outcome, CommandRefused)
    assert outcome.code == UNKNOWN
    assert "nope" in outcome.message
    await session.close()


async def test_a_closing_host_refuses_a_build() -> None:
    session, _, _ = opening(FakeBuildRuntime(), PlacedSteps())
    await session.close()

    with pytest.raises(Refused) as refusal:
        session.build_habitat()

    assert (refusal.value.code, refusal.value.message) == (INVALID, STOPPING)
