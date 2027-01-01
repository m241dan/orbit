import re
from datetime import timedelta

import pytest

from orbit.agent.domain.board import (
    LEFT_BY_RUN_STATUSES,
    TaskBoard,
    draft_line,
    draft_text,
    interrupted,
)
from orbit.agent.domain.endings import INTERRUPTED, gave_up
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.scenario_judging import word_retired_work
from orbit.agent.domain.suggestions import SuggestionPlacement
from orbit.agent.domain.unchecked_work import word_unchecked_again
from orbit.protocol import (
    ACTIVE_STATUSES,
    BUSY,
    FINAL_STATUSES,
    INVALID,
    PLANNER_ORIGIN,
    REVIEW_ORIGIN,
    SCENARIO_FIX_ORIGIN,
    SUPER_REVIEW,
    UNKNOWN,
    UNSETTLED_STATUSES,
    FindingState,
    ProvedFinding,
    Settings,
    TaskSpec,
    TaskState,
    TaskStatus,
    Usage,
)
from tests.task_clocks import NOW

ONE = TaskSpec(prompt="one")
TWO = TaskSpec(prompt="two", settings=Settings(model="opus"))
FIX = TaskSpec(prompt="fix it")


LAST = SuggestionPlacement("queued", "last")
NEXT = SuggestionPlacement("queued", "next")


def prompts(board: TaskBoard) -> list[str]:
    return [t.task.prompt for t in board.tasks]


def test_active_tasks_are_unsettled_and_left_alone_by_a_run() -> None:
    assert ACTIVE_STATUSES <= UNSETTLED_STATUSES
    assert ACTIVE_STATUSES <= LEFT_BY_RUN_STATUSES


def test_final_statuses_are_the_ends_of_a_run_alone() -> None:
    assert {"completed", "unverified", "gave_up", "cancelled", "error"} == FINAL_STATUSES
    assert not FINAL_STATUSES & (UNSETTLED_STATUSES | {"draft"})


def test_starts_empty() -> None:
    assert TaskBoard().tasks == ()


def test_add_appends_pending_tasks_with_distinct_ids() -> None:
    board = TaskBoard()
    first, second = board.add(ONE), board.add(TWO)
    assert first != second
    assert board.tasks == (TaskState(id=first, task=ONE), TaskState(id=second, task=TWO))
    assert board.get(second).task == TWO
    assert board.position(second) == 1


def test_pending_counts_the_tasks_waiting_to_run_alone() -> None:
    board = TaskBoard()
    running, _, done = board.add(ONE), board.add(TWO), board.add(FIX)
    board.add_draft(ONE, "planner")
    board.set_status(running, "running", NOW)
    board.set_status(done, "completed", NOW)

    assert board.pending == 1


def test_list_unsettled_gives_the_tasks_pending_running_or_verifying_in_order() -> None:
    board = TaskBoard()
    running, pending, verifying = board.add(ONE), board.add(TWO), board.add(FIX)
    done = board.add(ONE)
    board.add_draft(ONE, "planner")
    board.set_status(running, "running", NOW)
    board.set_status(verifying, "verifying", NOW)
    board.set_status(done, "completed", NOW)

    assert [state.id for state in board.list_unsettled()] == [running, pending, verifying]


def test_a_fix_goes_right_behind_the_task_it_fixes() -> None:
    board = TaskBoard()
    first = board.add(ONE)
    board.add(TWO)
    fix = board.add(FIX, fixes=first)
    assert prompts(board) == ["one", "fix it", "two"]
    assert board.get(fix).fixes == first
    assert board.position(fix) == 1


def test_edit_replaces_the_task_and_resets_it_to_pending() -> None:
    board = TaskBoard()
    first = board.add(ONE)
    board.set_status(first, "completed", NOW)
    board.edit(first, TWO)
    assert board.tasks == (TaskState(id=first, task=TWO),)


def test_moving_records_renames_them_in_every_task_but_completed_ones() -> None:
    board = TaskBoard()
    old, new = "docs/00024-feature-metrics.md", "docs/00025-feature-metrics.md"
    done, draft, running, other = (board.add(TaskSpec(prompt=f"Plan: {old}")) for _ in range(4))
    board.set_status(done, "completed", NOW)
    board.set_status(draft, "draft", NOW)
    board.set_status(running, "running", NOW)
    board.edit(other, TWO)
    board.move_records({old: new})
    assert prompts(board) == [f"Plan: {old}", f"Plan: {new}", f"Plan: {new}", "two"]
    assert [t.status for t in board.tasks] == ["completed", "draft", "running", "pending"]
    assert board.get(other).task == TWO


def test_setting_a_prompt_rewords_the_task_and_leaves_the_rest_as_it_is() -> None:
    board = TaskBoard()
    board.add(ONE)
    review = board.add_triggered(TaskSpec(prompt="Review commit c1", role="reviewer"), "review")
    board.set_status(review, "running", NOW)
    board.set_prompt(review, "Review commit c1\n\nLanded since")
    state = board.get(review)
    assert state.task == TaskSpec(prompt="Review commit c1\n\nLanded since", role="reviewer")
    assert (state.status, state.origin) == ("running", REVIEW_ORIGIN)
    assert prompts(board) == ["one", "Review commit c1\n\nLanded since"]


def test_a_triggered_task_goes_last_from_its_trigger() -> None:
    board = TaskBoard()
    board.add(ONE)
    task = TaskSpec(prompt="Fix failing check", role="coder")
    fix = board.add_triggered(task, "startup-fix")
    assert prompts(board) == ["one", "Fix failing check"]
    assert (board.get(fix).status, board.get(fix).origin) == ("pending", "startup-fix")


def test_a_triggered_task_is_linked_to_the_scenarios_it_is_queued_with() -> None:
    board = TaskBoard()
    writer = board.add_triggered(TaskSpec(prompt="Write", role="scenario-writer"), "scenario")
    arbiter = board.add_triggered(TaskSpec(prompt="Judge"), "scenario", scenarios=(4,))
    assert (board.get(writer).scenarios, board.get(arbiter).scenarios) == ((), (4,))


def test_linking_a_scenario_adds_it_once_and_notes_the_task_changed() -> None:
    board = TaskBoard()
    task_id = board.add_triggered(TaskSpec(prompt="Write"), "scenario", scenarios=(2,))
    board.take_changes()
    for scenario_id in (5, 2, 5):
        board.link_scenario(task_id, scenario_id)
    assert board.get(task_id).scenarios == (2, 5)
    assert set(board.take_changes().written) == {task_id}


def test_linking_a_scenario_to_a_task_off_the_board_is_refused() -> None:
    with pytest.raises(Refused):
        TaskBoard().link_scenario("9", 1)


def test_setting_what_a_task_proves_notes_the_task_changed() -> None:
    board = TaskBoard()
    task_id = board.add_triggered(TaskSpec(prompt="Prove F1"), "prove", "review")
    board.take_changes()
    board.set_proves(task_id, ProvedFinding(task="3", finding="F1"))
    assert board.get(task_id).proves == ProvedFinding(task="3", finding="F1")
    assert set(board.take_changes().written) == {task_id}


def test_edit_rejects_unknown_and_running_tasks() -> None:
    board = TaskBoard()
    first = board.add(ONE)
    with pytest.raises(Refused, match="No task with id 'nope'") as unknown:
        board.edit("nope", TWO)
    assert unknown.value.code == UNKNOWN
    for status in ("running", "verifying"):
        board.set_status(first, status, NOW)
        with pytest.raises(Refused, match="can't be edited while it runs") as running:
            board.edit(first, TWO)
        assert running.value.code == BUSY
    assert board.get(first).task == ONE


def test_edit_refuses_a_review_orbit_queued_but_not_one_the_user_added() -> None:
    board = TaskBoard()
    review = TaskSpec(prompt="Review commit abc", role="reviewer")
    queued, added = board.add_triggered(review, REVIEW_ORIGIN, "review"), board.add(review)
    board.set_status(queued, "completed", NOW)
    with pytest.raises(Refused, match="Reviews can't be edited") as refused:
        board.edit(queued, TWO)
    assert refused.value.code == INVALID
    board.edit(added, TWO)
    assert [t.task for t in board.tasks] == [review, TWO]


def test_a_triggered_task_is_queued_as_a_review_only_when_it_says_so() -> None:
    board = TaskBoard()
    audit = board.add_triggered(TaskSpec(prompt="Audit"), "audit", "review")
    look = board.add_triggered(TaskSpec(prompt="Look", role="reviewer"), "look")
    assert [state.queued_as for state in board.tasks] == ["review", "task"]
    with pytest.raises(Refused, match="Reviews can't be edited"):
        board.edit(audit, TWO)
    board.edit(look, TWO)
    assert board.get(look).task == TWO


def test_a_draft_is_queued_as_a_review_only_when_it_says_so() -> None:
    board = TaskBoard()
    audit = board.add_draft(TaskSpec(prompt="Audit"), None, "audit", "review")
    look = board.add_draft(TaskSpec(prompt="Look", role="reviewer"), None, "look")
    assert [(state.status, state.queued_as) for state in board.tasks] == [
        ("draft", "review"),
        ("draft", "task"),
    ]
    with pytest.raises(Refused, match="Reviews can't be edited"):
        board.edit(audit, TWO)
    board.edit(look, TWO)
    assert board.get(look).task == TWO


def test_noting_a_merge_with_a_commit_records_the_latest_one_landed() -> None:
    board = TaskBoard()
    task_id = board.add(ONE)
    board.take_changes()
    board.note_merge(task_id, "merged", "8e41c2a")
    assert (board.get(task_id).merge, board.get(task_id).commit) == ("merged", "8e41c2a")
    assert task_id in board.take_changes().written
    board.note_merge(task_id, "rebased", "9f00d1e")
    assert board.get(task_id).commit == "9f00d1e"


def test_noting_a_merge_without_a_commit_keeps_the_one_landed_before() -> None:
    board = TaskBoard()
    landed, never = board.add(ONE), board.add(TWO)
    board.note_merge(landed, "merged", "8e41c2a")
    board.note_merge(landed, "conflict")
    board.note_merge(never, "blocked")
    assert (board.get(landed).merge, board.get(landed).commit) == ("conflict", "8e41c2a")
    assert board.get(never).commit is None


def test_setting_what_a_task_reviewed_records_the_ids_in_their_order() -> None:
    board = TaskBoard()
    review = board.add_triggered(TaskSpec(prompt="Review", role="reviewer"), "review", "review")
    board.take_changes()
    board.set_reviewed(review, ("6", "7"))
    assert board.get(review).reviewed == ("6", "7")
    assert review in board.take_changes().written


def test_setting_a_tasks_batch_moves_it_into_that_batch_alone() -> None:
    board = TaskBoard()
    task_id, other = board.add(ONE), board.add(TWO)
    board.take_changes()
    board.set_batch(task_id, "batch-4")
    assert (board.get(task_id).batch, board.get(other).batch) == ("batch-4", None)
    assert list(board.take_changes().written) == [task_id]


def test_setting_a_reviews_findings_replaces_those_it_had() -> None:
    board = TaskBoard()
    review = board.add_triggered(TaskSpec(prompt="Look", role="bugs-reviewer"), "bugs", "review")
    board.set_findings(review, (FindingState(id="F1", title="Crash", lens="bugs-reviewer"),))
    board.take_changes()
    fixed = FindingState(id="F1", title="Crash", lens="bugs-reviewer", outcome="fixed", task="5")
    board.set_findings(review, (fixed,))
    assert board.get(review).findings == (fixed,)
    assert review in board.take_changes().written


def test_next_runnable_skips_done_running_and_already_tried_tasks() -> None:
    board = TaskBoard()
    ids = [board.add(TaskSpec(prompt=str(i))) for i in range(6)]
    statuses = [
        "completed",
        "unverified",
        "running",
        "verifying",
        "error",
        "cancelled",
    ]
    for task_id, status in zip(ids, statuses, strict=True):
        board.set_status(task_id, status, NOW)  # type: ignore[arg-type]
    assert board.next_runnable() == ids[4]
    assert board.next_runnable(skip={ids[4]}) == ids[5]
    assert board.next_runnable(skip=set(ids[4:])) is None


def test_next_runnable_takes_first_before_board_order_while_it_is_runnable() -> None:
    board = TaskBoard()
    ids = [board.add(TaskSpec(prompt=str(i))) for i in range(3)]
    board.set_status(ids[0], "error", NOW)
    board.set_status(ids[2], "error", NOW)
    assert board.next_runnable(first=ids[2]) == ids[2]
    assert board.next_runnable(skip={ids[2]}, first=ids[2]) == ids[0]
    board.set_status(ids[2], "completed", NOW)
    assert board.next_runnable(first=ids[2]) == ids[0]
    assert board.next_runnable(first="gone") == ids[0]


def test_next_runnable_skips_work_a_retirement_cancelled_but_not_other_cancelled_work() -> None:
    board = TaskBoard()
    retired = board.add_triggered(
        TaskSpec(prompt="Make S1's behaviour hold: x"), SCENARIO_FIX_ORIGIN
    )
    interrupted = board.add_triggered(
        TaskSpec(prompt="Make S2's behaviour hold: y"), SCENARIO_FIX_ORIGIN
    )
    board.finish(retired, "cancelled", NOW, word_retired_work(1))
    board.finish(interrupted, "cancelled", NOW, INTERRUPTED)
    assert board.next_runnable() == interrupted
    assert board.next_runnable(first=retired) == interrupted


def test_next_runnable_skips_work_left_unchecked_until_it_is_edited() -> None:
    board = TaskBoard()
    left = board.add(ONE)
    crashed = board.add(TWO)
    board.finish(left, "error", NOW, *word_unchecked_again("No space left on device"))
    board.finish(crashed, "error", NOW, "Error: Crashed")
    assert board.next_runnable(first=left) == crashed

    board.edit(left, ONE)

    assert board.next_runnable(first=left) == left


def fix_after_an_error(fix_status: TaskStatus) -> tuple[TaskBoard, str, str]:
    board = TaskBoard()
    first = board.add(ONE)
    second = board.add(TWO)
    board.finish(first, "error", NOW, "Crashed")
    board.finish(second, "unverified", NOW, "Lint failed")
    fix = board.add(FIX, fixes=second)
    board.finish(fix, fix_status, NOW, "Crashed")
    return board, first, fix


@pytest.mark.parametrize("status", ["error", "cancelled"])
def test_next_runnable_takes_a_fix_cut_short_before_earlier_tasks(status: TaskStatus) -> None:
    board, first, fix = fix_after_an_error(status)
    assert board.next_runnable() == fix
    assert board.next_runnable(first=first) == fix
    assert board.next_runnable(skip={fix}) == first


@pytest.mark.parametrize("status", ["pending", "unverified", "gave_up"])
def test_next_runnable_keeps_board_order_for_a_fix_still_to_run_or_settled(
    status: TaskStatus,
) -> None:
    board, first, _ = fix_after_an_error(status)
    assert board.next_runnable() == first


def test_next_runnable_limits_a_fix_cut_short_to_roles_and_excludes() -> None:
    board, _, fix = fix_after_an_error("error")
    assert board.next_runnable(roles={"coder"}) == fix
    assert board.next_runnable(roles={"reviewer"}) is None
    assert board.next_runnable(exclude={"coder"}) is None
    board.add_first(TaskSpec(prompt="review", role="reviewer"))
    assert board.next_runnable(roles={"reviewer"}) == board.tasks[0].id


def test_a_passing_fix_completes_the_tasks_it_fixed() -> None:
    board = TaskBoard()
    first = board.add(ONE)
    other = board.add(TWO)
    board.set_status(first, "unverified", NOW)
    board.set_status(other, "unverified", NOW)
    fix = board.add(FIX, fixes=first)
    board.set_status(fix, "unverified", NOW)
    fix_of_fix = board.add(FIX, fixes=fix)

    board.set_status(fix_of_fix, "completed", NOW)
    board.mark_fixed(fix_of_fix)
    assert [t.status for t in board.tasks] == ["completed", "completed", "completed", "unverified"]


def test_marking_fixed_leaves_tasks_that_changed_since_alone() -> None:
    board = TaskBoard()
    first = board.add(ONE)
    board.set_status(first, "unverified", NOW)
    fix = board.add(FIX, fixes=first)
    board.edit(first, TWO)
    board.edit(fix, FIX)
    assert board.get(fix).fixes == first

    board.set_status(fix, "completed", NOW)
    board.mark_fixed(fix)
    assert [t.status for t in board.tasks] == ["pending", "completed"]
    board.mark_fixed(first)
    assert board.get(first).status == "pending"


def test_a_tasks_fixes_are_listed_with_it_down_the_chain_in_run_order() -> None:
    board = TaskBoard()
    first = board.add(ONE)
    board.add(TWO)
    fix = board.add(FIX, fixes=first)
    fix_of_fix = board.add(FIX, fixes=fix)

    assert [state.id for state in board.list_fixes(first)] == [first, fix, fix_of_fix]
    assert [state.id for state in board.list_fixes(fix)] == [fix, fix_of_fix]
    assert board.list_fixes("99") == ()


def test_giving_up_a_task_waiting_gives_up_its_fixes_waiting_and_leaves_the_rest() -> None:
    board = TaskBoard()
    first = board.add(ONE)
    other = board.add(TWO)
    board.finish(first, "unverified", NOW)
    fix = board.add(FIX, fixes=first)
    board.finish(fix, "cancelled", NOW)
    fix_of_fix = board.add(FIX, fixes=fix)

    given_up = board.give_up_waiting(first, "Escalated.", NOW)

    assert given_up == (fix, fix_of_fix)
    statuses = [board.get(task_id).status for task_id in (first, fix, fix_of_fix, other)]
    assert statuses == ["unverified", "gave_up", "gave_up", "pending"]
    assert (board.get(fix).reason, board.get(fix).reason_detail) == gave_up("Escalated.")


def test_giving_up_a_task_running_leaves_it_to_its_run() -> None:
    board = TaskBoard()
    first = board.add(ONE)
    board.set_status(first, "running", NOW)

    assert board.give_up_waiting(first, "Escalated.", NOW) == ()
    assert board.get(first).status == "running"


def test_finishing_a_fix_completes_what_it_fixed_but_other_endings_do_not() -> None:
    board = TaskBoard()
    first = board.add(ONE)
    board.finish(first, "unverified", NOW)
    fix = board.add(FIX, fixes=first)
    board.finish(fix, "error", NOW)
    assert [t.status for t in board.tasks] == ["unverified", "error"]
    board.finish(fix, "completed", NOW)
    assert [t.status for t in board.tasks] == ["completed", "completed"]


def reasons(board: TaskBoard) -> list[tuple[str, str]]:
    return [(t.reason, t.reason_detail) for t in board.tasks]


def test_finishing_with_a_reason_records_it() -> None:
    board = TaskBoard()
    first = board.add(ONE)
    board.finish(first, "unverified", NOW, "Unit tests failed", "2 failed, 5 passed")
    assert board.get(first).status == "unverified"
    assert reasons(board) == [("Unit tests failed", "2 failed, 5 passed")]


def test_finishing_as_completed_leaves_no_reason() -> None:
    board = TaskBoard()
    first = board.add(ONE)
    board.finish(first, "error", NOW, "Crashed", "Traceback")
    board.finish(first, "completed", NOW)
    assert reasons(board) == [("", "")]


def test_running_again_clears_the_reason() -> None:
    board = TaskBoard()
    first = board.add(ONE)
    board.finish(first, "error", NOW, "Crashed", "Traceback")
    board.set_status(first, "running", NOW)
    assert reasons(board) == [("", "")]


def test_other_status_changes_keep_the_reason() -> None:
    board = TaskBoard()
    first = board.add(ONE)
    board.finish(first, "error", NOW, "Crashed", "Traceback")
    board.set_status(first, "cancelled", NOW)
    assert reasons(board) == [("Crashed", "Traceback")]


def test_a_status_change_times_the_task_at_the_time_given() -> None:
    board = TaskBoard()
    first = board.add(ONE)
    board.set_status(first, "running", NOW)
    board.set_status(first, "verifying", NOW + timedelta(minutes=1))
    board.finish(first, "unverified", NOW + timedelta(minutes=2), "Lint failed")
    state = board.get(first)
    assert (state.started_at, state.verify_started_at) == (NOW, NOW + timedelta(minutes=1))
    assert (state.verify_ended_at, state.ended_at) == (NOW + timedelta(minutes=2),) * 2


def test_editing_an_ended_task_forgets_when_it_ended_but_not_when_it_started() -> None:
    board = TaskBoard()
    first = board.add(ONE)
    board.set_status(first, "running", NOW)
    board.finish(first, "error", NOW + timedelta(minutes=1), "Crashed")
    board.edit(first, TWO)
    assert (board.get(first).started_at, board.get(first).ended_at) == (NOW, None)


def test_accepting_a_draft_leaves_it_untimed() -> None:
    board = TaskBoard()
    draft = board.add_draft(ONE, "planner")
    board.accept(draft)
    state = board.get(draft)
    assert (state.status, state.started_at, state.ended_at) == ("pending", None, None)


def test_editing_clears_the_reason() -> None:
    board = TaskBoard()
    first = board.add(ONE)
    board.finish(first, "gave_up", NOW, "Gave up", "It contradicts itself")
    board.edit(first, TWO)
    assert reasons(board) == [("", "")]


def test_a_passing_fix_clears_the_reasons_of_the_tasks_it_completes() -> None:
    board = TaskBoard()
    first = board.add(ONE)
    board.finish(first, "unverified", NOW, "Unit tests failed", "1 failed")
    fix = board.add(FIX, fixes=first)
    board.finish(fix, "unverified", NOW, "Lint failed", "E501")
    fix_of_fix = board.add(FIX, fixes=fix)
    board.finish(fix_of_fix, "completed", NOW)
    assert [t.status for t in board.tasks] == ["completed"] * 3
    assert reasons(board) == [("", "")] * 3


def test_a_failing_fix_leaves_the_reason_of_what_it_fixed() -> None:
    board = TaskBoard()
    first = board.add(ONE)
    board.finish(first, "unverified", NOW, "Unit tests failed", "1 failed")
    fix = board.add(FIX, fixes=first)
    board.finish(fix, "error", NOW, "Crashed", "Traceback")
    assert reasons(board) == [("Unit tests failed", "1 failed"), ("Crashed", "Traceback")]


def test_next_runnable_can_be_limited_to_roles_or_exclude_them() -> None:
    board = TaskBoard()
    review = board.add(TaskSpec(prompt="review", role="reviewer"))
    code = board.add(TaskSpec(prompt="code"))
    assert board.next_runnable(roles={"coder"}) == code
    assert board.next_runnable(roles={"planner"}) is None
    assert board.next_runnable(exclude={"reviewer"}) == code
    assert board.next_runnable(roles={"reviewer", "super-reviewer"}) == review


def test_tasks_given_up_on_are_not_run_again() -> None:
    board = TaskBoard()
    task_id = board.add(ONE)
    board.set_status(task_id, "gave_up", NOW)
    assert board.next_runnable() is None


def test_fixes_inherit_the_origin_batch_and_round_of_what_they_fix() -> None:
    board = TaskBoard()
    suggestion = board.add_suggestion(
        TaskSpec(prompt="tidy"), batch="batch-1", round=2, placement=LAST
    )
    assert board.get(suggestion).origin == REVIEW_ORIGIN
    fix = board.add(FIX, fixes=suggestion)
    state = board.get(fix)
    assert (state.origin, state.batch, state.round) == ("review", "batch-1", 2)


def test_suggestions_take_the_origin_they_are_given() -> None:
    board = TaskBoard()
    suggestion = board.add_suggestion(
        TaskSpec(prompt="tidy"), batch="batch-1", round=0, placement=LAST, origin=SUPER_REVIEW
    )
    assert board.get(suggestion).origin == SUPER_REVIEW


def test_suggestions_join_the_end_of_the_queue() -> None:
    board = TaskBoard()
    first = board.add(ONE)
    suggestion = board.add_suggestion(
        TaskSpec(prompt="tidy"), batch="batch-1", round=1, placement=LAST
    )
    assert [t.id for t in board.tasks] == [first, suggestion]


@pytest.mark.parametrize(
    ("placement", "status", "prompts_after"),
    [
        (SuggestionPlacement("draft", "first"), "draft", ["new", "one", "two", "F0"]),
        (SuggestionPlacement("draft", "last"), "draft", ["one", "two", "F0", "new"]),
        (SuggestionPlacement("queued", "first"), "pending", ["new", "one", "two", "F0"]),
        (SuggestionPlacement("queued", "next"), "pending", ["one", "new", "two", "F0"]),
        (SuggestionPlacement("queued", "last"), "pending", ["one", "two", "F0", "new"]),
    ],
)
def test_a_suggestion_lands_where_its_placement_says_in_its_batch_from_its_origin(
    placement: SuggestionPlacement, status: TaskStatus, prompts_after: list[str]
) -> None:
    board = TaskBoard()
    running = board.add(ONE)
    board.set_status(running, "running", NOW)
    board.add(TWO)
    board.add_suggestion(TaskSpec(prompt="F0"), "batch-1", 1, LAST)
    added = board.add_suggestion(TaskSpec(prompt="new"), "batch-2", 3, placement, "fit-review")
    assert prompts(board) == prompts_after
    state = board.get(added)
    assert (state.status, state.origin, state.batch, state.round) == (
        status,
        "fit-review",
        "batch-2",
        3,
    )


def suggest_next(board: TaskBoard, prompt: str) -> str:
    return board.add_suggestion(TaskSpec(prompt=prompt), "batch-1", 1, NEXT, "merge-pass")


def test_suggestions_added_next_go_right_after_the_running_task_in_the_order_filed() -> None:
    board = TaskBoard()
    running = board.add(ONE)
    board.set_status(running, "running", NOW)
    board.add(TaskSpec(prompt="plan two"))
    board.add(TaskSpec(prompt="plan three"))
    suggest_next(board, "F1")
    suggest_next(board, "F2")
    assert prompts(board) == ["one", "F1", "F2", "plan two", "plan three"]


def test_a_suggestion_added_next_runs_in_its_batch_from_its_origin() -> None:
    board = TaskBoard()
    fix = suggest_next(board, "F1")
    state = board.get(fix)
    assert (state.status, state.origin, state.batch, state.round) == (
        "pending",
        "merge-pass",
        "batch-1",
        1,
    )


def test_a_suggestion_added_next_goes_behind_the_suggestions_queued_at_the_front() -> None:
    board = TaskBoard()
    running = board.add(ONE)
    board.set_status(running, "running", NOW)
    board.add(TaskSpec(prompt="plan two"))
    suggest_next(board, "F1")
    suggest_next(board, "F2")
    suggest_next(board, "F3")
    assert prompts(board) == ["one", "F1", "F2", "F3", "plan two"]


def test_with_nothing_running_a_suggestion_added_next_goes_first() -> None:
    board = TaskBoard()
    for prompt in ("plan one", "plan two", "plan three"):
        board.add(TaskSpec(prompt=prompt))
    suggest_next(board, "F1")
    assert prompts(board) == ["F1", "plan one", "plan two", "plan three"]


def test_a_suggestion_added_next_goes_behind_the_fixes_queued_after_a_running_fix() -> None:
    board = TaskBoard()
    board.add(TaskSpec(prompt="plan one"))
    running = suggest_next(board, "F0")
    suggest_next(board, "F1")
    board.set_status(running, "running", NOW)
    suggest_next(board, "F2")
    assert prompts(board) == ["F0", "F1", "F2", "plan one"]


def test_a_suggestion_added_next_goes_ahead_of_drafts() -> None:
    board = TaskBoard()
    running = board.add(ONE)
    board.set_status(running, "running", NOW)
    board.add_draft(TaskSpec(prompt="draft"), "planner")
    board.add(TaskSpec(prompt="plan two"))
    suggest_next(board, "F1")
    assert prompts(board) == ["one", "F1", "draft", "plan two"]


def test_a_suggestion_added_next_goes_ahead_of_the_first_task_with_a_fix_behind_it() -> None:
    board = TaskBoard()
    running = board.add(ONE)
    board.set_status(running, "running", NOW)
    board.add(TaskSpec(prompt="plan two"))
    board.add(TaskSpec(prompt="plan three"))
    board.add_suggestion(TaskSpec(prompt="F1"), "batch-1", 1, LAST, "merge-pass")
    suggest_next(board, "F2")
    assert prompts(board) == ["one", "F2", "plan two", "plan three", "F1"]


def test_a_suggestion_added_next_with_no_pending_task_goes_at_the_end() -> None:
    board = TaskBoard()
    done = board.add(ONE)
    board.finish(done, "completed", NOW)
    suggest_next(board, "F1")
    assert prompts(board) == ["one", "F1"]


def test_editing_a_suggestion_keeps_where_it_came_from() -> None:
    board = TaskBoard()
    suggestion = board.add_suggestion(
        TaskSpec(prompt="tidy"), batch="batch-1", round=1, placement=LAST
    )
    board.set_status(suggestion, "error", NOW)
    board.set_attempt(suggestion, 2, 5)
    board.edit(suggestion, TaskSpec(prompt="tidy more"))
    state = board.get(suggestion)
    assert (state.origin, state.batch, state.round) == ("review", "batch-1", 1)
    assert (state.status, state.attempt, state.task.prompt) == ("pending", 0, "tidy more")


def test_drafts_wait_until_accepted() -> None:
    board = TaskBoard()
    draft = board.add_draft(TaskSpec(prompt="plan step"), "planner")
    assert (board.get(draft).status, board.get(draft).origin) == ("draft", PLANNER_ORIGIN)
    assert board.next_runnable() is None
    board.accept(draft)
    assert board.get(draft).status == "pending"
    assert board.next_runnable() == draft


def test_only_drafts_can_be_accepted() -> None:
    board = TaskBoard()
    task_id = board.add(ONE)
    with pytest.raises(Refused, match="isn't a draft") as refused:
        board.accept(task_id)
    assert refused.value.code == INVALID


def test_tasks_can_be_removed_unless_they_run() -> None:
    board = TaskBoard()
    first, second = board.add(ONE), board.add(TWO)
    board.remove(first)
    assert [t.id for t in board.tasks] == [second]
    board.set_status(second, "running", NOW)
    with pytest.raises(ValueError, match="while it runs") as refused:
        board.remove(second)
    assert isinstance(refused.value, Refused)
    assert refused.value.code == BUSY
    assert str(refused.value) == refused.value.message == "Task '2' can't be removed while it runs."


def test_removing_a_task_makes_its_fixes_top_level_where_they_were() -> None:
    board = TaskBoard()
    suggestion = board.add_suggestion(
        TaskSpec(prompt="tidy"), batch="batch-1", round=2, placement=LAST
    )
    fix = board.add(FIX, fixes=suggestion)
    board.remove(suggestion)
    state = board.get(fix)
    assert state.fixes is None
    assert (state.origin, state.batch, state.round) == ("review", "batch-1", 2)


def test_removing_the_middle_of_a_chain_keeps_the_chain() -> None:
    board = TaskBoard()
    first = board.add(ONE)
    board.finish(first, "unverified", NOW)
    fix = board.add(FIX, fixes=first)
    board.finish(fix, "unverified", NOW)
    fix_of_fix = board.add(FIX, fixes=fix)
    board.remove(fix)
    assert board.get(fix_of_fix).fixes == first
    board.finish(fix_of_fix, "completed", NOW)
    assert [t.status for t in board.tasks] == ["completed", "completed"]


def test_a_fix_records_each_removed_task_its_chain_ran_through_nearest_first() -> None:
    board = TaskBoard()
    first = board.add(ONE)
    board.finish(first, "unverified", NOW)
    fix = board.add(FIX, fixes=first)
    board.finish(fix, "unverified", NOW)
    fix_of_fix = board.add(FIX, fixes=fix)
    board.remove(fix)
    board.remove(first)
    assert (board.get(fix_of_fix).fixes, board.get(fix_of_fix).fixes_removed) == (
        None,
        (fix, first),
    )


def test_a_fix_takes_on_the_removed_tasks_its_removed_fixed_task_recorded() -> None:
    board = TaskBoard()
    first = board.add(ONE)
    board.finish(first, "unverified", NOW)
    fix = board.add(FIX, fixes=first)
    board.finish(fix, "unverified", NOW)
    fix_of_fix = board.add(FIX, fixes=fix)
    board.remove(first)
    board.remove(fix)
    assert board.get(fix_of_fix).fixes_removed == (fix, first)


def test_removing_a_task_no_one_fixes_records_it_on_no_other_task() -> None:
    board = TaskBoard()
    first, second = board.add(ONE), board.add(TWO)
    board.remove(first)
    assert board.get(second).fixes_removed == ()


def test_a_fix_whose_fixed_task_was_removed_still_completes() -> None:
    board = TaskBoard()
    first = board.add(ONE)
    board.finish(first, "unverified", NOW)
    fix = board.add(FIX, fixes=first)
    board.remove(first)
    board.finish(fix, "completed", NOW)
    assert [(t.id, t.status) for t in board.tasks] == [(fix, "completed")]


def test_each_task_adds_up_the_usage_of_its_own_turns() -> None:
    board = TaskBoard()
    first, second = board.add(ONE), board.add(TWO)
    board.add_usage(first, Usage(input_tokens=100, cost_usd=0.5, turns=1))
    board.add_usage(first, Usage(output_tokens=20, cost_usd=0.25, turns=2))
    board.add_usage(second, Usage(input_tokens=7, cost_usd=0.01))
    assert board.get(first).usage == Usage(
        input_tokens=100, output_tokens=20, cost_usd=0.75, turns=3
    )
    assert board.get(second).usage == Usage(input_tokens=7, cost_usd=0.01)
    board.edit(first, TWO)
    assert board.get(first).usage.tokens == 120


def test_restore_keeps_the_given_tasks_in_order() -> None:
    saved = (TaskState(id="3", task=TWO), TaskState(id="1", task=ONE, status="completed"))
    board = TaskBoard()
    board.restore(saved)
    assert board.tasks == saved


def test_restore_replaces_what_the_board_held() -> None:
    board = TaskBoard()
    board.add(ONE)
    board.add(TWO)
    board.restore((TaskState(id="7", task=FIX),))
    assert prompts(board) == ["fix it"]


def test_restored_ids_carry_on_after_the_highest() -> None:
    board = TaskBoard()
    board.restore((TaskState(id="5", task=ONE), TaskState(id="2", task=TWO)))
    assert board.add(FIX) == "6"


def test_restored_ids_skip_past_tasks_removed_before_saving() -> None:
    board = TaskBoard()
    ids = [board.add(TaskSpec(prompt=str(i))) for i in range(3)]
    board.remove(ids[-1])
    restored = TaskBoard()
    restored.restore(board.tasks, board.last_id)
    assert restored.add(FIX) == "4"


def test_restored_ids_carry_on_after_the_highest_task_above_the_last_id_given() -> None:
    board = TaskBoard()
    board.restore((TaskState(id="5", task=ONE),), last_id=2)
    assert board.add(FIX) == "6"


def test_restored_without_a_last_id_ids_reuse_those_of_tasks_removed_before() -> None:
    board = TaskBoard()
    ids = [board.add(TaskSpec(prompt=str(i))) for i in range(3)]
    board.remove(ids[-1])
    restored = TaskBoard()
    restored.restore(board.tasks)
    assert restored.add(FIX) == "3"


def test_the_last_id_is_the_highest_handed_out_removed_tasks_included() -> None:
    board = TaskBoard()
    assert board.last_id == 0
    first = board.add(ONE)
    board.append(TaskState(id="x", task=TWO))
    board.remove(board.add_first(FIX))
    board.remove(first)
    assert board.last_id == 3


def test_the_last_id_restored_is_the_higher_of_the_one_given_and_the_tasks() -> None:
    board = TaskBoard()
    board.restore((TaskState(id="5", task=ONE),), last_id=2)
    assert board.last_id == 5
    board.restore((TaskState(id="5", task=ONE),), last_id=9)
    assert board.last_id == 9


def test_restoring_no_tasks_starts_ids_again_from_one() -> None:
    board = TaskBoard()
    board.add(ONE)
    board.restore(())
    assert board.tasks == ()
    assert board.add(TWO) == "1"


def test_restore_keeps_non_numeric_ids_but_ignores_them_for_the_next_id() -> None:
    board = TaskBoard()
    saved = (TaskState(id="abc", task=ONE), TaskState(id="2", task=TWO))
    board.restore(saved)
    assert board.tasks == saved
    assert board.add(FIX) == "3"


@pytest.mark.parametrize("status", ["running", "verifying"])
def test_a_crash_cancels_tasks_that_were_running(status: TaskStatus) -> None:
    task = TaskState(id="1", task=ONE, status=status)
    (left,), changed = interrupted((task,), NOW)
    assert (left.status, left.reason, changed) == ("cancelled", INTERRUPTED, 1)


def test_a_crash_ends_a_running_task_then_keeping_when_it_started() -> None:
    started = NOW - timedelta(minutes=5)
    task = TaskState(id="1", task=ONE, status="running", started_at=started)
    (left,), _ = interrupted((task,), NOW)
    assert (left.started_at, left.ended_at) == (started, NOW)


def test_a_crash_ends_a_verifying_task_and_its_verification_then() -> None:
    started = NOW - timedelta(minutes=5)
    task = TaskState(
        id="1",
        task=ONE,
        status="verifying",
        started_at=started,
        verify_started_at=NOW - timedelta(minutes=1),
    )
    (left,), _ = interrupted((task,), NOW)
    assert (left.started_at, left.verify_ended_at, left.ended_at) == (started, NOW, NOW)


def test_a_crash_gives_its_reason_in_place_of_any_earlier_one() -> None:
    task = TaskState(id="1", task=ONE, status="running", reason="Old", reason_detail="Old detail")
    (left,), _ = interrupted((task,), NOW)
    assert (left.reason, left.reason_detail) == (INTERRUPTED, "")


@pytest.mark.parametrize(
    "status",
    ["draft", "pending", "completed", "unverified", "gave_up", "cancelled", "error"],
)
def test_a_crash_leaves_tasks_that_were_not_running_alone(status: TaskStatus) -> None:
    earlier = NOW - timedelta(minutes=5)
    task = TaskState(
        id="1",
        task=ONE,
        status=status,
        reason="Lint failed",
        reason_detail="E501",
        started_at=earlier,
        ended_at=earlier if status in FINAL_STATUSES else None,
    )
    assert interrupted((task,), NOW) == ((task,), 0)


def test_a_crash_keeps_everything_but_the_status_reason_and_times_and_counts_each_change() -> None:
    usage = Usage(input_tokens=5)
    fixed = TaskState(id="1", task=ONE, status="unverified", origin="review", batch="b", round=2)
    fix = TaskState(
        id="2", task=FIX, status="running", fixes="1", attempt=1, max_attempts=3, usage=usage
    )
    other = TaskState(id="3", task=TWO, status="verifying")
    tasks, changed = interrupted((fixed, fix, other), NOW)
    cancelled = {"status": "cancelled", "reason": INTERRUPTED, "ended_at": NOW}
    assert tasks == (
        fixed,
        fix.model_copy(update=cancelled),
        other.model_copy(update=cancelled | {"verify_ended_at": NOW}),
    )
    assert changed == 2


def test_an_appended_task_keeps_its_state_under_the_next_id() -> None:
    board = TaskBoard()
    board.restore((TaskState(id="4", task=ONE),))
    draft = TaskState(id="1", task=FIX, status="draft", origin="planner")
    assert board.append(draft) == "5"
    assert board.tasks[-1] == draft.model_copy(update={"id": "5"})


def test_a_draft_records_the_role_that_proposed_it() -> None:
    board = TaskBoard()
    draft = board.add_draft(ONE, "architect")
    board.accept(draft)
    board.edit(draft, TWO)
    assert board.get(draft).proposed_by == "architect"


def test_a_task_added_first_runs_next_from_the_users_origin_unless_given() -> None:
    board = TaskBoard()
    board.add(ONE)
    mine = board.add_first(TWO)
    triggered = board.add_first(FIX, "nightly")
    assert [t.id for t in board.tasks[:2]] == [triggered, mine]
    assert [t.origin for t in board.tasks[:2]] == ["nightly", "manual"]


def test_tasks_added_otherwise_record_no_proposer() -> None:
    board = TaskBoard()
    added = board.add(ONE)
    board.add_first(TWO)
    board.add_suggestion(FIX, "b1", 1, LAST)
    board.add(FIX, fixes=added)
    assert [t.proposed_by for t in board.tasks] == [None] * 4


def test_a_restored_task_keeps_its_proposer_or_none() -> None:
    board = TaskBoard()
    board.restore(
        (
            TaskState.model_validate({"id": "1", "task": ONE.model_dump()}),
            TaskState(id="2", task=TWO, proposed_by="planner"),
        )
    )
    assert [t.proposed_by for t in board.tasks] == [None, "planner"]


def proposals() -> TaskBoard:
    board = TaskBoard()
    board.add_draft(TaskSpec(prompt="Add it\n\nAdd the flag."), "planner")
    board.accept(board.add_draft(ONE, "planner"))
    board.add_draft(TaskSpec(prompt="Doc it"), "planner")
    board.add(TWO)
    board.add_draft(FIX, "architect")
    return board


def test_a_roles_drafts_are_those_it_proposed_still_drafts_in_list_order() -> None:
    assert [t.id for t in proposals().drafts_of("planner")] == ["1", "3"]


def test_a_roles_own_draft_is_found() -> None:
    assert proposals().draft_of("3", "planner").task.prompt == "Doc it"


@pytest.mark.parametrize(
    ("task_id", "code", "message"),
    [
        ("99", UNKNOWN, "No task with id '99'."),
        ("4", INVALID, "Task 4 isn't one of your drafts."),
        ("5", INVALID, "Task 5 isn't one of your drafts."),
        ("2", INVALID, "Task 2 isn't a draft any more; the user accepted or edited it."),
    ],
)
def test_a_task_that_isnt_the_roles_draft_is_refused(task_id: str, code: str, message: str) -> None:
    with pytest.raises(Refused) as caught:
        proposals().draft_of(task_id, "planner")
    assert (caught.value.code, caught.value.message) == (code, message)


def test_a_draft_reads_as_its_id_title_and_the_rest_of_its_prompt() -> None:
    board = proposals()
    assert draft_line(board.get("1")) == "1 · Add it"
    assert draft_text(board.get("1")) == "1 · Add it\n\nAdd the flag."
    assert draft_text(board.get("3")) == "3 · Doc it"


def test_a_draft_whose_prompt_starts_with_a_blank_line_reads_as_its_stripped_title() -> None:
    board = TaskBoard()
    state = board.get(board.add_draft(TaskSpec(prompt="\n  Fix the parser\nbody"), "planner"))
    assert draft_line(state) == "1 · Fix the parser"
    assert draft_text(state) == "1 · Fix the parser\n\nbody"


def test_editing_a_draft_keeps_it_a_draft_in_its_place_and_marks_it_edited() -> None:
    board = proposals()
    board.edit_draft("3", TaskSpec(prompt="New title\n\nBody"), "planner")
    edited = board.get("3")
    assert [t.id for t in board.tasks] == ["1", "2", "3", "4", "5"]
    assert (edited.task.prompt, edited.status, edited.edited) == (
        "New title\n\nBody",
        "draft",
        True,
    )
    assert (edited.proposed_by, edited.origin) == ("planner", PLANNER_ORIGIN)


def test_editing_a_draft_keeps_the_skills_it_was_proposed_with() -> None:
    board = TaskBoard()
    skilled = TaskSpec(prompt="Add it", skills=("python", "application"))
    task_id = board.add_draft(skilled, "planner")
    board.edit_draft(task_id, TaskSpec(prompt="Add it\n\nWith a flag.", role="writer"), "planner")
    edited = board.get(task_id).task
    assert (edited.prompt, edited.role) == ("Add it\n\nWith a flag.", "writer")
    assert edited.skills == ("python", "application")


def test_accepting_or_the_user_editing_a_draft_clears_its_edited_mark() -> None:
    board = proposals()
    for task_id in ("1", "3"):
        board.edit_draft(task_id, TWO, "planner")
    board.accept("1")
    board.edit("3", ONE)
    assert [(t.status, t.edited) for t in (board.get("1"), board.get("3"))] == [
        ("pending", False),
        ("pending", False),
    ]


def test_removing_a_draft_takes_it_off_the_list() -> None:
    board = proposals()
    board.remove_draft("3", "planner")
    assert [t.id for t in board.tasks] == ["1", "2", "4", "5"]


@pytest.mark.parametrize(
    ("task_id", "message"),
    [
        ("99", "No task with id '99'."),
        ("4", "Task 4 isn't one of your drafts."),
        ("5", "Task 5 isn't one of your drafts."),
        ("2", "Task 2 isn't a draft any more; the user accepted or edited it."),
    ],
)
def test_editing_or_removing_a_task_that_isnt_the_roles_draft_is_refused(
    task_id: str, message: str
) -> None:
    board = proposals()
    before = board.tasks
    with pytest.raises(Refused, match=re.escape(message)):
        board.edit_draft(task_id, TWO, "planner")
    with pytest.raises(Refused, match=re.escape(message)):
        board.remove_draft(task_id, "planner")
    assert board.tasks == before


@pytest.mark.parametrize(
    ("task_id", "before", "order"),
    [
        ("3", "1", ["3", "1", "2", "4", "5"]),
        ("1", "3", ["2", "1", "3", "4", "5"]),
        ("1", None, ["2", "3", "4", "5", "1"]),
    ],
)
def test_moving_a_draft_puts_it_before_another_or_at_the_end(
    task_id: str, before: str | None, order: list[str]
) -> None:
    board = proposals()
    board.edit_draft("1", TWO, "planner")
    board.move_draft(task_id, before, "planner")
    assert [t.id for t in board.tasks] == order
    assert [(t.status, t.edited) for t in (board.get("1"), board.get("3"))] == [
        ("draft", True),
        ("draft", False),
    ]


@pytest.mark.parametrize(
    ("task_id", "before", "message"),
    [
        ("99", "1", "No task with id '99'."),
        ("4", "1", "Task 4 isn't one of your drafts."),
        ("2", "1", "Task 2 isn't a draft any more; the user accepted or edited it."),
        ("3", "3", "A draft can't move before itself."),
        ("3", "99", "No task with id '99'."),
        ("3", "4", "Task 4 isn't one of your drafts."),
        ("3", "5", "Task 5 isn't one of your drafts."),
        ("3", "2", "Task 2 isn't a draft any more; the user accepted or edited it."),
    ],
)
def test_moving_a_draft_is_refused_unless_both_are_the_roles_drafts(
    task_id: str, before: str, message: str
) -> None:
    board = proposals()
    tasks = board.tasks
    with pytest.raises(Refused, match=re.escape(message)):
        board.move_draft(task_id, before, "planner")
    assert board.tasks == tasks


def test_a_triggered_task_is_added_at_the_end_with_its_triggers_name_as_its_origin() -> None:
    board = TaskBoard()
    board.add(ONE)
    task_id = board.add_triggered(TWO, "look")
    state = board.get(task_id)
    assert (state.status, state.origin, state.task) == ("pending", "look", TWO)
    assert prompts(board) == ["one", "two"]


def test_a_draft_orbit_adds_for_a_trigger_has_its_name_as_its_origin() -> None:
    board = TaskBoard()
    draft = board.add_draft(FIX, None, "startup-fix")
    state = board.get(draft)
    assert (state.status, state.origin, state.proposed_by) == ("draft", "startup-fix", None)
