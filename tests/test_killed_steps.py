"""Steps the system killed: run again, alone, up to twice, as the machine's failure rather than
the code's, then the task fails without a fix, and an agent's run_check, the startup check and a
set's run report the line saying so."""

import asyncio

import pytest

from orbit.agent import Verification
from orbit.agent.application.check_slots import CheckSeat, CheckSlots
from orbit.agent.application.startup_check import CheckSite, StartupCheck
from orbit.agent.application.startup_trace import StartupTracing
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verifier, first_failure
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.verification import (
    KILL_RETRIES,
    Killed,
    StepKilled,
    StepPassed,
    StepReport,
    VerificationStep,
    can_raise_triggers,
    describe_kill,
    describe_retry,
    show_status,
)
from orbit.protocol import (
    AddTask,
    Event,
    Notice,
    RunTasks,
    Settings,
    StartupChecked,
    StepState,
    TaskSpec,
    TurnEndReason,
    VerificationChanged,
    VerificationFinished,
)
from orbit.tracing import SpanName
from tests.agent_fakes import (
    LINT,
    STEP,
    Call,
    Script,
    Steps,
    agent_exited,
    board,
    boards,
    checked,
    events_until,
    idle,
    run,
    send,
    session_for,
    verified,
)
from tests.habitat_path import HOST_PATH
from tests.telemetry_helpers import Traced
from tests.waiting import eventually

KILLED = StepKilled("Killed")
UNIT_TESTS_KILLED = "Unit tests was killed, likely out of memory"


def notes(events: list[Event]) -> list[str]:
    """The notices among ``events``."""
    return [event.message for event in events if isinstance(event, Notice)]


def test_the_lines_name_the_step_and_count_the_retries() -> None:
    assert describe_kill(STEP) == UNIT_TESTS_KILLED
    assert describe_retry(STEP, 1) == (
        f"{UNIT_TESTS_KILLED}; it runs again once no other check runs (retry 1 of 2)."
    )
    assert KILL_RETRIES == 2


def test_only_a_check_run_ended_by_a_kill_raises_no_triggers() -> None:
    assert [can_raise_triggers(found) for found in (None, (STEP, "1 failed"), Killed(STEP))] == [
        True,
        True,
        False,
    ]


@pytest.mark.parametrize(
    ("report", "shown"),
    [
        ("killed", "failed"),
        ("pending", "pending"),
        ("running", "running"),
        ("passed", "passed"),
        ("failed", "failed"),
        ("cancelled", "cancelled"),
        ("skipped", "skipped"),
        ("reused", "reused"),
    ],
)
def test_the_panel_shows_a_killed_step_as_failed_and_every_other_report_as_it_is(
    report: StepReport, shown: str
) -> None:
    assert show_status(report) == shown


async def test_first_failure_stops_at_a_killed_step_saying_so() -> None:
    reported: list[tuple[int, str]] = []

    async def on_step(number: int, status: str) -> None:
        reported.append((number, status))

    found = await first_failure((LINT, STEP), Steps(KILLED, True), ".", on_step)

    assert found == Killed(LINT)
    assert reported == [(0, "running"), (0, "killed")]


async def test_a_step_killed_once_runs_again_alone_and_the_task_passes() -> None:
    steps = Steps(True, KILLED, True)
    session, _, _ = session_for(claims_done_noting([]), verification=checked(steps))

    events = await asyncio.wait_for(run(session), 5)
    await session.close()

    assert steps.runs == ["Lint", "Unit tests", "Unit tests"]
    assert [task.status for task in board(events)] == ["completed"]
    assert notes(events).count(describe_retry(STEP, 1)) == 1
    assert describe_retry(STEP, 2) not in notes(events)


async def test_a_step_killed_every_time_fails_the_task_with_no_fix() -> None:
    steps = Steps(True, KILLED, KILLED, KILLED)
    replies: list[str] = []
    session, _, launcher = session_for(claims_done_noting(replies), verification=checked(steps))

    await send(
        session, AddTask(task=TaskSpec(prompt="Add a flag.", settings=Settings(model="opus")))
    )
    await send(session, RunTasks())
    events = await events_until(session, idle())
    await session.close()

    assert steps.runs == ["Lint"] + ["Unit tests"] * 3
    [task] = board(events)
    assert (task.status, task.reason) == ("unverified", UNIT_TESTS_KILLED)
    [*_, last] = [event for event in events if isinstance(event, VerificationChanged)]
    assert last.steps == (
        StepState(name="Lint", status="passed"),
        StepState(name="Unit tests", status="failed"),
    )
    assert VerificationFinished(task_id=task.id, step=1, result="failed") in events
    assert len(launcher.launches) == 1
    assert [describe_retry(STEP, 1), describe_retry(STEP, 2)] == [
        note for note in notes(events) if "killed" in note
    ]
    assert replies[0].startswith(f"{UNIT_TESTS_KILLED}; the task is marked failed")


async def test_a_recheck_killed_every_time_after_a_failure_queues_no_stale_fix() -> None:
    steps = Steps(True, False, True, KILLED, KILLED, KILLED)
    replies: list[str] = []

    async def claims_twice(call: Call) -> TurnEndReason:
        await call("get_task")
        replies.append((await call("complete_task", summary="done")).text)
        replies.append((await call("complete_task", summary="fixed")).text)
        return "completed"

    session, _, launcher = session_for(claims_twice, verification=checked(steps))

    events = await asyncio.wait_for(run(session), 5)
    await session.close()

    assert steps.runs == ["Lint", "Unit tests", "Lint"] + ["Unit tests"] * 3
    [task] = board(events)
    assert (task.status, task.reason) == ("unverified", UNIT_TESTS_KILLED)
    assert len(launcher.launches) == 1
    assert replies[1].startswith(f"{UNIT_TESTS_KILLED}; the task is marked failed")


def claims_done_noting(replies: list[str]) -> Script:
    """An agent that claims its task done, noting orbit's replies in ``replies``."""

    async def claims(call: Call) -> TurnEndReason:
        await call("get_task")
        replies.append((await call("complete_task", summary="done")).text)
        return "completed"

    return claims


async def test_an_agents_run_check_killed_every_time_gets_the_line_saying_so() -> None:
    steps = Steps(KILLED, KILLED, KILLED, True)
    replies: list[str] = []

    async def checks_then_claims(call: Call) -> TurnEndReason:
        await call("get_task")
        replies.append((await call("run_check", step=STEP.name)).text)
        await call("complete_task", summary="done")
        return "completed"

    session, _, _ = session_for(checks_then_claims, verification=verified(steps))

    events = await asyncio.wait_for(run(session), 5)
    await session.close()

    assert replies == [UNIT_TESTS_KILLED]
    assert [task.status for task in board(events)] == ["completed"]


def verifier_at(seat: CheckSeat, steps: Steps, events: list[Event]) -> Verifier:
    """A verifier running ``STEP`` through ``steps``, holding its slots at ``seat`` and
    publishing to ``events``."""

    async def publish(event: Event) -> None:
        events.append(event)

    verifier = Verifier(Verification(steps), lambda: (STEP,), Tasks(TaskBoard(), publish), publish)
    verifier.seat = seat
    return verifier


async def test_a_killed_step_runs_again_only_once_the_other_check_runs_give_their_slots_back() -> (
    None
):
    slots = CheckSlots(2)
    steps = Steps(KILLED, True)
    events: list[Event] = []
    verifier = verifier_at(CheckSeat(lambda: slots, "ws", lambda: "s"), steps, events)
    await slots.acquire("other", "s")

    running = asyncio.create_task(verifier.run_one(STEP, ".", "1"))
    await eventually(lambda: Notice(message=describe_retry(STEP, 1)) in events)

    assert steps.runs == ["Unit tests"]
    slots.release()
    assert await asyncio.wait_for(running, 5) == StepPassed("all good")
    assert steps.runs == ["Unit tests", "Unit tests"]
    assert slots.taken == 0


async def test_cancelled_while_it_waits_to_run_again_it_runs_nothing_more() -> None:
    slots = CheckSlots(2)
    steps = Steps(KILLED, True)
    events: list[Event] = []
    verifier = verifier_at(CheckSeat(lambda: slots, "ws", lambda: "s"), steps, events)
    await slots.acquire("other", "s")

    running = asyncio.create_task(verifier.run_one(STEP, ".", "1"))
    await eventually(lambda: Notice(message=describe_retry(STEP, 1)) in events)
    running.cancel()

    with pytest.raises(asyncio.CancelledError):
        await running
    slots.release()
    assert steps.runs == ["Unit tests"]
    assert slots.taken == 0


async def test_the_startup_check_reports_a_step_killed_every_time_as_its_failure() -> None:
    steps = Steps(True, KILLED, KILLED, KILLED)
    session, _, _ = session_for(
        verification=checked(steps), check_at_startup=True, habitats=HOST_PATH
    )

    events = await events_until(session, agent_exited("startup-check"))
    await session.close()

    assert steps.runs == ["Lint"] + ["Unit tests"] * 3
    assert StartupChecked(passed=False, step=STEP.name, output=UNIT_TESTS_KILLED) in events
    assert boards(events) == []


async def test_a_startup_check_killed_every_time_adds_no_fix_and_is_traced_as_killed() -> None:
    traced = Traced()
    events: list[Event] = []
    fixes: list[VerificationStep] = []

    async def publish(event: Event) -> None:
        events.append(event)

    async def add_fix(step: VerificationStep, output: str) -> bool:
        fixes.append(step)
        return True

    killed = checked(Steps(True, KILLED, KILLED, KILLED))
    site = CheckSite(None, ".")
    check = StartupCheck(killed.verification, killed.task_checks, site, publish, add_fix)
    check.tracing = StartupTracing(traced.telemetry, "w")
    check.start()
    await eventually(lambda: not check.running)

    assert fixes == []
    assert StartupChecked(passed=False, step=STEP.name, output=UNIT_TESTS_KILLED) in events
    [span] = traced.spans(SpanName.STARTUP_CHECK)
    assert dict(span.attributes or {}) == {
        "orbit.workspace.id": "w",
        "orbit.verify.result": "killed",
        "orbit.verify.failed_step": STEP.name,
        "orbit.startup_check.fix_added": False,
    }
