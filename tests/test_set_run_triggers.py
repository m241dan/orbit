import asyncio
from collections.abc import Callable
from typing import Any

from orbit.agent.application.ports import (
    ContainerPlace,
    Reply,
    StoreFailed,
    read_no_hidden_files,
)
from orbit.agent.application.set_runs import SetRuns
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.agent_task import word_unknown_step
from orbit.agent.domain.storage_halt import FailedWrite
from orbit.agent.domain.triggers import Trigger
from orbit.agent.domain.verification import CheckSet, StepOutcome, StepPassed, VerificationStep
from orbit.protocol import (
    AgentExited,
    AgentStarted,
    CancelAgent,
    Event,
    Notice,
    RunningAgent,
    StepState,
    TaskListChanged,
    TurnEndReason,
    VerificationChanged,
)
from tests.agent_fakes import (
    ACCEPTED,
    LINT,
    NO_TREE,
    TRIGGERS,
    WORKSPACE,
    Call,
    FakeStore,
    FakeTree,
    Steps,
    agent_exited,
    board,
    checking,
    claims_done,
    counted_on,
    events_until,
    halt_of,
    read_notices,
    resume_storage,
    run,
    send,
    session_for,
    sets_of,
    settle,
    settled,
    snapshot_of,
    start,
    step_outcome,
)
from tests.habitat_fakes import CHECKOUTS
from tests.waiting import eventually

MUTATION = VerificationStep("Mutation tests", ("mutmut", "run"), "slow")
SLOW = CheckSet("slow", (MUTATION,))
SNAPSHOT = f"{CHECKOUTS}/{WORKSPACE}/set-slow"
"""Where a set's run runs: in a checkout of the base made from the mirror, as habitats are on
(docs/verification/steps.md#in-the-habitat)."""
CHECKER = RunningAgent(agent_id="set-slow", role="checker", task_id="startup")


def with_slow(steps: Any) -> dict[str, Any]:
    return {"verification": checking((LINT,), steps), "sets": (SLOW,)}


def slow_trigger(**fields: object) -> dict[str, Trigger]:
    slow = Trigger.model_validate(
        {"on": "task_landed", "checks": "slow", "when": {"role": "coder"}, **fields}
    )
    review = TRIGGERS["review"].model_copy(update={"enabled": False})
    return {**TRIGGERS, "review": review, "slow": slow}


def panels(events: list[Event]) -> list[tuple[str, ...]]:
    return [
        tuple(step.status for step in event.steps)
        for event in events
        if isinstance(event, VerificationChanged) and event.title == "slow"
    ]


def checked(tasks: int) -> Callable[[list[Event]], bool]:
    exited = agent_exited("set-slow")

    def done(events: list[Event]) -> bool:
        return completed(events, tasks) and any(exited(event) for event in events)

    return done


def completed(events: list[Event], tasks: int) -> bool:
    listed = any(isinstance(event, TaskListChanged) for event in events)
    return listed and [state.status for state in board(events)] == ["completed"] * tasks


def started_checkers(events: list[Event]) -> list[AgentStarted]:
    return [e for e in events if isinstance(e, AgentStarted) and e.role == "checker"]


async def test_a_commits_trigger_runs_its_set_in_a_snapshot_after_every_second_landing() -> None:
    steps = Steps(*[True] * 6)
    tree = FakeTree()
    session, _, _ = session_for(
        claims_done,
        claims_done,
        claims_done,
        **with_slow(steps),
        tree=tree,
        review=True,
        triggers=slow_trigger(on="commits", every=2, when={}),
    )
    await start(session, "One.", "Two.")
    events = await asyncio.wait_for(settle(session, until=checked(2)), 10)
    await start(session, "Three.")
    await asyncio.wait_for(settle(session, events, until=checked(3)), 10)
    await session.close()

    assert started_checkers(events) == [
        AgentStarted(agent_id="set-slow", role="checker", task_id="startup")
    ]
    assert [root for name, root in zip(steps.runs, steps.roots, strict=True) if name != "Lint"] == [
        SNAPSHOT
    ]
    assert panels(events) == [("pending",), ("running",), ("passed",)]
    assert read_notices(events) == []


async def landed_with_slow(steps: Steps) -> tuple[list[Event], WorkspaceHost]:
    session, _, _ = session_for(
        claims_done, **with_slow(steps), tree=FakeTree(), triggers=slow_trigger()
    )
    await start(session)
    events = await asyncio.wait_for(settle(session, until=checked(1)), 10)
    return events, session


async def test_a_failing_reporting_set_adds_its_notice_and_nothing_else() -> None:
    events, session = await landed_with_slow(Steps(True, False))
    sets = sets_of(session)
    await session.close()

    assert read_notices(events) == [
        "slow reported: Mutation tests failed. Its output ended:\n\n1 test failed"
    ]
    assert panels(events)[-1] == ("failed",)
    assert [state.origin for state in board(events)] == ["manual"]
    assert sets is not None and set(sets.failures) == {"slow"}


async def test_a_passing_set_adds_no_notice() -> None:
    events, session = await landed_with_slow(Steps(True, True))
    await session.close()
    assert panels(events)[-1] == ("passed",)
    assert read_notices(events) == []


async def test_without_the_set_configured_no_set_runs() -> None:
    session, _, _ = session_for(claims_done, tree=FakeTree(), triggers=slow_trigger())
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await settled()
    await session.close()

    assert sets_of(session) is not None
    assert started_checkers(events) == []


async def test_a_hosts_set_runs_read_no_hidden_files() -> None:
    session, _, _ = session_for(claims_done, **with_slow(Steps()), tree=FakeTree())
    sets = sets_of(session)
    assert sets is not None and sets._site.hidden_files is read_no_hidden_files


async def test_reading_no_hidden_files_finds_none() -> None:
    assert await read_no_hidden_files("slow") == {}


async def test_in_a_plain_directory_no_set_runs_as_its_trigger_fires() -> None:
    steps = Steps()
    triggers = slow_trigger(on="session_started", when={})
    session, _, _ = session_for(**with_slow(steps), triggers=triggers, tree=NO_TREE)
    engine = session._triggers
    assert engine is not None

    assert await engine.started() == ()
    await settled()
    await session.close()

    assert sets_of(session) is None
    assert steps.runs == []


def gated_snapshot() -> tuple[asyncio.Event, Any]:
    """A gate, and steps that pass, those in a snapshot once the gate is set."""
    gate = asyncio.Event()

    async def runner(step: VerificationStep, root: str, place: ContainerPlace) -> StepOutcome:
        if root == SNAPSHOT:
            await gate.wait()
        return StepPassed("ok")

    return gate, runner


async def running_sets(session: WorkspaceHost) -> SetRuns:
    await counted_on(session)
    sets = sets_of(session)
    assert sets is not None
    sets.run("slow", "slow")
    return sets


async def test_cancelling_a_sets_agent_stops_its_run() -> None:
    _, runner = gated_snapshot()
    session, _, _ = session_for(**with_slow(runner), tree=FakeTree())
    sets = await running_sets(session)
    await eventually(lambda: sets.agents)
    await send(session, CancelAgent(agent_id="set-slow"))
    events = await events_until(session, agent_exited("set-slow"))
    await session.close()

    assert ACCEPTED in events
    assert events[-2:] == [
        Notice(message="slow cancelled."),
        AgentExited(agent_id="set-slow", reason="killed"),
    ]
    assert panels(events)[-1] == ("cancelled",)


async def test_the_snapshot_shows_a_sets_run_until_a_task_takes_the_panel_over() -> None:
    gate, runner = gated_snapshot()
    session, _, _ = session_for(claims_done, **with_slow(runner), tree=FakeTree())
    sets = await running_sets(session)
    await eventually(lambda: sets.agents)
    shown = await snapshot_of(session)
    assert (shown.steps, shown.steps_title) == (
        (StepState(name="Mutation tests", status="running"),),
        "slow",
    )
    assert shown.agents == (CHECKER,)

    await run(session)
    after = await snapshot_of(session)
    assert (after.steps_title, after.agents) == ("", (CHECKER,))
    gate.set()
    await events_until(session, agent_exited("set-slow"))
    ended = await snapshot_of(session)
    await session.close()
    assert (ended.steps, ended.steps_title, ended.agents) == (after.steps, "", ())
    assert after.steps == (StepState(name=LINT.name, status="passed"),)


async def test_the_snapshot_carries_a_failing_sets_output_as_its_panel_does() -> None:
    async def survived(step: VerificationStep, root: str, place: ContainerPlace) -> StepOutcome:
        return step_outcome(step != MUTATION, "3 mutants survived")

    session, _, _ = session_for(**with_slow(survived), tree=FakeTree())
    await running_sets(session)
    events = await events_until(session, agent_exited("set-slow"))
    shown = await snapshot_of(session)
    await session.close()

    failed = (StepState(name="Mutation tests", status="failed"),)
    live = [event for event in events if isinstance(event, VerificationChanged)][-1]
    assert (live.steps, live.title, live.output) == (failed, "slow", "3 mutants survived")
    assert (shown.steps, shown.steps_title, shown.steps_output) == (
        failed,
        "slow",
        "3 mutants survived",
    )


async def test_the_snapshot_withholds_a_hidden_sets_output_as_its_panel_does() -> None:
    async def leaks(step: VerificationStep, root: str, place: ContainerPlace) -> StepOutcome:
        return step_outcome(step != MUTATION, "SECRET-MARKER")

    hidden = CheckSet("slow", (MUTATION,), visibility="hidden")
    session, _, _ = session_for(
        verification=checking((LINT,), leaks), sets=(hidden,), tree=FakeTree()
    )
    await running_sets(session)
    events = await events_until(session, agent_exited("set-slow"))
    shown = await snapshot_of(session)
    await session.close()

    failed = (StepState(name="Mutation tests", status="failed"),)
    live = [event for event in events if isinstance(event, VerificationChanged)][-1]
    assert (live.steps, live.title, live.output) == (failed, "slow", "")
    assert (shown.steps, shown.steps_title, shown.steps_output) == (failed, "slow", "")
    assert read_notices(events) == ["slow reported: Mutation tests failed. Its output is hidden."]
    assert [event for event in events if "SECRET-MARKER" in repr(event)] == []
    assert "SECRET-MARKER" not in repr(shown)


async def test_a_coder_neither_sees_nor_runs_a_hidden_sets_step() -> None:
    replies: list[Reply] = []

    async def checks_hidden(call: Call) -> TurnEndReason:
        replies.append(await call("get_task"))
        replies.append(await call("run_check", step=MUTATION.name))
        await call("complete_task", summary="done")
        return "completed"

    hidden = CheckSet("slow", (MUTATION,), visibility="hidden")
    session, _, _ = session_for(
        checks_hidden, verification=checking((LINT,), Steps(True)), sets=(hidden,), tree=FakeTree()
    )
    await start(session)
    await asyncio.wait_for(settle(session, until=lambda events: completed(events, 1)), 10)
    await session.close()

    brief, refusal = replies
    assert refusal == Reply(word_unknown_step((LINT.name,)), is_error=True)
    assert LINT.name in brief.text
    assert MUTATION.name not in brief.text and MUTATION.name not in refusal.text


async def test_a_set_fired_while_halted_runs_once_resumed() -> None:
    steps = Steps(True)
    session, _, _ = session_for(**with_slow(steps), tree=FakeTree(), store=FakeStore())
    halt_of(session).fail(FailedWrite.EVENT_LOG, StoreFailed("disk full"))
    await settled()
    await running_sets(session)
    await settled()
    assert steps.runs == []

    await resume_storage(session)
    await events_until(session, agent_exited("set-slow"))
    await session.close()
    assert steps.runs == ["Mutation tests"]
