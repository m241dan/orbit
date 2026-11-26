"""What ``orbit overview`` makes of bootstrapping the docs bundle: which drafts it accepts, when
the planner's turn counts as ended, how each bundle task settles as its work lands, waits for a
merge hold or leaves the list, as it is and through ``orbit overview``'s own events, and which
agent Ctrl+C stops."""

import pytest

from orbit.headless.bundle_progress import (
    BESIDE,
    NO_DRAFTS,
    PLANNING,
    TASK_REMOVED,
    Board,
    Bootstrapped,
    BundleFailed,
    BundleNext,
    Planning,
    Running,
    find_bundle_agent,
    follow_bundle,
    start_bootstrap,
    take_bundle_event,
)
from orbit.headless.overview_progress import (
    ExitCode,
    Failed,
    Interrupt,
    Interrupted,
    Overview,
    exit_code,
    take,
    word_outcome,
)
from orbit.protocol import (
    OVERVIEW,
    PLANNER,
    AcceptTask,
    AgentStarted,
    AssistantMessage,
    CancelAgent,
    FireTrigger,
    RunTasks,
    SendMessage,
    SetPlannerDepth,
    TaskSpec,
    TaskState,
    TurnEndReason,
    TurnFinished,
)
from tests.overview_fakes import (
    PLANNED,
    PLANNER_AGENT,
    REPOSITORY,
    SESSION,
    bundle_changed,
    bundle_merged,
    bundle_task,
    holding,
    merged,
    snapshot,
    take_all,
)

PLANNING_STATE = Planning(frozenset(), PLANNER_AGENT)
"""The planner's bootstrap turn under way, its agent known."""


def board(*tasks: TaskState, waiting: frozenset[str] = frozenset()) -> Board:
    """The task list holding ``tasks``, the work of those ``waiting`` waiting for a merge hold."""
    return Board({task.id: task for task in tasks}, waiting)


def finish_turn(
    planning: Planning, listed: Board, reason: TurnEndReason = "completed"
) -> BundleNext:
    """What the planner's turn at ``planning`` ending for ``reason`` does, ``listed`` the task
    list."""
    ended = TurnFinished(turn_id="turn-1", agent_id=PLANNER_AGENT, reason=reason)
    return take_bundle_event(planning, ended, listed)


def test_starting_sets_the_autonomous_depth_and_asks_the_planner_for_the_bundle() -> None:
    started = start_bootstrap("beside", board(), None)
    assert started.commands == (
        SetPlannerDepth(depth="autonomous"),
        SendMessage(agent=PLANNER, text=BESIDE),
    )
    assert started.lines == (PLANNING,)


def test_a_draft_on_the_list_before_the_turn_isnt_accepted() -> None:
    old = bundle_task("old")
    planning = start_bootstrap("beside", board(old), PLANNER_AGENT).bootstrap
    assert isinstance(planning, Planning)
    taken = finish_turn(planning, board(old, bundle_task("new")))
    assert taken.commands == (AcceptTask(task_id="new"), RunTasks())
    assert taken.lines == ("Running 1 bundle task…",)


@pytest.mark.parametrize("reason", ["error", "max_steps", "cancelled"])
def test_a_planner_turn_ending_uncompleted_fails_without_running_its_drafts(
    reason: TurnEndReason,
) -> None:
    taken = finish_turn(PLANNING_STATE, board(bundle_task("new")), reason)
    assert taken.commands == ()
    assert taken.end == BundleFailed(
        f"The planner's turn ended ({reason}) before it finished planning the bundle."
    )


def test_a_completed_planner_turn_with_no_drafts_fails_with_its_last_message() -> None:
    planning = Planning(frozenset(), PLANNER_AGENT, last=PLANNED)
    assert finish_turn(planning, board()).end == BundleFailed(NO_DRAFTS.format(message=PLANNED))


def test_a_draft_another_role_proposed_isnt_accepted() -> None:
    other = bundle_task("other").model_copy(update={"proposed_by": "experimenter"})
    taken = finish_turn(PLANNING_STATE, board(other, bundle_task("mine")))
    assert taken.commands == (AcceptTask(task_id="mine"), RunTasks())


def test_another_agents_message_and_turn_end_are_not_the_planners() -> None:
    said = AssistantMessage(turn_id="turn-2", agent_id="agent-other", text="Elsewhere.")
    ended = TurnFinished(turn_id="turn-2", agent_id="agent-other", reason="completed")
    planning = take_bundle_event(PLANNING_STATE, said, board()).bootstrap
    assert planning == PLANNING_STATE
    assert take_bundle_event(planning, ended, board()) == BundleNext(PLANNING_STATE)


def test_another_roles_agent_starting_isnt_taken_for_the_planner() -> None:
    started = AgentStarted(agent_id="agent-other", role="experimenter", task_id="plan")
    unknown = Planning(frozenset())
    assert take_bundle_event(unknown, started, board()).bootstrap == unknown


def test_a_turn_ending_before_the_planners_agent_is_known_isnt_its() -> None:
    unknown = Planning(frozenset(), last=PLANNED)
    ended = TurnFinished(turn_id="turn-1", agent_id=None, reason="error")
    assert take_bundle_event(unknown, ended, board(bundle_task("b"))).end is None


def test_a_merge_of_a_task_outside_the_bundle_changes_nothing() -> None:
    running = Running(("bundle-1",))
    listed = board(bundle_task("bundle-1", "running"))
    assert take_bundle_event(running, merged(), listed) == BundleNext(running)


def test_a_bundle_task_taken_off_the_list_fails_the_bootstrap() -> None:
    assert follow_bundle(Running(("bundle-1",)), board()).end == BundleFailed(TASK_REMOVED)


def test_a_bundle_task_ending_without_a_reason_says_how_it_ended() -> None:
    listed = board(bundle_task("bundle-1", "error"))
    assert follow_bundle(Running(("bundle-1",)), listed).end == BundleFailed(
        'The bundle task "Write the bundle-1 concept" failed.'
    )


def test_completed_work_with_no_merge_or_hold_is_done_as_written_in_place() -> None:
    completed = bundle_task("bundle-1", "completed")
    written = follow_bundle(Running(("bundle-1",)), board(completed))
    assert written.end == Bootstrapped()


def test_completed_work_waiting_for_a_merge_hold_finishes_once_it_merges() -> None:
    completed = bundle_task("bundle-1", "completed")
    held = follow_bundle(Running(("bundle-1",)), board(completed, waiting=frozenset({"bundle-1"})))
    assert held.end is None and held.lines == ()
    landed = take_bundle_event(held.bootstrap, bundle_merged("bundle-1"), board(completed))
    assert landed.end == Bootstrapped()
    assert landed.lines == ("Done: Write the bundle-1 concept",)


def test_completed_work_that_stops_waiting_without_merging_fails() -> None:
    completed = bundle_task("bundle-1", "completed")
    held = follow_bundle(Running(("bundle-1",)), board(completed, waiting=frozenset({"bundle-1"})))
    lifted = follow_bundle(held.bootstrap, board(completed))
    assert lifted.end == BundleFailed(
        'The bundle task "Write the bundle-1 concept" stopped waiting on the merge hold without'
        " landing."
    )


def test_a_task_said_done_is_said_once() -> None:
    listed = board(bundle_task("bundle-1", "completed"), bundle_task("bundle-2", "pending"))
    first = follow_bundle(Running(("bundle-1", "bundle-2")), listed)
    second = follow_bundle(first.bootstrap, listed)
    assert first.lines == ("Done: Write the bundle-1 concept",)
    assert second.lines == () and second.end is None


def test_a_task_with_a_blank_prompt_is_named_by_its_id() -> None:
    blank = TaskState(id="bundle-1", task=TaskSpec(prompt=" "), status="gave_up")
    assert follow_bundle(Running(("bundle-1",)), board(blank)).end == BundleFailed(
        'The bundle task "bundle-1" gave up.'
    )


def test_the_agent_working_on_the_bundle_is_the_running_tasks_or_none() -> None:
    running = Running(("bundle-1", "bundle-2"))
    tasks = (bundle_task("bundle-1", "completed"), bundle_task("bundle-2", "verifying"))
    agents = {"bundle-1": "agent-1", "bundle-2": "agent-2"}
    assert find_bundle_agent(running, tasks, agents) == "agent-2"
    assert find_bundle_agent(running, tasks, {}) is None
    assert find_bundle_agent(PLANNING_STATE, tasks, agents) == PLANNER_AGENT


def test_ctrl_c_while_a_bundle_task_runs_stops_its_agent() -> None:
    task = bundle_task("bundle-1", "running")
    state = Overview(
        REPOSITORY,
        "start",
        phase="bootstrapping",
        tasks={task.id: task},
        agents={task.id: "agent-1"},
        bundling="beside",
        bootstrap=Running((task.id,)),
    )
    stopped = take(state, Interrupt())
    assert stopped.commands == (CancelAgent(agent_id="agent-1"),)
    assert stopped.outcome == Interrupted("agent-1", "bundle")


def test_ctrl_c_before_the_planners_agent_is_known_sends_nothing() -> None:
    state = Overview(REPOSITORY, "start", phase="bootstrapping", bootstrap=Planning(frozenset()))
    stopped = take(state, Interrupt())
    assert stopped.commands == ()
    assert stopped.outcome == Interrupted(None, "bundle")


FIRE = FireTrigger(trigger=OVERVIEW)
"""The overview trigger fired once the bundle is done."""

UNLANDED_BUNDLE = (
    'The bundle task "Write the bundle-1 concept" stopped waiting on the merge hold without'
    " landing."
)
"""Why bootstrapping failed when bundle-1's work stopped waiting with no merge told."""


def running_bundle() -> Overview:
    """Where ``orbit overview`` stands while bundle-1, the one bundle task, runs."""
    task = bundle_task("bundle-1", "running")
    return Overview(
        REPOSITORY,
        "start",
        phase="bootstrapping",
        session=SESSION,
        tasks={task.id: task},
        bundling="beside",
        bootstrap=Running((task.id,)),
    )


HELD = (holding("bundle-1"), bundle_changed("bundle-1", "completed"))
"""Bundle-1's work said to wait on a merge hold, then its task completing."""


def test_a_bundle_task_completed_while_held_says_nothing_and_fires_nothing() -> None:
    taken = take_all(running_bundle(), *HELD)
    assert (taken.commands, taken.lines, taken.outcome) == ([], [], None)


def test_a_held_bundle_task_merging_says_done_and_fires_the_overview() -> None:
    taken = take_all(running_bundle(), *HELD, bundle_merged("bundle-1"))
    assert taken.lines == ["Done: Write the bundle-1 concept"]
    assert taken.commands == [FIRE]
    assert taken.outcome is None


def test_a_held_bundle_task_whose_hold_lifts_unmerged_fails_with_exit_1() -> None:
    taken = take_all(running_bundle(), *HELD, holding())
    assert taken.outcome == Failed(UNLANDED_BUNDLE)
    assert exit_code(taken.outcome) == ExitCode.FAILED
    assert word_outcome(taken.outcome) == UNLANDED_BUNDLE
    assert taken.commands == [] and taken.lines == []


def test_a_snapshot_with_a_completed_bundle_task_waiting_holds_it_until_it_merges() -> None:
    viewed = snapshot(bundle_task("bundle-1", "completed"), waiting=("bundle-1",))
    held = take_all(running_bundle(), viewed)
    assert (held.commands, held.lines, held.outcome) == ([], [], None)
    landed = take_all(running_bundle(), viewed, bundle_merged("bundle-1"))
    assert landed.lines == ["Done: Write the bundle-1 concept"]
    assert landed.commands == [FIRE]


def test_a_snapshot_held_bundle_task_whose_hold_lifts_unmerged_fails() -> None:
    completed = bundle_task("bundle-1", "completed")
    viewed = snapshot(completed, waiting=("bundle-1",))
    taken = take_all(running_bundle(), viewed, snapshot(completed))
    assert taken.outcome == Failed(UNLANDED_BUNDLE)
    assert taken.commands == []
