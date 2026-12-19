"""``ConfirmHabitat``: the owner confirming the habitat proposal that awaits them, shown as
``HabitatChanged.awaiting``, accepted when it names exactly the new hosts and verify steps that
await, which then join the habitat's record before the proposal is built and landed; and refused,
with exactly one outcome, when habitats are off, nothing awaits, what it names differs, the
workspace isn't served, or the host is closing."""

import pytest

from orbit.agent import WorkspaceHost
from orbit.agent.domain.refusals import STOPPING, Refused
from orbit.protocol import (
    INVALID,
    NOT_CONFIGURED,
    UNKNOWN,
    CommandAccepted,
    CommandRefused,
    ConfirmHabitat,
    Event,
    HabitatAwaiting,
    HabitatChanged,
    RunTasks,
    TurnEndReason,
)
from orbit.protocol.habitats import (
    CONFIRMATION_DIFFERS,
    HABITATS_OFF,
    NOTHING_AWAITING,
    word_confirm_refusal,
)
from tests.agent_fakes import (
    ACCEPTED,
    COMMAND_ID,
    Call,
    FakeCopies,
    FakeStore,
    Stop,
    events_until,
    refused,
    send,
    session_for,
    until_marked,
)
from tests.habitat_fakes import FakeBuildRuntime, PlacedSteps
from tests.habitat_hosts import builder_tasks, built, opening, tree_tracking
from tests.habitat_path import HOST_PATH
from tests.waiting import eventually

CONFIRM_HOST = ConfirmHabitat(workspace_id="w1", allowed_hosts=("pypi.org",))
COPY = "/copies/copy-1"


def _answers(event: Event) -> bool:
    """Whether ``event`` is the outcome of the command :func:`send` sent."""
    return isinstance(event, CommandAccepted | CommandRefused) and event.command_id == COMMAND_ID


async def answer_to(session: WorkspaceHost, command: ConfirmHabitat) -> list[Event]:
    """The events ``session`` publishes once ``command`` is sent, up to its outcome."""
    await send(session, command)
    return await events_until(session, Stop("answered", _answers))


def awaiting_of(events: list[Event]) -> list[HabitatAwaiting | None]:
    """What each ``HabitatChanged`` among ``events`` shows awaiting, in order."""
    return [event.awaiting for event in events if isinstance(event, HabitatChanged)]


async def holding_a_new_host() -> tuple[WorkspaceHost, FakeStore, FakeBuildRuntime, list[Event]]:
    """A host whose builder proposed a Containerfile needing the new host ``pypi.org``, held
    for the owner, with its store, its runtime and the events it published meanwhile."""
    tree = tree_tracking("README.md")

    async def proposes(call: Call) -> TurnEndReason:
        await call("get_task")
        tree.copy_changes[COPY] = {"Containerfile": "FROM wolfi-base\n"}
        await call(
            "propose_habitat",
            dockerfile_path="Containerfile",
            allowed_hosts=["pypi.org"],
            notes="Wolfi.",
        )
        return "completed"

    runtime = FakeBuildRuntime()
    session, store, _ = opening(
        runtime, PlacedSteps(), tree=tree, scripts=(proposes,), copies=FakeCopies()
    )
    events = await built(session)
    await send(session, RunTasks())
    await eventually(lambda: builder_tasks(session)[0].status == "unverified")
    return session, store, runtime, events + await until_marked(session)


async def test_a_proposal_with_a_new_host_awaits_as_the_habitat_shows_it() -> None:
    session, _, runtime, events = await holding_a_new_host()

    assert awaiting_of(events)[-1] == HabitatAwaiting(
        dockerfile_path="Containerfile", allowed_hosts=("pypi.org",), notes="Wolfi."
    )
    assert runtime.builds == []
    await session.close()


async def test_confirming_the_new_host_adds_it_to_the_record_then_builds_and_lands() -> None:
    session, store, runtime, _ = await holding_a_new_host()

    events = await answer_to(session, CONFIRM_HOST)
    await eventually(
        lambda: store.habitat_kept is not None and store.habitat_kept.state == "proven"
    )

    assert events[-1] == ACCEPTED
    assert awaiting_of(events)[-1] is None
    record = store.habitat_kept
    assert record is not None
    assert (record.state, record.source, record.dockerfile_path) == (
        "proven",
        "builder",
        "Containerfile",
    )
    assert "pypi.org" in record.allowed_hosts
    assert [build.dockerfile for build in runtime.builds] == ["Containerfile"]
    await session.close()


async def test_confirming_another_host_is_refused_as_differing_and_builds_nothing() -> None:
    session, _, runtime, _ = await holding_a_new_host()

    events = await answer_to(session, ConfirmHabitat(workspace_id="w1", allowed_hosts=("x.org",)))

    assert events[-1] == refused(INVALID, word_confirm_refusal(CONFIRMATION_DIFFERS))
    assert runtime.builds == []
    await session.close()


async def test_with_nothing_awaiting_a_confirmation_is_refused() -> None:
    session, _, _ = opening(FakeBuildRuntime(), PlacedSteps())
    await built(session)

    events = await answer_to(session, CONFIRM_HOST)

    assert events[-1] == refused(INVALID, word_confirm_refusal(NOTHING_AWAITING))
    await session.close()


async def test_without_checkouts_to_build_in_nothing_awaits_a_confirmation() -> None:
    session, _, _ = opening(FakeBuildRuntime(), PlacedSteps(), habitat_checkouts=None)
    await built(session)

    events = await answer_to(session, CONFIRM_HOST)

    assert events[-1] == refused(INVALID, word_confirm_refusal(NOTHING_AWAITING))
    await session.close()


async def test_with_habitats_off_a_confirmation_is_refused_saying_how_to_enable_them() -> None:
    session, _, _ = session_for(workspace_id="w1", habitats=HOST_PATH)

    events = await answer_to(session, CONFIRM_HOST)

    assert events[-1] == refused(NOT_CONFIGURED, word_confirm_refusal(HABITATS_OFF))
    await session.close()


async def test_a_confirmation_in_a_workspace_not_served_is_refused_as_unknown() -> None:
    session, _, _ = opening(FakeBuildRuntime(), PlacedSteps())

    events = await answer_to(session, ConfirmHabitat(workspace_id="nope"))

    outcome = events[-1]
    assert isinstance(outcome, CommandRefused)
    assert (outcome.code, "nope" in outcome.message) == (UNKNOWN, True)
    await session.close()


async def test_a_closing_host_refuses_a_confirmation() -> None:
    session, _, _ = opening(FakeBuildRuntime(), PlacedSteps())
    await session.close()

    with pytest.raises(Refused) as refusal:
        await session.confirm_habitat(CONFIRM_HOST)

    assert (refusal.value.code, refusal.value.message) == (INVALID, STOPPING)
