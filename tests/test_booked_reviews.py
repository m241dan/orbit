import asyncio
from collections.abc import Callable

import pytest

from orbit.agent.application.limit_pause import LimitPause
from orbit.agent.application.ports import Reply
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.reviews import (
    BatchSnapshot,
    LaneSnapshot,
    PlannerSnapshot,
    ReviewJob,
    SuperReview,
)
from orbit.agent.domain.roles import Role, RoleTools
from orbit.agent.domain.sessions import SessionRecord
from orbit.agent.domain.triggers import Trigger
from orbit.execution import ignore_awaited
from orbit.protocol import (
    CODER,
    INTERNAL,
    INVALID,
    LESSONS_WRITER,
    REVIEWER,
    SUPER_LENS_REVIEWERS,
    SUPER_REVIEW,
    ActivateSession,
    CancelTurn,
    CommandRefused,
    EditTask,
    ErrorOccurred,
    Event,
    ReviewStatus,
    RunTasks,
    TaskListChanged,
    TaskSpec,
    TaskState,
    TurnEndReason,
)
from tests.agent_fakes import (
    ROLES,
    TRIGGERS,
    Call,
    FakeTree,
    Script,
    board,
    claims_done,
    refused,
    send,
    session_for,
    settle,
    start,
    suggests,
    super_every,
)
from tests.session_builders import opened, saved, store_with
from tests.task_rows_helpers import reread
from tests.waiting import eventually

AUDIT = "audit"
LOOK = "look"

AUDITS = Trigger(
    on="commits", role=CODER, prompt="Audit at {commit}.", every=1, when={"origin": "manual"}
)


def looks(draft: bool = False) -> Trigger:
    return Trigger(
        on="task_finished",
        role=REVIEWER,
        prompt="Look around.",
        when={"role": CODER},
        guards=("not-queued",),
        draft=draft,
    )


def triggers_with(super_reviews: int, **own: Trigger) -> dict[str, Trigger]:
    off = TRIGGERS["review"].model_copy(update={"enabled": False})
    return {**super_every(super_reviews), "review": off, **own}


def shown(tasks: tuple[TaskState, ...]) -> list[tuple[str, str, str]]:
    return [(state.task.role, state.origin, state.queued_as) for state in tasks]


def gated(gate: asyncio.Event) -> Script:
    """A reviewer that claims done once ``gate`` opens."""

    async def review(call: Call) -> TurnEndReason:
        await call("get_task")
        await gate.wait()
        await call("complete_task", summary="Looked")
        return "completed"

    return review


def refusals(events: list[Event]) -> list[CommandRefused]:
    return [event for event in events if isinstance(event, CommandRefused)]


def any_refused(events: list[Event]) -> bool:
    return bool(refusals(events))


def latest_board(events: list[Event]) -> tuple[TaskState, ...]:
    return board(events) if any(isinstance(e, TaskListChanged) for e in events) else ()


def super_reviews(events: list[Event]) -> bool:
    return any(state.task.role in SUPER_LENS_REVIEWERS for state in latest_board(events))


LENSES = (claims_done,) * len(SUPER_LENS_REVIEWERS)

LENS_TASKS = [(role, SUPER_REVIEW, "review") for role in SUPER_LENS_REVIEWERS]


async def super_review_queued(
    session: WorkspaceHost, gate: asyncio.Event, events: list[Event]
) -> list[Event]:
    collecting = asyncio.ensure_future(settle(session, events))
    await eventually(lambda: super_reviews(events))
    gate.set()
    return await asyncio.wait_for(collecting, 10)


async def test_a_commits_triggers_task_of_another_role_holds_back_suggestions_pending() -> None:
    session, _, _ = session_for(
        *[claims_done] * 4, tree=FakeTree(), review=True, triggers=triggers_with(2, audit=AUDITS)
    )
    await start(session, "One.", "Two.")
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()

    assert shown(board(events)) == [
        (CODER, "manual", "task"),
        (CODER, "manual", "task"),
        (CODER, AUDIT, "review"),
        (CODER, AUDIT, "review"),
    ]


async def test_a_commits_triggers_task_of_another_role_cant_be_edited() -> None:
    session, _, _ = session_for(
        claims_done, claims_done, tree=FakeTree(), review=True, triggers={AUDIT: AUDITS}
    )
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await send(session, EditTask(task_id="2", task=TaskSpec(prompt="Audit again.")))
    events = await asyncio.wait_for(settle(session, events), 10)
    await session.close()

    assert refused(INVALID, "Reviews can't be edited; remove it instead.") in events
    [_, audit] = board(events)
    assert (audit.origin, audit.task.prompt) == (AUDIT, "Audit at c1.")


async def test_a_reviewer_task_from_a_trigger_booking_no_review_holds_back_nothing() -> None:
    gate = asyncio.Event()
    session, _, _ = session_for(
        claims_done,
        claims_done,
        *LENSES,
        reviewers=(gated(gate),),
        tree=FakeTree(),
        review=True,
        triggers=triggers_with(2, look=looks()),
    )
    await start(session, "One.", "Two.")
    events = await super_review_queued(session, gate, [])
    await session.close()

    assert shown(board(events)) == [
        (CODER, "manual", "task"),
        (CODER, "manual", "task"),
        (REVIEWER, LOOK, "task"),
        *LENS_TASKS,
    ]


def draft_waits(events: list[Event]) -> bool:
    return [state.status for state in latest_board(events)] == ["completed", "draft"]


@pytest.mark.parametrize("draft", [False, True])
async def test_a_reviewer_task_from_a_trigger_booking_no_review_can_be_edited(
    draft: bool,
) -> None:
    session, _, _ = session_for(
        claims_done,
        reviewers=(claims_done, claims_done),
        tree=FakeTree(),
        review=True,
        triggers={LOOK: looks(draft)},
    )
    await start(session)
    events = await asyncio.wait_for(settle(session, until=draft_waits if draft else None), 10)
    assert [state.status for state in board(events)][1] == ("draft" if draft else "completed")
    closer = TaskSpec(prompt="Look closer.", role=REVIEWER)
    await send(session, EditTask(task_id="2", task=closer))
    events = await asyncio.wait_for(settle(session, events), 10)
    await session.close()

    assert refusals(events) == []
    [_, look] = board(events)
    assert (look.origin, look.queued_as, look.task.prompt) == (LOOK, "task", "Look closer.")


AUDITOR = "auditor"

AUDITOR_IN = {
    lane: {
        **ROLES,
        AUDITOR: Role(
            instructions="Audit the code.",
            verify=False,
            lane=lane,
            workspace="snapshot",
            tools=RoleTools(orbit=ROLES[REVIEWER].tools.orbit),
        ),
    }
    for lane in ("work", "review")
}

AUDITOR_AUDITS = AUDITS.model_copy(update={"role": AUDITOR})

LANES = pytest.mark.parametrize("lane", ["work", "review"])

LIMIT = "You've hit your session limit · resets 6pm (UTC)"


def auditing(
    lane: str,
    *scripts: Script,
    reviewers: tuple[Script, ...] = (),
    errors: list[str] | None = None,
    **triggers: Trigger,
) -> WorkspaceHost:
    session, _, launcher = session_for(
        *scripts,
        reviewers=reviewers,
        tree=FakeTree(),
        review=True,
        roles=AUDITOR_IN[lane],
        triggers={AUDIT: AUDITOR_AUDITS, **triggers},
        pause=LimitPause(sleep=ignore_awaited),
    )
    if errors is not None:
        launcher.turn_errors = errors
    return session


def open_batches(events: list[Event]) -> list[int]:
    return [event.open_batches for event in events if isinstance(event, ReviewStatus)]


def titled(tasks: tuple[TaskState, ...]) -> list[tuple[str, str, str | None, str]]:
    return [(t.task.role, t.origin, t.batch, t.task.prompt.split("\n")[0]) for t in tasks]


@LANES
async def test_a_booked_task_of_another_role_has_its_suggestions_reviewed_once_it_ends(
    lane: str,
) -> None:
    session = auditing(
        lane,
        claims_done,
        suggests("Add tests"),
        claims_done,
        reviewers=(claims_done, claims_done),
        review=TRIGGERS["review"],
    )
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()

    assert titled(board(events)) == [
        (CODER, "manual", None, "Make it faster."),
        (REVIEWER, "review", None, "Review commit c1"),
        (AUDITOR, AUDIT, None, "Audit at c1."),
        (CODER, AUDIT, "batch-2", "Add tests"),
        (REVIEWER, "review", None, "Review the 1 commits made for review batch-2"),
    ]
    assert open_batches(events)[-1] == 0


@pytest.mark.parametrize(
    ("lane", "trigger"),
    [("work", AUDITS), ("work", AUDITOR_AUDITS), ("review", AUDITOR_AUDITS)],
    ids=["coder landing", "auditor in the work lane", "auditor in the review lane"],
)
async def test_a_booked_task_of_another_role_suggesting_nothing_closes_its_batch(
    lane: str, trigger: Trigger
) -> None:
    session = auditing(lane, claims_done, claims_done, audit=trigger)
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()

    assert [(t.origin, t.status) for t in board(events)] == [
        ("manual", "completed"),
        (AUDIT, "completed"),
    ]
    assert open_batches(events)[-2:] == [1, 0]


def reports(error: str, errors: list[str]) -> Script:
    async def errs(call: Call) -> TurnEndReason:
        errors.append(error)
        return "error"

    return errs


@LANES
async def test_a_booked_task_of_another_role_failing_closes_its_batch(lane: str) -> None:
    errors: list[str] = []
    session = auditing(lane, claims_done, reports("Agent crashed", errors), errors=errors)
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()

    assert [t.status for t in board(events)] == ["completed", "error"]
    assert open_batches(events)[-2:] == [1, 0]


def hangs_once_started(started: asyncio.Event) -> Script:
    """An agent that fetches its task, sets ``started``, and works until stopped."""

    async def works(call: Call) -> TurnEndReason:
        await call("get_task")
        started.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    return works


@LANES
async def test_a_booked_task_of_another_role_stopped_by_you_closes_its_batch(lane: str) -> None:
    started = asyncio.Event()
    session = auditing(lane, claims_done, hangs_once_started(started))
    await start(session)
    await asyncio.wait_for(started.wait(), 10)
    await send(session, CancelTurn(lane=lane))
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()

    assert [t.status for t in board(events)] == ["completed", "cancelled"]
    assert open_batches(events)[-2:] == [1, 0]


def all_completed(count: int) -> Callable[[list[Event]], bool]:
    return lambda events: [t.status for t in latest_board(events)] == ["completed"] * count


@LANES
async def test_a_booked_task_of_another_role_left_to_run_again_suggests_into_its_batch_after(
    lane: str,
) -> None:
    errors: list[str] = []
    scripts = (claims_done, reports(LIMIT, errors), suggests("Add tests"), claims_done)
    session = auditing(lane, *scripts, errors=errors)
    await start(session)
    events = await asyncio.wait_for(settle(session, until=all_completed(3)), 10)
    await session.close()

    assert titled(board(events)) == [
        (CODER, "manual", None, "Make it faster."),
        (AUDITOR, AUDIT, None, "Audit at c1."),
        (CODER, AUDIT, "batch-1", "Add tests"),
    ]
    assert open_batches(events)[-1] == 0


async def test_a_booked_task_the_work_lane_runs_again_once_it_failed_ends_its_batch_once() -> None:
    errors: list[str] = []
    replies: list[Reply] = []
    failing = reports("Agent crashed", errors)
    auditor = suggests("Add tests", replies=replies)
    session = auditing("work", claims_done, failing, auditor, errors=errors)
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await send(session, RunTasks())
    ran_again = all_completed(2)
    events = await asyncio.wait_for(settle(session, events, until=ran_again), 10)
    await session.close()

    assert [reply.text for reply in replies] == [
        "This review's suggestions are closed: its batch is over."
    ]
    assert INTERNAL not in [event.code for event in events if isinstance(event, ErrorOccurred)]
    assert open_batches(events)[-1] == 0


async def test_a_reviewers_review_still_ends_its_batch_once() -> None:
    session, _, _ = session_for(
        claims_done,
        claims_done,
        reviewers=(suggests("Add tests"), claims_done),
        tree=FakeTree(),
        review=True,
        triggers={"review": TRIGGERS["review"]},
    )
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()

    assert titled(board(events)) == [
        (CODER, "manual", None, "Make it faster."),
        (REVIEWER, "review", None, "Review commit c1"),
        (CODER, "review", "batch-1", "Add tests"),
        (REVIEWER, "review", None, "Review the 1 commits made for review batch-1"),
    ]
    assert open_batches(events)[-1] == 0


AUDITED = (
    TaskState(id="1", task=TaskSpec(prompt="One.")),
    TaskState(id="2", task=TaskSpec(prompt="Audit at c0."), origin=AUDIT, queued_as="review"),
)

AUDITING = LaneSnapshot(
    planner=PlannerSnapshot(next_batch=2, batches={"batch-1": BatchSnapshot(round=1, cap=10)}),
    jobs={"2": ReviewJob(commits=("c0",), round=1, kind=SuperReview())},
    batches={"2": "batch-1"},
)

LOOKING = (
    TaskState(id="1", task=TaskSpec(prompt="One.")),
    TaskState(id="2", task=TaskSpec(prompt="Look around.", role=REVIEWER), origin=LOOK),
    TaskState(
        id="3", task=TaskSpec(prompt="Look again.", role=REVIEWER), status="draft", origin=LOOK
    ),
)


def read_back(*tasks: TaskState, reviews: LaneSnapshot | None = None) -> SessionRecord:
    record = reread(saved("auth", *tasks, reviews=reviews))
    assert isinstance(record, SessionRecord)
    return record


async def opening(
    record: SessionRecord, *scripts: Script, reviewers: tuple[Script, ...] = ()
) -> tuple[WorkspaceHost, list[Event]]:
    session, _, _ = session_for(
        *scripts,
        reviewers=reviewers,
        tree=FakeTree(),
        review=True,
        triggers=triggers_with(1),
        store=store_with(record),
    )
    return session, await opened(session, ActivateSession(session="auth"))


async def test_a_saved_review_of_another_role_still_holds_back_suggestions_pending() -> None:
    record = read_back(*AUDITED, reviews=AUDITING)
    session, events = await opening(record, claims_done, claims_done)
    await send(session, RunTasks())
    events = await asyncio.wait_for(settle(session, events), 10)
    await session.close()

    assert shown(board(events)) == [(CODER, "manual", "task"), (CODER, AUDIT, "review")]


async def test_a_saved_review_of_another_role_still_cant_be_edited() -> None:
    session, events = await opening(read_back(*AUDITED, reviews=AUDITING))
    await send(session, EditTask(task_id="2", task=TaskSpec(prompt="Audit again.")))
    events = await asyncio.wait_for(settle(session, events, until=any_refused), 10)
    await session.close()

    assert refused(INVALID, "Reviews can't be edited; remove it instead.") in events


async def test_a_saved_reviewer_task_booking_no_review_still_holds_back_nothing() -> None:
    gate = asyncio.Event()
    record = read_back(*LOOKING[:2])
    session, events = await opening(record, claims_done, *LENSES, reviewers=(gated(gate),))
    await send(session, RunTasks())
    events = await super_review_queued(session, gate, events)
    await session.close()

    assert shown(board(events)) == [
        (CODER, "manual", "task"),
        (REVIEWER, LOOK, "task"),
        *LENS_TASKS,
    ]


CLOSER = TaskSpec(prompt="Look closer.", role=REVIEWER)


def looks_closer(events: list[Event]) -> bool:
    return any(state.task == CLOSER for state in latest_board(events))


@pytest.mark.parametrize("task_id", ["2", "3"])
async def test_a_saved_reviewer_task_booking_no_review_can_still_be_edited(task_id: str) -> None:
    looking = (claims_done, claims_done)
    session, events = await opening(read_back(*LOOKING), reviewers=looking)
    await send(session, EditTask(task_id=task_id, task=CLOSER))
    events = await asyncio.wait_for(settle(session, events, until=looks_closer), 10)
    await session.close()

    assert refusals(events) == []
    assert board(events)[int(task_id) - 1].task == CLOSER


LESSONS = "lessons"

DRAFTS_LESSONS = Trigger(
    on="commits",
    role=LESSONS_WRITER,
    prompt="Draft lessons at {commit}.",
    every=1,
    when={"origin": "manual"},
)


def lesson_drafted(events: list[Event]) -> bool:
    return [t.status for t in latest_board(events)] == ["completed", "completed", "draft"]


async def test_a_booked_lessons_writers_suggestion_is_added_as_a_draft_in_its_batch() -> None:
    replies: list[Reply] = []
    session, _, _ = session_for(
        claims_done,
        suggests("Add a lesson", replies=replies),
        tree=FakeTree(),
        review=True,
        triggers={LESSONS: DRAFTS_LESSONS},
    )
    await start(session)
    events = await asyncio.wait_for(settle(session, until=lesson_drafted), 10)
    await session.close()

    assert [reply.text for reply in replies] == ["Added as draft task 3 for the user to accept."]
    assert titled(board(events)) == [
        (CODER, "manual", None, "Make it faster."),
        (LESSONS_WRITER, LESSONS, None, "Draft lessons at c1."),
        (CODER, LESSONS, "batch-1", "Add a lesson"),
    ]
    assert open_batches(events)[-1] == 1
