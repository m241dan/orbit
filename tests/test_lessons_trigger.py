import asyncio
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from orbit.agent.application.ports import Reply, TreeFailed
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.reviews import KnowledgeCount, SuperReviewCount
from orbit.agent.domain.sessions import SessionRecord
from orbit.agent.domain.triggers import Trigger, trigger_tab
from orbit.protocol import (
    CODER,
    GIT_FAILED,
    KNOWLEDGE_REVIEW,
    LESSONS,
    LESSONS_WRITER,
    NOT_CONFIGURED,
    REVIEW_ORIGIN,
    SUPER_LENS_REVIEWERS,
    SUPER_REVIEW,
    AcceptTask,
    CommandRefused,
    ErrorOccurred,
    Event,
    FindingState,
    FireTrigger,
    RunTasks,
    TaskSpec,
    TaskState,
    TurnEndReason,
)
from tests.agent_fakes import (
    SHIPPED_TRIGGERS,
    WORKSPACE,
    Call,
    FakeStore,
    FakeTree,
    Script,
    board,
    boards,
    claims_done,
    counted_on,
    events_until,
    lane_of,
    of_type,
    refused,
    send,
    session_for,
    settle,
    start,
    suggests,
)

ONLY_LESSONS = {LESSONS: SHIPPED_TRIGGERS[LESSONS]}
OPENING = (
    "Draft changes to this project's lessons at commit {}, as your instructions say: read the"
    " findings since your last run with list_findings, read the current lessons, and suggest only"
    " what the findings show repeating."
)
FIRST_RUN = (
    "This is your first run; call list_findings without since, and read only the window your"
    " instructions give."
)
LAST_RUN = "Your last run was at commit {0}; call list_findings with since set to {0}."
SINCE = "Commits since the last lessons run:"
SUPER_COUNT = SuperReviewCount(
    3, "s0", 2, {"src/a.py": 1}, KnowledgeCount({KNOWLEDGE_REVIEW: "k0"})
)


def session(
    *scripts: Any, triggers: Mapping[str, Trigger] = ONLY_LESSONS, **options: Any
) -> WorkspaceHost:
    options.setdefault("tree", FakeTree())
    host, _, _ = session_for(*scripts, review=True, triggers=triggers, **options)
    return host


def stored(count: SuperReviewCount) -> FakeStore:
    store = FakeStore(workspace_id=WORKSPACE)
    store.count = count
    return store


def lessons_runs(events: list[Event]) -> list[TaskState]:
    return [state for state in board(events) if state.task.role == LESSONS_WRITER]


async def land(host: WorkspaceHost, events: list[Event], prompt: str) -> list[Event]:
    await start(host, prompt)
    return await asyncio.wait_for(settle(host, events), 10)


async def due_on(host: WorkspaceHost, count: int = 9) -> None:
    await counted_on(host)
    planner = lane_of(host).planner
    planner.counts = {**planner.counts, LESSONS: count}


async def test_ten_planned_landings_queue_one_lessons_run_in_its_tab_naming_no_last_commit() -> (
    None
):
    host = session(*[claims_done] * 11)
    for n in range(1, 11):
        host._board.accept(host._board.add_draft(TaskSpec(prompt=f"Planned {n}"), "planner"))
    await send(host, RunTasks())
    events = await asyncio.wait_for(settle(host), 10)
    await host.close()
    [run] = lessons_runs(events)
    assert (run.origin, run.queued_as) == (LESSONS, "review")
    assert trigger_tab(SHIPPED_TRIGGERS, run.origin, run.task.role) == "lessons"
    assert run.task.prompt == "\n\n".join([OPENING.format("c10"), FIRST_RUN])
    assert lane_of(host).planner.counts[LESSONS] == 0


async def test_the_next_run_names_the_last_and_lists_the_commits_since_leaving_the_rest() -> None:
    tree = FakeTree()
    tree.since["c1"] = ["Add A", "Add B"]
    host = session(*[claims_done] * 4, tree=tree, store=stored(SUPER_COUNT))
    await due_on(host)
    events = await land(host, [], "one")
    planner = lane_of(host).planner
    planner.counts = {**planner.counts, LESSONS: 9}
    events = await land(host, events, "two")
    await host.close()
    [_, second] = lessons_runs(events)
    assert second.task.prompt == "\n\n".join(
        [OPENING.format("c2"), LAST_RUN.format("c1"), f"{SINCE}\n- Add A\n- Add B"]
    )
    count = planner.super_count
    assert (count.since_super, count.last_super_commit, count.super_reviews, count.sampled) == (
        3,
        "s0",
        2,
        {"src/a.py": 1},
    )
    assert count.knowledge == KnowledgeCount({KNOWLEDGE_REVIEW: "k0", LESSONS: "c2"})


async def test_a_super_review_due_on_the_same_landing_lists_every_commit_since_its_last() -> None:
    tree = FakeTree()
    tree.since["s0"] = ["Add A", "Add B"]
    tree.since["l0"] = ["Add B"]
    count = SuperReviewCount(9, "s0", 1, {}, KnowledgeCount({LESSONS: "l0"}))
    triggers = {SUPER_REVIEW: SHIPPED_TRIGGERS[SUPER_REVIEW], **ONLY_LESSONS}
    lenses = [claims_done] * len(SUPER_LENS_REVIEWERS)
    host = session(
        claims_done, *lenses, claims_done, tree=tree, triggers=triggers, store=stored(count)
    )
    await due_on(host)
    events = await land(host, [], "one")
    await host.close()
    [lens_prompt] = {t.task.prompt for t in board(events) if t.task.role in SUPER_LENS_REVIEWERS}
    assert "Commits since the last super review:\n- Add A\n- Add B" in lens_prompt
    [run] = lessons_runs(events)
    assert run.task.prompt == "\n\n".join(
        [OPENING.format("c1"), LAST_RUN.format("l0"), f"{SINCE}\n- Add B"]
    )
    planner = lane_of(host).planner
    assert (planner.last_super_commit, planner.super_reviews) == ("c1", 2)
    assert planner.knowledge.commits == {LESSONS: "c1"}


async def test_a_lessons_runs_commit_is_saved_and_the_next_session_lists_since_it() -> None:
    store = stored(SuperReviewCount())
    first = session(claims_done, claims_done, store=store)
    await due_on(first)
    await land(first, [], "one")
    await first.close()
    saved = store.counts[-1]
    assert saved.knowledge.commits == {LESSONS: "c1"}
    tree = FakeTree()
    tree.since["c1"] = ["Add A"]
    second = session(claims_done, claims_done, tree=tree, store=stored(saved))
    await due_on(second)
    events = await land(second, [], "two")
    await second.close()
    [run] = lessons_runs(events)
    assert run.task.prompt.split("\n\n")[1:] == [LAST_RUN.format("c1"), f"{SINCE}\n- Add A"]


def drafted(events: list[Event]) -> bool:
    return any(state.status == "draft" for state in board(events))


def accepted(events: list[Event]) -> bool:
    return not drafted(events)


def find_drafts(events: list[Event]) -> list[TaskState]:
    return [state for state in board(events) if state.status == "draft"]


def find_first_accepted(events: list[Event], task_id: str) -> TaskState:
    shown = [state for tasks in boards(events) for state in tasks if state.id == task_id]
    return next(state for state in shown if state.status != "draft")


async def test_a_lessons_runs_suggestion_is_a_draft_in_its_batch_that_accepting_queues() -> None:
    host = session(claims_done, suggests("Add a lesson"), claims_done)
    await due_on(host)
    await start(host, "one")
    events = await asyncio.wait_for(settle(host, until=drafted), 10)
    [draft] = find_drafts(events)
    [run] = lessons_runs(events)
    assert (draft.task.role, draft.origin, draft.batch) == (CODER, LESSONS, "batch-1")
    assert run.status == "completed"
    await send(host, AcceptTask(task_id=draft.id))
    events = await asyncio.wait_for(settle(host, events, until=accepted), 10)
    await host.close()
    queued = find_first_accepted(events, draft.id)
    assert (queued.status, queued.batch) == ("pending", "batch-1")


async def test_lessons_fired_by_hand_runs_at_the_base_restarting_only_its_count() -> None:
    host = session(claims_done, store=stored(SUPER_COUNT))
    await due_on(host, 4)
    await send(host, FireTrigger(trigger=LESSONS))
    events = await asyncio.wait_for(settle(host), 10)
    await host.close()
    [run] = lessons_runs(events)
    assert (run.origin, run.task.prompt) == (
        LESSONS,
        "\n\n".join([OPENING.format("base"), FIRST_RUN]),
    )
    planner = lane_of(host).planner
    assert planner.counts[LESSONS] == 0
    assert planner.counts[SUPER_REVIEW] == 3
    assert planner.knowledge.commits == {KNOWLEDGE_REVIEW: "k0", LESSONS: "base"}
    assert (planner.last_super_commit, planner.super_reviews) == ("s0", 2)


def reads_findings_since_last_run(replies: list[Reply]) -> Script:
    async def writes(call: Call) -> TurnEndReason:
        brief = (await call("get_task")).text
        last_commit = brief.split(LAST_RUN.split("{0}")[0])[1].split(";")[0]
        replies.append(await call("list_findings", since=last_commit))
        await call("complete_task", summary="Drafted")
        return "completed"

    return writes


def earlier_reviews(hand_fired_at: datetime) -> SessionRecord:
    before = hand_fired_at - timedelta(hours=1)
    after = hand_fired_at + timedelta(hours=1)
    reviews = tuple(
        TaskState(
            id=task_id,
            task=TaskSpec(prompt="Review it", role="tests-reviewer"),
            status="completed",
            origin=REVIEW_ORIGIN,
            started_at=started_at,
            findings=(FindingState(id="F1", title=title, lens="tests", kind="weak_test"),),
        )
        for task_id, started_at, title in (("1", before, "Before"), ("2", after, "After"))
    )
    return SessionRecord(id="earlier", name="old", created=before, last_active=after, tasks=reviews)


async def test_the_run_after_a_hand_fire_on_a_commit_made_outside_orbit_lists_findings_since() -> (
    None
):
    outside = "abcdef0123456789"
    hand_fired_at = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
    tree = FakeTree()
    tree.base = outside
    tree.commit_times[outside] = hand_fired_at
    store = stored(SuperReviewCount())
    store.saved.append(earlier_reviews(hand_fired_at))
    replies: list[Reply] = []
    host = session(
        claims_done, claims_done, reads_findings_since_last_run(replies), tree=tree, store=store
    )
    await due_on(host, 4)
    await send(host, FireTrigger(trigger=LESSONS))
    events = await asyncio.wait_for(settle(host), 10)
    await due_on(host)
    events = await land(host, events, "one")
    await host.close()
    [_, second] = lessons_runs(events)
    assert LAST_RUN.format(outside) in second.task.prompt
    [reply] = replies
    assert not reply.is_error
    assert "weak_test: 1 " in reply.text
    assert "earlier · task 2 · F1 · After" in reply.text
    assert "Before" not in reply.text


async def test_lessons_by_hand_is_skipped_when_the_base_commit_cannot_be_read() -> None:
    tree = FakeTree()
    host = session(tree=tree)
    await due_on(host, 4)
    tree.failures["base_commit"] = TreeFailed("git rev-parse failed: unknown revision")
    await send(host, FireTrigger(trigger=LESSONS))
    events = await events_until(host, of_type(ErrorOccurred))
    await host.close()
    message = "Lessons skipped: git rev-parse failed: unknown revision"
    assert events[-1] == ErrorOccurred(code=GIT_FAILED, message=message)
    assert lane_of(host).planner.counts[LESSONS] == 4


async def test_without_reviews_lessons_by_hand_are_refused() -> None:
    host, _, _ = session_for(tree=FakeTree(), triggers=ONLY_LESSONS)
    await send(host, FireTrigger(trigger=LESSONS))
    events = await events_until(host, of_type(CommandRefused))
    await host.close()
    message = "Lessons need reviews turned on, inside a git repository."
    assert events[-1] == refused(NOT_CONFIGURED, message)
