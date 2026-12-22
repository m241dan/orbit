"""How a session runs its task list, now that every task runs through an agent."""

import asyncio
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest

from orbit.agent.api import (
    ContainerSpawner,
    Verification,
    VerificationStep,
    WorkspaceHost,
    build_step_runner,
)
from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.ports import (
    ContainerPlace,
    TreeFailed,
)
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.work_lane import Beside, WorkLane
from orbit.agent.domain.agent_task import Limits
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.endings import BUG, CANCELLED
from orbit.agent.domain.triggers import Trigger
from orbit.agent.domain.verification import StepOutcome
from orbit.protocol import (
    AGENT_FAILED,
    BUSY,
    CODER,
    GIT_FAILED,
    INTERNAL,
    NOT_CONFIGURED,
    UNSETTLED_STATUSES,
    AddTask,
    AgentExited,
    BusyChanged,
    CancelTurn,
    CommandAccepted,
    CommandRefused,
    EditTask,
    Effort,
    ErrorOccurred,
    Event,
    Notice,
    RemoveTask,
    RunTasks,
    SessionStateChanged,
    Settings,
    SkipReason,
    Snapshot,
    StepState,
    TaskChanged,
    TaskMerged,
    TasksChanged,
    TaskSpec,
    TaskStarted,
    TaskState,
    TurnEndReason,
    TurnFinished,
    Usage,
    VerificationChanged,
    VerificationFinished,
    VerificationSkipped,
    VerificationStarted,
)
from orbit.wording import NO_STEPS_NOTE
from tests.agent_fakes import (
    ACCEPTED,
    ATTACH_ID,
    COMMAND_ID,
    LINT,
    ROLES,
    STEP,
    TRIGGERS,
    Call,
    FailingHost,
    FakeStore,
    FakeTree,
    FakeWorkspace,
    Steps,
    agents_for,
    board,
    board_of,
    chats,
    checking,
    claims_done,
    desk_for,
    desk_of,
    keeps_claiming,
    payloads,
    queued,
    refused,
    run,
    send,
    session_for,
    snapshot_of,
    statuses,
    tasks_of,
    verified,
    verifier_of,
)
from tests.local_runtime import LocalRuntime
from tests.loop_quiet import quiet_within
from tests.task_clocks import NOW


async def idle(session: WorkspaceHost) -> list[Event]:
    """The session's events until it next goes idle."""
    events: list[Event] = []
    async for event in payloads(session):
        events.append(event)
        if event == BusyChanged(busy=False):
            return events
    raise AssertionError("unreachable")


def untimed(state: TaskState) -> TaskState:
    """``state`` without the times it started and ended at, and its verification did."""
    return state.model_copy(
        update={
            "started_at": None,
            "ended_at": None,
            "verify_started_at": None,
            "verify_ended_at": None,
        }
    )


def untimed_change(events: list[Event], state: TaskState) -> TaskChanged:
    """The first of ``events`` that changes a task to ``state``, whatever its times."""
    return next(
        event for event in events if isinstance(event, TaskChanged) and untimed(event.task) == state
    )


def timed_changes(events: list[Event]) -> list[TaskState]:
    """The tasks ``events`` change one at a time, in order."""
    return [event.task for event in events if isinstance(event, TaskChanged)]


async def test_each_task_gets_its_own_agent_with_its_settings() -> None:
    session, _, launcher = session_for(claims_done, claims_done)
    first = TaskSpec(prompt="one", settings=Settings(model="opus", tool_access="full"))
    second = TaskSpec(prompt="two", settings=Settings(tool_access="off"))
    events = await asyncio.wait_for(run(session, first, second), 5)

    assert [
        (launch.agent.id, launch.agent.task_id, launch.settings) for launch in launcher.launches
    ] == [
        ("agent-1", "1", first.settings),
        ("agent-2", "2", second.settings),
    ]
    running = TaskState(id="1", task=first, status="running")
    assert events.index(untimed_change(events, running)) < events.index(TaskStarted(task_id="1"))
    assert statuses(events) == ["completed", "completed"]
    assert session.settings == Settings()


async def launched_effort(own: Effort | None, role: Effort | None) -> Effort | None:
    """The effort a coder's task setting ``own`` launches with, its role's effort being
    ``role``."""
    roles = {**ROLES, CODER: ROLES[CODER].model_copy(update={"effort": role})}
    session, _, launcher = session_for(claims_done, roles=roles)
    await asyncio.wait_for(run(session, TaskSpec(prompt="a", settings=Settings(effort=own))), 5)
    [launch] = launcher.launches
    return launch.settings.effort


@pytest.mark.parametrize(
    ("own", "role", "launched"),
    [("high", None, "high"), ("high", "max", "high"), (None, "max", "max"), (None, None, None)],
)
async def test_a_task_launches_with_its_own_effort_else_its_roles(
    own: Effort | None, role: Effort | None, launched: Effort | None
) -> None:
    assert await launched_effort(own, role) == launched


async def test_running_again_runs_only_tasks_that_did_not_finish() -> None:
    session, _, launcher = session_for(claims_done, chats, claims_done)
    events = await asyncio.wait_for(run(session, TaskSpec(prompt="a"), TaskSpec(prompt="b")), 5)
    assert statuses(events) == ["completed", "error"]

    await send(session, RunTasks())
    assert statuses(await asyncio.wait_for(idle(session), 5)) == ["completed", "completed"]
    assert [launch.agent.task_id for launch in launcher.launches] == ["1", "2", "2"]


async def test_running_does_nothing_when_nothing_is_runnable() -> None:
    session, _, launcher = session_for()
    stream = payloads(session)
    await anext(stream)  # The snapshot.
    await anext(stream)  # The note that there are no steps.
    await send(session, RunTasks())
    await quiet_within(0.01)
    counted = SessionStateChanged(
        session="session-1", active=True, state="idle", viewers=1, role_spent={}, caused_spent={}
    )
    assert queued(session) == [CommandAccepted(command_id=ATTACH_ID), counted, ACCEPTED]
    assert launcher.launches == []


async def test_running_without_agents_is_refused() -> None:
    session = WorkspaceHost()
    await send(session, AddTask(task=TaskSpec(prompt="a")))
    await send(session, RunTasks())
    stream = payloads(session)
    # The greeting's no steps note and the habitat's state among them.
    events = [await anext(stream) for _ in range(6)]
    assert refused(NOT_CONFIGURED, "Tasks need agents, and none are set up.") in events
    assert not any(isinstance(event, ErrorOccurred) for event in events)


async def test_a_failed_task_does_not_stop_the_next() -> None:
    session, _, _ = session_for(chats, claims_done)
    events = await asyncio.wait_for(run(session, TaskSpec(prompt="a"), TaskSpec(prompt="b")), 5)
    assert statuses(events) == ["error", "completed"]


async def test_each_task_adds_up_the_usage_of_its_agents_turns() -> None:
    session, _, launcher = session_for(claims_done, claims_done)
    one, two, three = Usage(input_tokens=10, cost_usd=0.5), Usage(output_tokens=5), Usage(turns=1)
    launcher.usages = [(one, two), (three,)]
    events = await asyncio.wait_for(run(session, TaskSpec(prompt="a"), TaskSpec(prompt="b")), 5)
    assert [t.usage for t in board(events)] == [one + two, three]
    # The turns' own usage still reaches the frontend, which keeps the session's total.
    turns = [e.usage for e in events if isinstance(e, TurnFinished)]
    assert turns == [one, two, three]


async def test_running_is_refused_while_a_run_runs() -> None:
    gate = asyncio.Event()

    async def waits(call: Call) -> TurnEndReason:
        await call("get_task")
        await gate.wait()
        await call("complete_task", summary="ok")
        return "completed"

    session, _, launcher = session_for(waits, claims_done)
    await send(session, AddTask(task=TaskSpec(prompt="a")))
    await send(session, AddTask(task=TaskSpec(prompt="b")))
    await send(session, RunTasks())
    await send(session, RunTasks())
    events: list[Event] = []
    async for event in payloads(session):
        events.append(event)
        if isinstance(event, CommandRefused):
            break
    assert events[-1] == CommandRefused(
        command_id=COMMAND_ID, code=BUSY, message="Tasks are already running."
    )
    assert not any(isinstance(event, ErrorOccurred) for event in events)
    gate.set()
    assert statuses(await asyncio.wait_for(idle(session), 5)) == ["completed", "completed"]
    assert len(launcher.launches) == 2


async def test_tasks_added_during_a_run_join_it_and_running_ones_cannot_be_edited() -> None:
    started = asyncio.Event()
    proceed = asyncio.Event()

    async def waits(call: Call) -> TurnEndReason:
        await call("get_task")
        started.set()
        await proceed.wait()
        await call("complete_task", summary="done")
        return "completed"

    session, _, launcher = session_for(waits, claims_done)
    await send(session, AddTask(task=TaskSpec(prompt="one")))
    await send(session, RunTasks())
    await asyncio.wait_for(started.wait(), 5)
    await send(session, EditTask(task_id="1", task=TaskSpec(prompt="changed")))
    await send(session, AddTask(task=TaskSpec(prompt="two")))
    proceed.set()
    events = await asyncio.wait_for(idle(session), 5)

    assert refused(BUSY, "Task '1' can't be edited while it runs.") in events
    assert [launch.agent.task_id for launch in launcher.launches] == ["1", "2"]
    assert statuses(events) == ["completed", "completed"]


async def test_a_host_verifies_with_the_task_checks_its_agents_hold_given_no_others() -> None:
    steps = Steps(True)
    session, _, _ = session_for(claims_done, verification=Verification(steps), task_checks=(LINT,))
    await send(session, AddTask(task=TaskSpec(prompt="one")))
    await send(session, RunTasks())
    await asyncio.wait_for(idle(session), 5)
    await session.close()
    assert steps.runs == [LINT.name]


async def test_verification_progress_is_reported_step_by_step() -> None:
    session, _, _ = session_for(claims_done, verification=verified(Steps(True)))
    await send(session, AddTask(task=TaskSpec(prompt="one")))
    await send(session, RunTasks())
    events = await asyncio.wait_for(idle(session), 5)

    def steps(status: str) -> VerificationChanged:
        return VerificationChanged(steps=(StepState(name="Unit tests", status=status),))  # type: ignore[arg-type]

    def state(status: str) -> TaskState:
        return TaskState(id="1", task=TaskSpec(prompt="one"), status=status)  # type: ignore[arg-type]

    def landed(status: str) -> TaskState:
        return state(status).model_copy(update={"merge": "merged", "commit": "c1"})

    run_events = events[events.index(BusyChanged(busy=True)) :]
    shown = [
        e
        for e in run_events
        if isinstance(
            e,
            TasksChanged
            | TaskChanged
            | VerificationChanged
            | TaskStarted
            | VerificationStarted
            | VerificationFinished,
        )
    ]
    assert [untimed_event(event) for event in shown] == [
        TaskChanged(task=state("running")),
        steps("pending"),
        TaskStarted(task_id="1"),
        TaskChanged(task=state("verifying")),
        steps("running"),
        VerificationStarted(task_id="1", step=0),
        steps("passed"),
        VerificationFinished(task_id="1", step=0, result="passed"),
        TaskChanged(task=landed("verifying")),
        TasksChanged(tasks=(landed("completed"),)),
    ]


def untimed_event(event: Event) -> Event:
    """``event``, with the tasks it changes untimed."""
    match event:
        case TaskChanged(task=task):
            return TaskChanged(task=untimed(task))
        case TasksChanged(tasks=tasks):
            return TasksChanged(tasks=tuple(untimed(task) for task in tasks))
        case _:
            return event


async def test_a_task_run_to_completion_carries_when_it_and_its_verification_ran() -> None:
    session, _, _ = session_for(claims_done, verification=verified(Steps(True)))
    await send(session, AddTask(task=TaskSpec(prompt="one")))
    await send(session, RunTasks())
    events = await asyncio.wait_for(idle(session), 5)
    snapshot = await snapshot_of(session)
    await session.close()

    running, verifying, _landed = timed_changes(events)[-3:]
    completed = [e for e in events if isinstance(e, TasksChanged)][-1].tasks[-1]
    started, verify_started, ended = (
        running.started_at,
        verifying.verify_started_at,
        completed.ended_at,
    )
    assert started is not None and verify_started is not None and ended is not None
    assert started < verify_started < ended
    assert (running.status, running.ended_at, running.verify_started_at) == ("running", None, None)
    assert (verifying.status, verifying.started_at, verifying.ended_at) == (
        "verifying",
        started,
        None,
    )
    assert (completed.status, completed.started_at, completed.verify_started_at) == (
        "completed",
        started,
        verify_started,
    )
    assert completed.verify_ended_at == ended
    assert snapshot.tasks == (completed,)


async def test_a_fallback_fix_runs_next_with_the_failed_tasks_settings() -> None:
    settings = Settings(model="opus", tool_access="full")
    session, _, launcher = session_for(
        keeps_claiming,
        claims_done,
        claims_done,
        verification=verified(Steps(False, False, True, True)),
        limits=Limits(max_attempts=1),
    )
    events = await asyncio.wait_for(
        run(session, TaskSpec(prompt="one", settings=settings), TaskSpec(prompt="two")), 5
    )
    # keeps_claiming is asked for a fix it doesn't make, so its work falls back.
    one, fix, two = board(events)
    assert (fix.fixes, fix.task.settings) == (one.id, settings)
    assert [launch.agent.task_id for launch in launcher.launches] == [one.id, fix.id, two.id]
    assert statuses(events) == ["completed", "completed", "completed"]


async def test_a_fallback_fix_is_shown_before_the_failed_task_ends() -> None:
    session, _, _ = session_for(
        keeps_claiming,
        claims_done,
        verification=verified(Steps(False, False, True)),
        limits=Limits(max_attempts=1),
    )
    events = await asyncio.wait_for(run(session, TaskSpec(prompt="one")), 5)
    fix_shown = first_board(events, lambda tasks: len(tasks) == 2)
    ended = first_board(events, lambda tasks: tasks[0].status not in UNSETTLED_STATUSES)
    assert fix_shown < ended


def first_board(events: list[Event], shows: Callable[[tuple[TaskState, ...]], bool]) -> int:
    """How many boards were published before the first that ``shows`` what's wanted."""
    boards = [e.tasks for e in events if isinstance(e, TasksChanged)]
    return next(i for i, tasks in enumerate(boards) if shows(tasks))


async def test_a_fix_completes_after_the_task_it_fixed_is_removed() -> None:
    sessions: list[WorkspaceHost] = []

    async def removes_what_it_fixes(call: Call) -> TurnEndReason:
        await call("get_task")
        await send(sessions[0], RemoveTask(task_id="1"))
        await call("complete_task", summary="fixed")
        return "completed"

    session, _, launcher = session_for(
        keeps_claiming,
        removes_what_it_fixes,
        claims_done,
        verification=verified(Steps(False, False, True, True)),
        limits=Limits(max_attempts=1),
    )
    sessions.append(session)
    events = await asyncio.wait_for(run(session, TaskSpec(prompt="one"), TaskSpec(prompt="two")), 5)
    assert not [e for e in events if isinstance(e, ErrorOccurred)]
    assert [launch.agent.task_id for launch in launcher.launches] == ["1", "3", "2"]
    assert [(t.id, t.status) for t in board(events)] == [("3", "completed"), ("2", "completed")]


async def test_a_fix_whose_work_is_gone_from_the_tree_gives_up_before_an_agent_starts() -> None:
    tree = FakeTree()

    async def loses_its_work(call: Call) -> TurnEndReason:
        reason = await keeps_claiming(call)
        tree.holding = False  # As if a task between it and its fix put its work aside.
        return reason

    session, _, launcher = session_for(
        loses_its_work,
        claims_done,
        verification=verified(Steps(False, False, True)),
        limits=Limits(max_attempts=1),
        tree=tree,
    )
    events = await asyncio.wait_for(run(session, TaskSpec(prompt="one")), 5)

    one, fix = board(events)
    assert [launch.agent.task_id for launch in launcher.launches] == [one.id]
    assert (one.status, fix.status) == ("unverified", "gave_up")
    assert fix.reason == (
        "Gave up: The work it fixes isn't in the coder's tree any more; look for it in git "
        "stash list."
    )


def file_step(path: Path, name: str) -> VerificationStep:
    code = f"import os, sys; sys.exit(0 if os.path.exists({str(path)!r}) else 1)"
    return VerificationStep(name=name, command=(sys.executable, "-c", code))


def tree_at(path: Path) -> FakeTree:
    """A coder tree at ``path``, a directory that exists, where real steps can run."""
    tree = FakeTree()
    tree.path = str(path)
    return tree


def step_fixer(root: Path) -> Callable[[Call], Awaitable[TurnEndReason]]:
    """An agent that fixes whichever step orbit says failed by creating its file."""
    prefix = "Fix the failed verification step: "

    async def fixer(call: Call) -> TurnEndReason:
        await call("get_task")
        reply = (await call("complete_task", summary="done")).text
        while reply.startswith(prefix):
            (root / reply.split("\n", 1)[0].removeprefix(prefix)).touch()
            reply = (await call("complete_task", summary="fixed")).text
        return "completed"

    return fixer


async def test_one_agent_fixes_failing_steps_one_after_another(tmp_path: Path) -> None:
    steps = tuple(file_step(tmp_path / name, name) for name in ("lint", "types", "tests"))
    runtime = LocalRuntime()
    session, _, launcher = session_for(
        step_fixer(tmp_path),
        verification=checking(steps, build_step_runner(ContainerSpawner(runtime))),
        habitat_runtime=runtime,
        tree=tree_at(tmp_path),
    )
    events = await asyncio.wait_for(run(session), 10)

    assert len(launcher.launches) == 1
    failed = [
        e.step for e in events if isinstance(e, VerificationFinished) and e.result == "failed"
    ]
    assert failed == [0, 1, 2]
    assert statuses(events) == ["completed"]
    assert board(events)[0].attempt == 3


async def test_verification_stops_at_the_first_failing_step(tmp_path: Path) -> None:
    steps = (file_step(tmp_path / "missing", "first"), file_step(tmp_path, "second"))
    runtime = LocalRuntime()
    session, _, _ = session_for(
        keeps_claiming,
        verification=checking(
            steps, build_step_runner(ContainerSpawner(runtime)), fallback_fixes=0
        ),
        limits=Limits(max_attempts=1),
        habitat_runtime=runtime,
        tree=tree_at(tmp_path),
    )
    events = await asyncio.wait_for(run(session), 10)
    assert {e.step for e in events if isinstance(e, VerificationFinished)} == {0}


async def test_the_fix_cap_survives_a_cancelled_and_restarted_run() -> None:
    fetched = asyncio.Event()

    async def waits_forever(call: Call) -> TurnEndReason:
        await call("get_task")
        fetched.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    session, _, launcher = session_for(
        keeps_claiming,
        waits_forever,
        keeps_claiming,
        verification=verified(Steps(False, False, False, False), fallback_fixes=1),
        limits=Limits(max_attempts=1),
    )
    await send(session, AddTask(task=TaskSpec(prompt="a")))
    await send(session, RunTasks())
    await asyncio.wait_for(fetched.wait(), 5)  # The fix is running.
    await send(session, CancelTurn())
    first = await asyncio.wait_for(idle(session), 5)
    assert statuses(first) == ["unverified", "cancelled"]

    await send(session, RunTasks())
    second = await asyncio.wait_for(idle(session), 5)

    assert len(launcher.launches) == 3
    assert statuses(second) == ["unverified", "unverified"]
    errors = [e.message for e in second if isinstance(e, ErrorOccurred)]
    assert errors == ["Verification step 'Unit tests' still fails after 1 fix attempts."]


async def test_tasks_with_tools_off_skip_verification() -> None:
    workspace = FakeWorkspace()
    steps = Steps()
    session, _, _ = session_for(claims_done, verification=verified(steps, workspace))
    events = await asyncio.wait_for(
        run(session, TaskSpec(prompt="a", settings=Settings(tool_access="off"))), 5
    )
    assert VerificationSkipped(task_id="1", reason="tools_off") in events
    assert steps.runs == [] and workspace.states == []
    assert statuses(events) == ["completed"]


async def test_tasks_that_change_no_files_skip_verification() -> None:
    steps = Steps()
    session, _, _ = session_for(claims_done, verification=verified(steps, FakeWorkspace("t", "t")))
    events = await asyncio.wait_for(run(session), 5)
    assert VerificationSkipped(task_id="1", reason="no_changes") in events
    assert steps.runs == []
    assert statuses(events) == ["completed"]


async def test_a_fix_that_changes_no_files_is_verified_before_its_task_completes() -> None:
    tree = {"state": "clean"}

    async def fingerprint(root: str) -> object:
        return tree["state"]

    async def edits_and_keeps_claiming(call: Call) -> TurnEndReason:
        tree["state"] = "edited"
        return await keeps_claiming(call)

    steps = Steps(False, False, True)
    session, _, _ = session_for(
        edits_and_keeps_claiming,
        claims_done,
        verification=checking((STEP,), steps, fingerprint),
        limits=Limits(max_attempts=1),
    )
    events = await asyncio.wait_for(run(session), 5)

    one, fix = board(events)
    assert fix.fixes == one.id
    assert not any(isinstance(e, VerificationSkipped) for e in events)
    assert len(steps.runs) == 3
    assert statuses(events) == ["completed", "completed"]


async def test_without_steps_the_greeting_says_so_and_a_run_lands_the_task_unverified() -> None:
    steps = Steps()
    session, _, launcher = session_for(
        claims_done, verification=checking((), steps), tree=FakeTree()
    )
    events = await asyncio.wait_for(run(session), 5)
    await session.close()

    [task] = board(events)
    assert isinstance(events[0], Snapshot)
    assert events[1] == Notice(message=NO_STEPS_NOTE)
    assert VerificationSkipped(task_id=task.id, reason="no_steps") in events
    merged = [(e.task_id, e.result) for e in events if isinstance(e, TaskMerged)]
    assert merged == [(task.id, "merged")]
    assert [launch.agent.role for launch in launcher.launches] == [CODER]
    assert steps.runs == []


async def test_a_task_whose_work_merged_says_so_itself() -> None:
    session, _, _ = session_for(claims_done, verification=checking((), Steps()), tree=FakeTree())
    events = await asyncio.wait_for(run(session), 5)
    await session.close()

    [task] = board(events)
    assert task.merge == "merged"


async def test_a_task_whose_work_merged_names_the_commit_it_landed_as() -> None:
    session, _, _ = session_for(claims_done, verification=checking((), Steps()), tree=FakeTree())
    events = await asyncio.wait_for(run(session), 5)
    await session.close()

    [task] = board(events)
    merged = [e.commit for e in events if isinstance(e, TaskMerged)]
    assert (task.commit, merged) == ("c1", ["c1"])


async def test_a_task_that_landed_keeps_its_commit_when_a_later_merge_conflicts() -> None:
    events: list[Event] = []

    async def publish(event: Event) -> None:
        events.append(event)

    tasks = Tasks(TaskBoard(), publish)
    task_id = tasks.board.add(TaskSpec(prompt="a"))
    await tasks.note_merge(TaskMerged(task_id=task_id, result="merged", commit="c1"))
    await tasks.note_merge(TaskMerged(task_id=task_id, result="conflict", detail="it clashes"))

    published = timed_changes(events)[-1]
    assert (published.merge, published.commit) == ("conflict", "c1")


async def test_a_task_cancelled_before_landing_names_no_commit() -> None:
    fetched = asyncio.Event()

    async def waits_forever(call: Call) -> TurnEndReason:
        await call("get_task")
        fetched.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    session, _, _ = session_for(waits_forever, tree=FakeTree())
    await send(session, AddTask(task=TaskSpec(prompt="a")))
    await send(session, RunTasks())
    await asyncio.wait_for(fetched.wait(), 5)
    await send(session, CancelTurn())
    events = await asyncio.wait_for(idle(session), 5)
    await session.close()

    [task] = board(events)
    assert (task.status, task.commit) == ("cancelled", None)


@pytest.mark.parametrize(("after", "reason"), [("b", "no_steps"), ("a", "no_changes")])
async def test_a_work_lane_without_steps_skips_verification_saying_why(
    after: str, reason: SkipReason
) -> None:
    events: list[Event] = []

    async def publish(event: Event) -> None:
        events.append(event)

    tasks = Tasks(TaskBoard(), publish)
    task_id = tasks.board.add(TaskSpec(prompt="Add a flag."))
    verification = checking((), Steps(), FakeWorkspace("a", after))
    desk = desk_for(publish, claims_done)
    lane = WorkLane(desk, tasks, verifier_of(verification, tasks, publish), Beside())
    try:
        assert await asyncio.wait_for(lane.run(), 5) == "finished"
    finally:
        await desk.stop()
    assert VerificationSkipped(task_id=task_id, reason=reason) in events
    assert tasks.board.get(task_id).status == "completed"


async def test_tasks_are_verified_when_the_tree_cannot_be_read() -> None:
    steps = Steps(True)
    session, _, _ = session_for(
        claims_done, verification=verified(steps, FakeWorkspace(None, None))
    )
    events = await asyncio.wait_for(run(session), 5)
    assert steps.runs == ["Unit tests"]
    assert statuses(events) == ["completed"]


async def test_usage_arriving_after_the_task_was_removed_is_skipped() -> None:
    tasks = TaskBoard()
    task_id = tasks.add(TaskSpec(prompt="a"))

    async def claims_done_then_removed(call: Call) -> TurnEndReason:
        reason = await claims_done(call)
        # The task is completed now, so the user may remove it before the usage arrives.
        tasks.set_status(task_id, "completed", NOW)
        tasks.remove(task_id)
        return reason

    agents, launcher = agents_for(claims_done_then_removed)
    launcher.usages = [(Usage(input_tokens=10),)]
    events: list[Event] = []

    async def publish(event: Event) -> None:
        events.append(event)

    desk = AgentDesk(agents, publish)
    outcome = await asyncio.wait_for(
        AgentRun(task_id, Tasks(tasks, publish), None, desk).run(None, "."), 5
    )
    assert outcome.status == "completed"
    assert AgentExited(agent_id="agent-1", reason="finished") in events
    assert not [e for e in events if isinstance(e, ErrorOccurred | TasksChanged)]


async def test_usage_arriving_after_the_task_was_removed_is_saved_in_what_the_session_spent() -> (
    None
):
    store = FakeStore()
    session, _, launcher = session_for(store=store)
    await send(session, AddTask(task=TaskSpec(prompt="a")))
    tasks = board_of(session)

    async def claims_done_then_removed(call: Call) -> TurnEndReason:
        reason = await claims_done(call)
        tasks.set_status("1", "completed", NOW)
        tasks.remove("1")
        return reason

    launcher.scripts = [claims_done_then_removed]
    launcher.usages = [(Usage(input_tokens=10),)]
    desk = desk_of(session)
    assert desk is not None
    await asyncio.wait_for(AgentRun("1", tasks_of(session), None, desk).run(None, "."), 5)
    assert store.last.spent == Usage(input_tokens=10)
    await session.close()


async def test_a_turns_usage_publishes_its_task_alone_and_saves_nothing() -> None:
    tasks = TaskBoard()
    task_id = tasks.add(TaskSpec(prompt="a"))
    tasks.add(TaskSpec(prompt="b"))
    agents, launcher = agents_for(claims_done)
    launcher.usages = [(Usage(input_tokens=10),)]
    events: list[Event] = []
    saves: list[Usage] = []

    async def publish(event: Event) -> None:
        events.append(event)

    async def changed() -> None:
        saves.append(tasks.get(task_id).usage)

    desk = AgentDesk(agents, publish)
    run = AgentRun(task_id, Tasks(tasks, publish, changed), None, desk)
    await asyncio.wait_for(run.run(None, "."), 5)
    assert tasks.get(task_id).usage == Usage(input_tokens=10)
    assert TaskChanged(task=tasks.get(task_id)) in events
    assert not any(isinstance(event, TasksChanged) for event in events)
    assert saves == []


async def test_a_failure_saving_a_change_the_board_made_is_refused_as_internal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, _, _ = session_for()
    await send(session, AddTask(task=TaskSpec(prompt="a")))

    async def broken(contents: object) -> None:
        raise ValueError("saving tripped")

    monkeypatch.setattr(session.saved_session, "save", broken)
    queued(session)
    await send(session, RemoveTask(task_id="1"))
    events = queued(session)
    assert board_of(session).tasks == ()  # Refused partway, so the change stands.
    assert not [e for e in events if isinstance(e, ErrorOccurred | CommandAccepted)]
    refused = [e for e in events if isinstance(e, CommandRefused)]
    assert [(e.code, e.message) for e in refused] == [
        (INTERNAL, "Orbit failed to handle RemoveTask: saving tripped")
    ]
    monkeypatch.undo()  # Closing saves the session too.
    await session.close()


async def test_an_unexpected_error_in_the_work_lane_is_reported() -> None:
    tree = FakeTree()
    tree.failures["show"] = ValueError("the lane tripped")
    # A coder's task quoting the diff has the work lane ask git for it as the first task lands.
    notes = Trigger(on="task_landed", role=CODER, prompt="Note {diff}", when={"role": CODER})
    triggers = {**TRIGGERS, "notes": notes}
    session, _, launcher = session_for(
        claims_done, claims_done, tree=tree, review=True, triggers=triggers
    )
    events = await asyncio.wait_for(run(session, TaskSpec(prompt="a"), TaskSpec(prompt="b")), 5)
    message = "The work lane stopped on an unexpected error: the lane tripped"
    assert ErrorOccurred(code=INTERNAL, message=message) in events
    assert len(launcher.launches) == 1


class TimesOutFirst(Steps):
    """A step runner whose first run raises a TimeoutError of its own, then passes."""

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        if not self.runs:
            self.runs.append(step.name)
            raise TimeoutError("pipe timed out")
        return await super().__call__(step, root, place)


async def test_a_task_raising_its_own_timeout_ends_in_error_and_the_lane_goes_on() -> None:
    verification = verified(TimesOutFirst(True))
    session, _, launcher = session_for(claims_done, claims_done, verification=verification)
    events = await asyncio.wait_for(run(session, TaskSpec(prompt="a"), TaskSpec(prompt="b")), 5)
    assert ErrorOccurred(agent_id="agent-1", code=AGENT_FAILED, message="pipe timed out") in events
    assert not any(isinstance(e, ErrorOccurred) and e.code == INTERNAL for e in events)
    assert len(launcher.launches) == 2
    assert [task.status for task in board(events)] == ["error", "completed"]


async def test_a_task_whose_lane_crashes_ends_in_error() -> None:
    tree = FakeTree()
    tree.failures["prepare"] = ValueError("boom")
    session, _, launcher = session_for(claims_done, tree=tree)
    events = await asyncio.wait_for(run(session, TaskSpec(prompt="a")), 5)
    message = "The work lane stopped on an unexpected error: boom"
    assert ErrorOccurred(code=INTERNAL, message=message) in events
    assert launcher.launches == []
    [task] = board(events)
    assert (task.status, task.reason, task.reason_detail) == ("error", BUG, "boom")


async def test_a_task_whose_tree_cant_be_readied_ends_in_error_saying_why() -> None:
    tree = FakeTree()
    message = "git worktree add failed\nfatal: no space left on device"
    tree.failures["prepare"] = TreeFailed(message)
    session, _, _ = session_for(claims_done, tree=tree)
    events = await asyncio.wait_for(run(session, TaskSpec(prompt="a")), 5)
    assert ErrorOccurred(code=GIT_FAILED, message=message) in events
    [task] = board(events)
    assert (task.status, task.reason, task.reason_detail) == (
        "error",
        "Error: git worktree add failed",
        message,
    )


async def test_a_task_whose_host_wont_start_ends_in_error_as_its_agent_failing() -> None:
    # The first start is the gateway's, as the session opens its habitat; the second the task's.
    session, _, launcher = session_for(claims_done, host=FailingHost(failures=2))
    events = await asyncio.wait_for(run(session, TaskSpec(prompt="a")), 5)
    message = "Orbit's MCP server failed to start."
    assert launcher.launches == []
    assert ErrorOccurred(code=AGENT_FAILED, message=message) in events
    [task] = board(events)
    assert (task.status, task.reason_detail) == ("error", message)


async def test_a_task_cancelled_as_the_session_closes_is_just_cancelled() -> None:
    working = asyncio.Event()

    async def works_forever(call: Call) -> TurnEndReason:
        await call("get_task")
        working.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    session, _, _ = session_for(works_forever)
    await send(session, AddTask(task=TaskSpec(prompt="a")))
    await send(session, RunTasks())
    await asyncio.wait_for(working.wait(), 5)
    await session.close()
    [task] = board(queued(session))
    assert (task.status, task.reason, task.reason_detail) == ("cancelled", CANCELLED, "")


async def test_cancelling_a_run_before_it_starts_is_no_error() -> None:
    session, _, launcher = session_for(claims_done)
    await send(session, AddTask(task=TaskSpec(prompt="a")))
    await send(session, RunTasks())
    await send(session, CancelTurn())  # The run's task hasn't had a chance to start yet.
    events = await asyncio.wait_for(idle(session), 5)
    assert not any(isinstance(e, ErrorOccurred) for e in events)
    assert statuses(events) == ["pending"] and launcher.launches == []
