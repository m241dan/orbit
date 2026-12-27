import asyncio

import pytest

from orbit.agent.application.check_slots import CheckSeat, CheckSlots
from orbit.agent.application.ports import ContainerPlace
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verification, Verifier, first_failure
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.verification import (
    KILL_RETRIES,
    Killed,
    StepFailure,
    StepKilled,
    StepOutcome,
    StepPassed,
    StepReport,
    VerificationStep,
    can_raise_triggers,
    choose_found,
    show_status,
    word_kill,
    word_retry,
)
from orbit.protocol import (
    AddTask,
    Event,
    Notice,
    RunTasks,
    Settings,
    StepState,
    TaskSpec,
    TurnEndReason,
    VerificationChanged,
    VerificationFinished,
)
from tests.agent_fakes import (
    LINT,
    STEP,
    Call,
    Script,
    Steps,
    board,
    checked,
    events_until,
    idle,
    local_step_images,
    read_notices,
    run,
    send,
    session_for,
    verified,
)
from tests.waiting import eventually

KILLED = StepKilled("Killed")
UNIT_TESTS_KILLED = "Unit tests was killed, likely out of memory"


def test_the_lines_name_the_step_and_count_the_retries() -> None:
    assert word_kill(STEP) == UNIT_TESTS_KILLED
    assert word_retry(STEP, 1) == (
        f"{UNIT_TESTS_KILLED}; it runs again once no other check runs (retry 1 of 2)."
    )
    assert KILL_RETRIES == 2


def test_only_a_check_run_ended_by_a_kill_raises_no_triggers() -> None:
    assert [
        can_raise_triggers(found) for found in (None, StepFailure(STEP, "1 failed"), Killed(STEP))
    ] == [
        True,
        True,
        False,
    ]


FAILED = StepFailure(STEP, "1 failed")
LINT_FAILED = StepFailure(LINT, "2 issues")


@pytest.mark.parametrize(
    ("failures", "found"),
    [
        ((), None),
        ((Killed(STEP), Killed(LINT)), Killed(STEP)),
        ((Killed(STEP), LINT_FAILED), LINT_FAILED),
        ((FAILED, Killed(LINT)), FAILED),
        ((Killed(STEP), FAILED, LINT_FAILED), FAILED),
    ],
)
def test_the_found_failure_is_the_first_real_one_else_the_first_kill(
    failures: tuple[StepFailure | Killed, ...], found: StepFailure | Killed | None
) -> None:
    assert choose_found(failures) == found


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

    steps = Steps(KILLED, True)

    async def run_step(step: VerificationStep, root: str) -> StepOutcome:
        return await steps(step, root, ContainerPlace("c1", root))

    found = await first_failure((LINT, STEP), run_step, ".", on_step)

    assert found == Killed(LINT)
    assert reported == [(0, "running"), (0, "killed")]


async def test_a_step_killed_once_runs_again_alone_and_the_task_passes() -> None:
    steps = Steps(True, KILLED, True)
    session, _, _ = session_for(claims_done_noting([]), verification=checked(steps))

    events = await asyncio.wait_for(run(session), 5)
    await session.close()

    assert steps.runs == ["Lint", "Unit tests", "Unit tests"]
    assert [task.status for task in board(events)] == ["completed"]
    assert read_notices(events).count(word_retry(STEP, 1)) == 1
    assert word_retry(STEP, 2) not in read_notices(events)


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
    assert [word_retry(STEP, 1), word_retry(STEP, 2)] == [
        note for note in read_notices(events) if "killed" in note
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

    async def publish(event: Event) -> None:
        events.append(event)

    verifier = Verifier(Verification(steps), lambda: (STEP,), Tasks(TaskBoard(), publish), publish)
    verifier.seat = seat
    verifier.images = local_step_images()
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
    await eventually(lambda: Notice(message=word_retry(STEP, 1)) in events)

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
    await eventually(lambda: Notice(message=word_retry(STEP, 1)) in events)
    running.cancel()

    with pytest.raises(asyncio.CancelledError):
        await running
    slots.release()
    assert steps.runs == ["Unit tests"]
    assert slots.taken == 0
