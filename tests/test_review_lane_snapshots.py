import asyncio

from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.ports import Reply, TreeFailed
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.endings import QUEUED_FOR_RETIRED_ROLE
from orbit.agent.domain.reviews import (
    DIFF_HELD,
    BatchReview,
    BatchSnapshot,
    CommitReview,
    LaneSnapshot,
    PlannerSnapshot,
    ReviewJob,
    ReviewTemplate,
    SuperReview,
    word_unshown_diff,
)
from orbit.agent.domain.sessions import SessionRecord
from orbit.protocol import (
    SUPER_LENS_REVIEWERS,
    ActivateSession,
    CommandAccepted,
    Event,
    HistoryPage,
    Notice,
    RemoveTask,
    ReviewStatus,
    RunTasks,
    Snapshot,
    TaskListChanged,
    TaskOrigin,
    TaskSpec,
    TaskState,
    TaskStatus,
    TurnEndReason,
)
from orbit.tracing import SpanName
from orbit.wording import NO_STEPS_NOTE
from tests.agent_fakes import (
    ONE_AT_A_TIME,
    ROOMY_HABITAT,
    TRIGGERS,
    Call,
    FakeStore,
    FakeTree,
    ScriptedLauncher,
    board,
    claims_done,
    close,
    events_until,
    last_of,
    of_type,
    read_reviews,
    send,
    session_for,
    settle,
    start,
    suggests,
    super_every,
)
from tests.loop_quiet import quiet_within
from tests.session_builders import messages, opened, saved, store_with, switching
from tests.telemetry_helpers import Traced, linked_to
from tests.waiting import eventually


async def suggesting() -> tuple[WorkspaceHost, FakeStore]:
    suggested = asyncio.Event()

    async def review(call: Call) -> TurnEndReason:
        await call("get_task")
        await call("suggest_task", title="Add tests", prompt="Please add tests.")
        suggested.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    store = FakeStore()
    session, _, _ = session_for(
        claims_done, reviewers=(review,), tree=FakeTree(), review=True, store=store
    )
    await start(session)
    await asyncio.wait_for(suggested.wait(), 10)
    return session, store


def from_disk(record: SessionRecord) -> SessionRecord:
    return SessionRecord.model_validate_json(record.model_dump_json())


async def test_a_saved_sessions_reviews_remember_what_they_suggested() -> None:
    crashing, kept = await suggesting()
    assert read_reviews(kept).planner.suggested == ("add tests",)
    record = from_disk(kept.last)
    assert record.reviews is not None
    assert record.reviews.planner.suggested == ("add tests",)
    await crashing.close()


async def test_a_saved_sessions_running_review_keeps_what_its_prompt_renders_from() -> None:
    crashing, kept = await suggesting()
    template = read_reviews(kept).templates["2"]
    assert (template.values["trigger"], template.values["commit"]) == ("review", "c1")
    record = from_disk(kept.last)
    assert record.reviews is not None
    assert record.reviews.templates == {"2": template}
    await crashing.close()


async def holding(call: Call) -> TurnEndReason:
    await call("get_task")
    await asyncio.Event().wait()
    raise AssertionError("unreachable")


async def test_a_saved_sessions_running_batch_review_keeps_what_its_prompt_renders_from() -> None:
    store = FakeStore()
    session, _, _ = session_for(
        claims_done,
        claims_done,
        reviewers=(suggests("Add tests"), holding),
        tree=FakeTree(),
        review=True,
        store=store,
    )
    await start(session)
    await eventually(lambda: "4" in read_reviews(store).jobs)
    job = read_reviews(store).jobs["4"]
    assert isinstance(job.kind, BatchReview)
    assert read_reviews(store).templates.keys() == {"4"}
    await session.close()


async def test_a_saved_sessions_running_super_review_keeps_no_template() -> None:
    store = FakeStore()
    unreviewed = TRIGGERS["review"].model_copy(update={"enabled": False})
    session, _, _ = session_for(
        claims_done,
        *(holding,) * len(SUPER_LENS_REVIEWERS),
        tree=FakeTree(),
        review=True,
        store=store,
        triggers={**super_every(1), "review": unreviewed},
    )
    await start(session)
    await eventually(lambda: len(read_reviews(store).jobs) == len(SUPER_LENS_REVIEWERS))
    assert {type(job.kind) for job in read_reviews(store).jobs.values()} == {SuperReview}
    assert read_reviews(store).templates == {}
    await session.close()


async def test_an_opened_session_keeps_what_its_review_reviewed_and_its_commit() -> None:
    store = FakeStore()
    landing, _, _ = session_for(
        claims_done, reviewers=(suggests(),), tree=FakeTree(), review=True, store=store
    )
    await start(landing)
    await asyncio.wait_for(settle(landing), 10)
    await landing.close()
    record = from_disk(store.last.model_copy(update={"id": "auth"}))
    session, _ = switching(store_with(record))
    events = await opened(session, ActivateSession(session="auth"))

    task, review = last_of(Snapshot, events).tasks
    assert (task.commit, task.reviewed) == ("c1", ())
    assert (review.commit, review.reviewed) == (None, ("1",))
    await session.close()


async def test_an_opened_session_refuses_what_an_earlier_review_suggested() -> None:
    remembered = PlannerSnapshot(next_batch=2, suggested=("add tests",))
    snapshot = LaneSnapshot(planner=remembered)
    store = store_with(saved("auth", task("1", "coder", "pending"), reviews=snapshot))
    session, launcher = switching(store, claims_done)
    await opened(session, ActivateSession(session="auth"))
    replies: list[Reply] = []
    launcher.reviewers.append(suggests("Add tests", replies=replies))
    await send(session, RunTasks())
    await asyncio.wait_for(settle(session), 10)
    assert [r.text for r in replies] == ["An earlier review already suggested that."]
    await session.close()


async def test_an_opened_session_has_the_reviews_it_was_saved_with() -> None:
    crashing, kept = await suggesting()
    record = from_disk(kept.last.model_copy(update={"id": "auth"}))
    snapshot = read_reviews(kept)
    assert snapshot.batches == {"2": "batch-1"}
    store = store_with(record)
    session, launcher = switching(store)
    events = await opened(session, ActivateSession(session="auth"))

    batch = snapshot.planner.batches["batch-1"].model_copy(update={"filling": False})
    planner = snapshot.planner.model_copy(update={"batches": {"batch-1": batch}})
    assert snapshot.templates.keys() == {"2"}
    assert read_reviews(store) == snapshot.model_copy(update={"planner": planner, "templates": {}})
    assert last_of(Snapshot, events).review == ReviewStatus(paused=False, open_batches=1)
    assert launcher.launches == []
    await crashing.close()
    await session.close()


def task(task_id: str, role: str, status: TaskStatus, origin: TaskOrigin = "manual") -> TaskState:
    return TaskState(
        id=task_id, task=TaskSpec(prompt=task_id, role=role), status=status, origin=origin
    )


def crashed(*suggestions: TaskStatus) -> tuple[TaskState, ...]:
    tasks = [task("1", "coder", "completed"), task("2", "reviewer", "running", "review")]
    tasks += [
        task(str(n), "coder", status, "review").model_copy(update={"batch": "batch-1", "round": 1})
        for n, status in enumerate(suggestions, start=3)
    ]
    return tuple(tasks)


def reviewing(*suggestions: str, finished: frozenset[str] = frozenset()) -> LaneSnapshot:
    batch = BatchSnapshot(
        round=1, cap=5, tasks=suggestions, finished=finished, commits=tuple(sorted(finished))
    )
    return LaneSnapshot(
        planner=PlannerSnapshot(next_batch=2, batches={"batch-1": batch}),
        jobs={"2": ReviewJob(commits=("c1",), round=0, kind=CommitReview())},
        batches={"2": "batch-1"},
    )


async def reopened(
    tasks: tuple[TaskState, ...], snapshot: LaneSnapshot
) -> tuple[WorkspaceHost, ScriptedLauncher, FakeStore, list[Event]]:
    store = store_with(saved("auth", *tasks, reviews=snapshot))
    session, launcher = switching(store)
    events = await opened(session, ActivateSession(session="auth"))
    return session, launcher, store, events


async def switched(
    tasks: tuple[TaskState, ...], snapshot: LaneSnapshot
) -> tuple[WorkspaceHost, list[Event]]:
    session, _ = switching(store_with(saved("auth", *tasks, reviews=snapshot)))
    await events_until(session, lambda event: event == Notice(message=NO_STEPS_NOTE))
    return session, await opened(session, ActivateSession(session="auth"))


def snapshot_statuses(events: list[Event]) -> list[TaskStatus]:
    return [t.status for t in last_of(Snapshot, events).tasks]


async def test_an_interrupted_review_that_suggested_nothing_closes_its_batch() -> None:
    session, _, store, events = await reopened(crashed(), reviewing())
    assert read_reviews(store).planner.batches == {}
    assert last_of(Snapshot, events).review == ReviewStatus(paused=False, open_batches=0)
    assert snapshot_statuses(events) == ["completed", "cancelled"]
    await session.close()


async def test_an_interrupted_review_whose_batch_closed_is_not_run_again() -> None:
    session, launcher, store, _ = await reopened(crashed(), reviewing())
    await send(session, RunTasks())
    await quiet_within(0.05)
    assert launcher.launches == []
    assert [t.status for t in store.last.tasks] == ["completed", "cancelled"]
    await session.close()


async def test_an_interrupted_reviews_batch_waits_for_its_work_without_running_it() -> None:
    session, launcher, store, events = await reopened(crashed("pending"), reviewing("3"))
    assert read_reviews(store).planner.batches["batch-1"].filling is False
    assert last_of(Snapshot, events).review == ReviewStatus(paused=False, open_batches=1)
    await quiet_within(0.05)
    assert launcher.launches == []
    assert snapshot_statuses(events) == ["completed", "cancelled", "pending"]
    await session.close()


async def test_an_interrupted_reviews_finished_batch_is_queued_for_review_but_not_run() -> None:
    snapshot = reviewing("3", finished=frozenset({"3"}))
    session, launcher, store, events = await reopened(crashed("completed"), snapshot)
    await quiet_within(0.05)
    assert launcher.launches == []
    added = last_of(Snapshot, events).tasks[-1]
    assert (added.id, added.task.role, added.status) == ("4", "reviewer", "pending")
    assert read_reviews(store).batches == {"2": "batch-1", "4": "batch-2"}
    await session.close()


LANDED = "Landed since (check your findings against these):"


async def test_an_interrupted_reviews_queued_review_is_told_what_landed_since_as_it_runs() -> None:
    tree = FakeTree()
    tree.since["3"] = ["Add B"]
    snapshot = reviewing("3", finished=frozenset({"3"}))
    session, launcher = switching(
        store_with(saved("auth", *crashed("completed"), reviews=snapshot)), tree=tree
    )
    briefs: list[str] = []
    launcher.reviewers.append(suggests(briefs=briefs))
    events = await opened(session, ActivateSession(session="auth"))
    assert LANDED not in last_of(Snapshot, events).tasks[-1].task.prompt
    assert tree.asked_since == []

    await send(session, RunTasks())
    events = await asyncio.wait_for(settle(session, until=last_review_completed), 10)
    await session.close()

    [brief] = briefs
    assert f"{LANDED}\n- Add B\n\n" in brief
    assert f"{LANDED}\n- Add B\n\n" in board(events)[-1].task.prompt
    assert tree.asked_since == [("3", None)]


def finished_review(
    status: TaskStatus, reason: str | None, *suggestions: TaskStatus
) -> tuple[TaskState, ...]:
    review = task("2", "reviewer", status, "review").model_copy(update={"reason": reason})
    return (task("1", "coder", "completed"), review, *crashed(*suggestions)[2:])


async def test_a_restored_batch_whose_review_an_upgrade_cancelled_is_closed() -> None:
    tasks = finished_review("cancelled", QUEUED_FOR_RETIRED_ROLE)
    session, _, store, events = await reopened(tasks, reviewing())
    assert read_reviews(store).planner.batches == {}
    assert last_of(Snapshot, events).review == ReviewStatus(paused=False, open_batches=0)
    assert snapshot_statuses(events) == ["completed", "cancelled"]
    await session.close()


async def test_a_restored_batch_whose_review_is_gone_from_the_board_is_closed() -> None:
    tasks = (task("1", "coder", "completed"),)
    session, _, store, events = await reopened(tasks, reviewing())
    assert read_reviews(store).planner.batches == {}
    assert last_of(Snapshot, events).review == ReviewStatus(paused=False, open_batches=0)
    await session.close()


async def test_a_restored_batch_whose_review_is_done_queues_its_follow_up_review() -> None:
    snapshot = reviewing("3", finished=frozenset({"3"}))
    tasks = finished_review("completed", "Done", "completed")
    session, launcher, store, events = await reopened(tasks, snapshot)
    await quiet_within(0.05)
    assert launcher.launches == []
    added = last_of(Snapshot, events).tasks[-1]
    assert (added.id, added.task.role, added.status) == ("4", "reviewer", "pending")
    assert read_reviews(store).batches == {"4": "batch-2"}
    assert last_of(Snapshot, events).review == ReviewStatus(paused=False, open_batches=1)
    await session.close()


async def test_a_restored_batch_whose_review_is_pending_stays_open_and_queued() -> None:
    session, launcher, store, events = await reopened(finished_review("pending", None), reviewing())
    assert read_reviews(store).planner.batches["batch-1"].filling is True
    assert last_of(Snapshot, events).review == ReviewStatus(paused=False, open_batches=1)
    assert snapshot_statuses(events) == ["completed", "pending"]
    assert launcher.launches == []
    await session.close()


QUEUED = (task("1", "coder", "completed"), task("2", "reviewer", "pending", "review"))


def queued_review(templates: dict[str, ReviewTemplate]) -> LaneSnapshot:
    batch = BatchSnapshot(round=1, cap=5)
    return LaneSnapshot(
        planner=PlannerSnapshot(next_batch=2, batches={"batch-1": batch}),
        jobs={"2": ReviewJob(commits=("c1",), round=0, kind=CommitReview())},
        batches={"2": "batch-1"},
        templates=templates,
    )


async def run_queued_review(snapshot: LaneSnapshot, tree: FakeTree) -> tuple[str, str]:
    session, launcher = switching(store_with(saved("auth", *QUEUED, reviews=snapshot)), tree=tree)
    briefs: list[str] = []
    launcher.reviewers.append(suggests(briefs=briefs))
    await opened(session, ActivateSession(session="auth"))
    await send(session, RunTasks())
    events = await asyncio.wait_for(settle(session, until=last_review_completed), 10)
    await session.close()
    [brief] = briefs
    prompt = board(events)[-1].task.prompt
    return prompt, brief.split("\n\nWhen you have finished", 1)[0]


async def test_an_opened_sessions_queued_review_is_rendered_from_its_template_as_it_runs() -> None:
    tree = FakeTree()
    tree.since["c1"] = ["Add B"]
    values = {"trigger": "review", "commit": "c1", "landed_since": ""}
    snapshot = queued_review({"2": ReviewTemplate("Review {commit}.\n\n{landed_since}", values)})
    expected = f"Review c1.\n\n{LANDED}\n- Add B"
    assert await run_queued_review(snapshot, tree) == (expected, expected)


DIFF_TEMPLATE = "Review {commit}.\n\n{diff}"

KEPT = {"trigger": "review", "commit": "c1"}


async def test_an_opened_sessions_queued_review_is_given_its_commits_diff_as_it_runs() -> None:
    snapshot = queued_review({"2": ReviewTemplate(DIFF_TEMPLATE, KEPT)})
    prompt, brief = await run_queued_review(snapshot, FakeTree())
    assert (prompt, brief) == (f"Review c1.\n\n{DIFF_HELD}", "Review c1.\n\ndiff of c1")


async def test_an_opened_sessions_queued_review_whose_diff_git_cant_show_runs_told_so() -> None:
    tree = FakeTree()
    tree.failures["show"] = TreeFailed("git show failed: bad object c1")
    snapshot = queued_review({"2": ReviewTemplate(DIFF_TEMPLATE, KEPT)})
    _, brief = await run_queued_review(snapshot, tree)
    assert brief == f"Review c1.\n\n{word_unshown_diff('git show failed: bad object c1')}"


async def test_an_older_orbits_review_kept_with_its_diff_drops_it_and_gets_it_afresh() -> None:
    old = ReviewTemplate(DIFF_TEMPLATE, {**KEPT, "diff": "diff of c1 as it was queued"})
    store = store_with(saved("auth", *QUEUED, reviews=queued_review({"2": old})))
    session, launcher = switching(store)
    briefs: list[str] = []
    launcher.reviewers.append(suggests(briefs=briefs))
    await opened(session, ActivateSession(session="auth"))
    assert read_reviews(store).templates == {"2": ReviewTemplate(DIFF_TEMPLATE, KEPT)}

    await send(session, RunTasks())
    await asyncio.wait_for(settle(session, until=last_review_completed), 10)
    await session.close()
    [brief] = briefs
    assert brief.startswith("Review c1.\n\ndiff of c1\n\nWhen you have finished")


async def test_an_opened_sessions_queued_review_kept_without_a_template_keeps_its_prompt() -> None:
    tree = FakeTree()
    tree.since["c1"] = ["Add B"]
    assert await run_queued_review(queued_review({}), tree) == ("2", "2")
    assert tree.asked_since == []


async def test_an_interrupted_reviews_queued_review_is_published_only_in_the_snapshot() -> None:
    snapshot = reviewing("3", finished=frozenset({"3"}))
    session, events = await switched(crashed("completed"), snapshot)
    before = events[: events.index(last_of(Snapshot, events))]
    assert not [e for e in before if isinstance(e, TaskListChanged | ReviewStatus)]
    assert last_of(Snapshot, events).review == ReviewStatus(paused=False, open_batches=1)
    await session.close()


def last_review_completed(events: list[Event]) -> bool:
    listed = any(isinstance(e, TaskListChanged) for e in events)
    return listed and board(events)[-1].status == "completed"


async def test_an_interrupted_reviews_queued_review_links_to_the_command_opening_it() -> None:
    traced = Traced()
    snapshot = reviewing("3", finished=frozenset({"3"}))
    store = store_with(saved("auth", *crashed("completed"), reviews=snapshot))
    session, launcher = switching(store, telemetry=traced.telemetry)
    launcher.reviewers.append(suggests())
    plane = ControlPlane(
        [session], parts=PlaneParts(telemetry=traced.telemetry, habitat=ROOMY_HABITAT)
    )
    await send(plane, ActivateSession(session="auth"))
    await events_until(plane, of_type(CommandAccepted))
    await send(plane, RunTasks())
    await asyncio.wait_for(settle(plane, until=last_review_completed), 10)
    await close(plane)

    [review] = traced.spans(SpanName.REVIEW)
    assert linked_to(review, traced.command("activate_session"))


async def test_a_reviews_template_is_saved_only_while_it_may_still_run() -> None:
    gate = asyncio.Event()

    async def slow(call: Call) -> TurnEndReason:
        await gate.wait()
        return await suggests()(call)

    store = FakeStore()
    session, _, _ = session_for(
        claims_done,
        claims_done,
        reviewers=(slow,),
        tree=FakeTree(),
        review=True,
        store=store,
        review_limits=ONE_AT_A_TIME,
    )
    await start(session, "one", "two")
    events: list[Event] = []
    collecting = asyncio.ensure_future(settle(session, events))
    await eventually(lambda: read_reviews(store).templates.keys() == {"3", "4"})
    await send(session, RemoveTask(task_id="4"))
    await eventually(lambda: read_reviews(store).templates.keys() == {"3"})
    gate.set()
    await asyncio.wait_for(collecting, 10)
    assert read_reviews(store).templates == {}
    await session.close()


async def test_interrupted_tasks_that_are_not_open_reviews_change_nothing() -> None:
    snapshot = reviewing().model_copy(update={"planner": PlannerSnapshot(next_batch=2)})
    tasks = (task("1", "coder", "running"), *crashed()[1:])
    session, _, store, events = await reopened(tasks, snapshot)
    assert snapshot_statuses(events) == ["cancelled", "cancelled"]
    assert read_reviews(store) == snapshot
    await session.close()


async def test_opening_snapshots_the_saved_review_status_without_announcing_it() -> None:
    paused = reviewing().model_copy(update={"planner": PlannerSnapshot(paused=True)})
    session, _, store, events = await reopened(crashed()[:1], paused)
    assert last_of(Snapshot, events).review == ReviewStatus(paused=True, open_batches=0)
    assert not [e for e in events if isinstance(e, ReviewStatus)]
    assert read_reviews(store) == paused
    await session.close()


def pause_notes(events: list[Event]) -> list[str]:
    return [m for m in messages(Notice, events) if m.startswith("Review paused")]


async def test_each_paused_session_opened_notes_its_pause_once() -> None:
    paused = reviewing().model_copy(update={"planner": PlannerSnapshot(paused=True)})
    first = saved("auth", *crashed()[:1], reviews=paused)
    store = store_with(first, first.model_copy(update={"id": "docs", "name": "docs"}))
    session, _ = switching(store)
    assert len(pause_notes(await opened(session, ActivateSession(session="auth")))) == 1
    assert len(pause_notes(await opened(session, ActivateSession(session="docs")))) == 1
    await session.close()


async def test_opening_a_paused_session_notes_its_pause_after_the_snapshot() -> None:
    paused = reviewing().model_copy(update={"planner": PlannerSnapshot(paused=True)})
    session, events = await switched(crashed(), paused)
    assert [type(e) for e in events] == [
        Snapshot,
        Notice,
        Notice,
        Notice,
        CommandAccepted,
        HistoryPage,
    ]
    assert pause_notes(events) == [messages(Notice, events)[0]]
    await session.close()


async def test_opening_a_session_whose_review_is_not_paused_notes_no_pause() -> None:
    session, _, _, events = await reopened(crashed(), reviewing())
    assert pause_notes(events) == []
    await session.close()
