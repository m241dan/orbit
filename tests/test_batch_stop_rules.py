import pytest

from orbit.agent.domain.batches import (
    DEPTH_CHANGED,
    RESUMED,
    STOP_FIRST,
    SWITCHED,
    WORKSPACE_REMOVED,
    Carry,
    RepoKey,
    SessionPlace,
    check_deletable,
    choose_carry,
    end_repo,
    find_batch_named,
    find_batch_places,
    is_depth_lost,
    list_added,
    mark_depth_changed,
    mark_work_changed,
    pick_carried,
    pick_lost,
    pick_noted,
    restart_batch,
    resume_batch,
    resume_repo,
    stop_batch,
)
from orbit.agent.domain.refusals import Refused
from orbit.protocol import (
    AUTO_DONE,
    AUTO_NOTHING_LANDED,
    BUSY,
    PLANNER,
    UNKNOWN,
    AutoEnded,
    Event,
    PlannerDepthChanged,
    RunTasks,
    SendMessage,
    SessionSummary,
    TaskSpec,
    TaskState,
    TaskStatus,
    WorkspaceEntry,
)
from orbit.protocol.batches import BatchState, BatchSummary, RepoProgress, RepoState
from tests.batch_fakes import progress, summary


def batch(*repos: RepoProgress, state: BatchState = "running") -> BatchSummary:
    return summary("bug-sweep", *repos).model_copy(update={"state": state})


def served(
    repo: str, state: RepoState = "running", workspace_id: str = "w1", added: bool = False
) -> RepoProgress:
    return progress(repo, state).model_copy(update={"workspace_id": workspace_id, "added": added})


def test_a_batch_is_found_by_its_name() -> None:
    kept = (batch(progress("/code/one")), summary("nightly", progress("/code/two")))
    assert find_batch_named(kept, "nightly") == kept[1]


def test_a_name_no_batch_has_is_refused_as_unknown() -> None:
    with pytest.raises(Refused) as refused:
        find_batch_named((batch(progress("/code/one")),), "nope")
    assert (refused.value.code, refused.value.message) == (UNKNOWN, "No batch named nope.")


@pytest.mark.parametrize(
    ("state", "stopped"),
    [("running", "stopped"), ("stopped", "stopped"), ("finished", "finished")],
)
def test_stopping_stops_a_running_batch_and_leaves_any_other(
    state: BatchState, stopped: BatchState
) -> None:
    assert stop_batch(batch(progress("/code/one"), state=state)).state == stopped


def test_resuming_a_running_batch_changes_nothing() -> None:
    running = batch(progress("/code/one", "failed", "gone"))
    assert resume_batch(running, starting=()) == running


def test_resuming_a_stopped_batch_runs_it_with_each_repository_resumed() -> None:
    stopped = batch(progress("/code/one", "failed", "gone"), served("/code/two"), state="stopped")
    resumed = resume_batch(stopped, starting=())
    assert resumed.state == "running"
    assert [repo.state for repo in resumed.repos] == ["queued", "running"]


def test_resuming_leaves_a_repository_being_started_as_it_is() -> None:
    stopped = batch(
        progress("/code/one", "cloning"), progress("/code/two", "waiting"), state="stopped"
    )
    resumed = resume_batch(stopped, starting={"/code/one"})
    assert [repo.state for repo in resumed.repos] == ["cloning", "queued"]


def test_resuming_a_batch_whose_repositories_are_all_settled_finishes_it() -> None:
    stopped = batch(progress("/code/one", "done"), progress("/code/two", "stuck"), state="stopped")
    assert resume_batch(stopped, starting=()).state == "finished"


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (progress("/code/one", "failed", "gone", stage=1), progress("/code/one", stage=1)),
        (
            served("/code/one", "stuck").model_copy(update={"reason": WORKSPACE_REMOVED}),
            progress("/code/one", "running"),
        ),
        (
            served("/code/one", "stuck").model_copy(update={"reason": SWITCHED}),
            served("/code/one", "running"),
        ),
        (
            served("/code/one", "stuck").model_copy(update={"reason": DEPTH_CHANGED}),
            served("/code/one", "stuck").model_copy(update={"reason": DEPTH_CHANGED}),
        ),
        (served("/code/one", "running"), served("/code/one", "running")),
        (progress("/code/one", "done"), progress("/code/one", "done")),
        (
            served("/code/one", "waiting").model_copy(update={"reason": "busy"}),
            progress("/code/one"),
        ),
        (progress("/code/one", "cloning"), progress("/code/one")),
        (
            served("https://example.com/one.git", "waiting", workspace_id="w5"),
            served("https://example.com/one.git", "queued", workspace_id="w5"),
        ),
        (
            served("https://example.com/one.git", "cloning", workspace_id="w5"),
            served("https://example.com/one.git", "queued", workspace_id="w5"),
        ),
    ],
)
def test_a_repository_resumed_is_queued_or_run_again_as_its_state_and_reason_say(
    before: RepoProgress, after: RepoProgress
) -> None:
    assert resume_repo(before) == after


def test_a_restart_queues_a_running_batchs_cloning_and_waiting_repositories() -> None:
    running = batch(
        progress("/code/one", "cloning"),
        served("/code/two", "waiting").model_copy(update={"reason": "the open session is busy"}),
        served("/code/three"),
        progress("/code/four"),
        served("https://example.com/five.git", "waiting", workspace_id="w5"),
    )
    restarted = restart_batch(running)
    assert [(repo.state, repo.reason, repo.workspace_id) for repo in restarted.repos] == [
        ("queued", "", None),
        ("queued", "", None),
        ("running", "", "w1"),
        ("queued", "", None),
        ("queued", "", "w5"),
    ]


@pytest.mark.parametrize("state", ["stopped", "finished"])
def test_a_restart_leaves_a_batch_not_running_as_it_is(state: BatchState) -> None:
    kept = batch(progress("/code/one", "cloning"), state=state)
    assert restart_batch(kept) == kept


def test_the_running_repositories_of_a_running_batch_carry_on() -> None:
    running = batch(served("/code/one"), progress("/code/two"), served("/code/three", "stuck"))
    assert pick_carried(running) == (running.repos[0],)
    assert pick_carried(running.model_copy(update={"state": "stopped"})) == ()


def test_the_served_stuck_repositories_of_a_running_batch_are_noted() -> None:
    running = batch(
        served("/code/one"),
        served("/code/two", "stuck"),
        progress("/code/three", "stuck"),
        served("/code/four", "queued"),
    )
    assert pick_noted(running) == (running.repos[1],)


def test_the_served_running_and_stuck_repositories_of_a_stopped_batch_are_noted() -> None:
    stopped = batch(served("/code/one"), served("/code/two", "stuck"), state="stopped")
    assert pick_noted(stopped) == stopped.repos


def entry(workspace_id: str, *names: str) -> WorkspaceEntry:
    sessions = tuple(SessionSummary(id=f"{workspace_id}/{name}", name=name) for name in names)
    return WorkspaceEntry(id=workspace_id, label=workspace_id, read_only=False, sessions=sessions)


def test_a_noted_repositorys_batch_session_is_found_by_its_name_in_its_workspace() -> None:
    kept = (
        batch(
            served("/code/one", "stuck", "w1"),
            served("/code/two", "stuck", "w2"),
            served("/code/three", "stuck", "w3"),
            served("/code/four", "running", "w1"),
        ),
    )
    workspaces = (entry("w1", "today", "batch: nightly", "batch: bug-sweep"), entry("w2", "today"))
    assert find_batch_places(kept, workspaces) == {
        RepoKey(batch="bug-sweep", entry="/code/one"): SessionPlace(
            workspace_id="w1", session="w1/batch: bug-sweep"
        )
    }


def task(status: TaskStatus) -> TaskState:
    return TaskState(id="t1", task=TaskSpec(prompt="Fix it."), status=status)


@pytest.mark.parametrize(
    ("carry", "statuses", "sent"),
    [
        ("run", ["completed", "pending"], RunTasks()),
        ("run", ["cancelled"], RunTasks()),
        ("run", ["running"], RunTasks()),
        ("run", ["completed", "draft", "gave_up"], SendMessage(agent=PLANNER, text=RESUMED)),
        ("run", [], SendMessage(agent=PLANNER, text=RESUMED)),
        ("resume", ["pending"], SendMessage(agent=PLANNER, text=RESUMED)),
    ],
)
def test_a_batch_session_carries_on_by_running_its_tasks_or_telling_its_planner(
    carry: Carry, statuses: list[TaskStatus], sent: RunTasks | SendMessage
) -> None:
    assert choose_carry(carry, [task(status) for status in statuses]) == sent


def test_the_resume_message_tells_the_planner_to_carry_on() -> None:
    assert RESUMED == (
        "The batch was resumed; carry on: plan the next phase, or call finish_goal if the goal "
        "is done."
    )


def test_a_running_batch_is_refused_deletion_as_busy() -> None:
    with pytest.raises(Refused) as refused:
        check_deletable(batch(progress("/code/one")))
    assert (refused.value.code, refused.value.message) == (BUSY, STOP_FIRST)


@pytest.mark.parametrize("state", ["stopped", "finished"])
def test_a_batch_not_running_may_be_deleted(state: BatchState) -> None:
    check_deletable(batch(progress("/code/one"), state=state))


def test_the_workspaces_a_batch_added_are_listed_once_each() -> None:
    kept = batch(
        served("/code/one", added=True),
        served("/code/two", workspace_id="w2"),
        served("/code/three", workspace_id="w1", added=True),
        progress("/code/four").model_copy(update={"added": True}),
    )
    assert list_added(kept) == ("w1",)


@pytest.mark.parametrize(
    ("event", "lost"),
    [
        (PlannerDepthChanged(depth="behaviour", in_effect="behaviour"), True),
        (PlannerDepthChanged(in_effect="technical"), True),
        (PlannerDepthChanged(depth="auto", in_effect="auto"), False),
        (AutoEnded(outcome=AUTO_DONE, phases=1, summary=""), False),
    ],
)
def test_a_depth_other_than_auto_loses_the_batch_session(event: Event, lost: bool) -> None:
    assert is_depth_lost(event) is lost


@pytest.mark.parametrize(
    ("state", "after"), [("running", "stuck"), ("stuck", "stuck"), ("done", "done")]
)
def test_leaving_auto_makes_a_running_repository_stuck(state: RepoState, after: RepoState) -> None:
    lost = mark_depth_changed(served("/code/one", state))
    assert lost.state == after
    assert lost.reason == (DEPTH_CHANGED if state == "running" else "")


def test_a_running_repository_whose_workspace_is_gone_or_switched_is_lost() -> None:
    kept = batch(
        served("/code/one", workspace_id="w1"),
        served("/code/two", workspace_id="w2"),
        served("/code/three", workspace_id="w3"),
        served("/code/four", "stuck", workspace_id="w2"),
        progress("/code/five", "running"),
        served("/code/six", workspace_id="w2"),
        served("/code/seven", workspace_id="w3"),
    )
    sessions = {
        RepoKey(batch="bug-sweep", entry="/code/one"): "s1",
        RepoKey(batch="bug-sweep", entry="/code/two"): "s2",
        RepoKey(batch="bug-sweep", entry="/code/three"): "s3",
        RepoKey(batch="bug-sweep", entry="/code/four"): "s4",
        RepoKey(batch="bug-sweep", entry="/code/six"): "s6",
    }
    open_sessions = {"w1": "s1", "w3": "other"}
    starting = {
        RepoKey(batch="bug-sweep", entry="/code/six"),
        RepoKey(batch="bug-sweep", entry="/code/one"),
    }
    assert pick_lost((kept,), sessions, open_sessions, starting) == (
        (RepoKey(batch="bug-sweep", entry="/code/two"), WORKSPACE_REMOVED),
        (RepoKey(batch="bug-sweep", entry="/code/three"), SWITCHED),
    )


def test_a_running_repository_whose_batch_session_is_open_is_not_lost() -> None:
    kept = batch(served("/code/one"))
    assert (
        pick_lost((kept,), {RepoKey(batch="bug-sweep", entry="/code/one"): "s1"}, {"w1": "s1"}, ())
        == ()
    )


def test_a_stage_ended_done_while_running_moves_on_to_the_next() -> None:
    moved = end_repo(batch(served("/code/one")), "/code/one", AUTO_DONE, 2)
    assert (moved.repos[0].state, moved.repos[0].stage) == ("running", 1)


def test_a_stage_ended_done_while_stopped_queues_the_next_instead() -> None:
    moved = end_repo(batch(served("/code/one"), state="stopped"), "/code/one", AUTO_DONE, 2)
    assert (moved.repos[0].state, moved.repos[0].stage) == ("queued", 1)
    assert moved.repos[0].workspace_id == "w1"


def test_a_stage_ended_short_while_stopped_is_stuck() -> None:
    stopped = batch(served("/code/one"), state="stopped")
    moved = end_repo(stopped, "/code/one", AUTO_NOTHING_LANDED, 2)
    assert (moved.repos[0].state, moved.state) == ("stuck", "stopped")


def test_the_last_stage_ended_done_while_stopped_makes_the_repository_done() -> None:
    last = served("/code/one").model_copy(update={"stage": 1})
    moved = end_repo(batch(last, state="stopped"), "/code/one", AUTO_DONE, 2)
    assert moved.repos[0].state == "done"


def stuck_for(reason: str) -> RepoProgress:
    return served("/code/one", "stuck").model_copy(update={"reason": reason})


def test_a_stopped_goals_repository_runs_while_work_does_and_is_stuck_again_after() -> None:
    stuck = stuck_for("a phase landed nothing")
    running = mark_work_changed(stuck, busy=True)
    assert running.state == "running"
    assert mark_work_changed(running, busy=False) == stuck


@pytest.mark.parametrize("reason", [DEPTH_CHANGED, WORKSPACE_REMOVED, SWITCHED])
def test_a_repository_that_lost_its_batch_session_stays_stuck_as_work_runs(reason: str) -> None:
    assert mark_work_changed(stuck_for(reason), busy=True) == stuck_for(reason)


@pytest.mark.parametrize("busy", [True, False])
def test_a_running_repository_stays_as_it_is_as_work_starts_and_ends(busy: bool) -> None:
    running = served("/code/one", "running")
    assert mark_work_changed(running, busy=busy) == running


def test_a_waiting_repository_keeps_waiting_as_work_starts() -> None:
    waiting = served("/code/one", "waiting").model_copy(update={"reason": "the session is busy"})
    assert mark_work_changed(waiting, busy=True) == waiting
