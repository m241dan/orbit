from datetime import UTC, datetime

from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.fix_chains import find_root_on_board
from orbit.agent.domain.reviews import CommitReview, Finding, ReviewGroup, ReviewJob
from orbit.protocol import BUGS_REVIEWER, TaskSpec, TaskState
from orbit.tracing import NoSpan
from tests.agent_fakes import FakeTree, board_of, lane_of, session_for

NOW = datetime(2026, 12, 30, tzinfo=UTC)
REVIEW_JOB = ReviewJob(commits=("c1",), round=0, kind=CommitReview(reviewed=("1",)))


def add_completed_fix(board: TaskBoard) -> tuple[str, str]:
    need = board.add(TaskSpec(prompt="Do it."))
    board.finish(need, "unverified", NOW)
    fix = board.add(TaskSpec(prompt="Fix it."), fixes=need)
    board.finish(fix, "completed", NOW)
    return need, fix


def removed_fix_of_a_fix() -> tuple[TaskBoard, TaskState, str, str]:
    board = TaskBoard()
    need = board.add(TaskSpec(prompt="Do it."))
    board.finish(need, "unverified", NOW)
    fix = board.add(TaskSpec(prompt="Fix it."), fixes=need)
    board.finish(fix, "unverified", NOW)
    again = board.add(TaskSpec(prompt="Fix it again."), fixes=fix)
    board.finish(again, "completed", NOW)
    removed = board.get(again)
    board.remove(again)
    return board, removed, fix, need


def test_a_completed_fix_removed_from_the_board_still_lists_itself_and_the_task_it_fixes() -> None:
    board = TaskBoard()
    need, fix = add_completed_fix(board)
    removed = board.get(fix)
    board.remove(fix)
    assert board.list_fixed(removed) == (fix, need)


def test_a_removed_fix_of_a_fix_lists_the_whole_chain_still_on_the_board() -> None:
    board, removed, fix, need = removed_fix_of_a_fix()
    assert board.list_fixed(removed) == (removed.id, fix, need)


def test_the_root_of_a_removed_fix_of_a_fix_is_the_root_still_on_the_board() -> None:
    board, removed, _, need = removed_fix_of_a_fix()
    assert find_root_on_board(removed, board.find).id == need


def test_a_chain_from_a_removed_task_through_a_cycle_back_to_it_ends_before_it_repeats() -> None:
    board = TaskBoard()
    first = board.add(TaskSpec(prompt="Do it."))
    second = board.add(TaskSpec(prompt="Fix it."), fixes=first)
    third = board.add(TaskSpec(prompt="Fix it again."), fixes=second)
    board.restore((*board.tasks[1:], board.get(first).model_copy(update={"fixes": third})), 3)
    start = board.get(first)
    board.remove(first)
    assert board.list_fixed(start) == (first, third, second)


def filed_group(need: str, fix: str) -> ReviewGroup:
    filed = Finding("F1", BUGS_REVIEWER, "Crash", "", "normal", outcome="filed", task=need)
    refiled = Finding("F2", BUGS_REVIEWER, "Hang", "", "normal", outcome="filed", task=fix)
    return ReviewGroup(REVIEW_JOB, lenses=("2",), ended=("2",), findings=(filed, refiled))


async def test_findings_filed_in_a_removed_fix_and_its_need_are_fixed_when_it_lands() -> None:
    session, _, _ = session_for(tree=FakeTree(), review=True)
    need, fix = add_completed_fix(board_of(session))
    removed = board_of(session).get(fix)
    board_of(session).remove(fix)
    lane = lane_of(session)
    lane._group_by_batch = {"batch-1": filed_group(need, fix)}
    await lane.landed(removed, "c2", NoSpan("landing"), (), "at_landing")
    group = lane._group_by_batch.get("batch-1")
    await session.close()
    assert group is not None and [f.outcome for f in group.findings] == ["fixed", "fixed"]
