from datetime import UTC, datetime

from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.scenario_writing import (
    approve_line,
    decide_listing,
    find_late_lines,
    find_unmarked_lines,
    word_proof_scenario,
)
from orbit.agent.domain.scenarios import Scenario, StoredScenario
from orbit.protocol import PLANNER_SCENARIO_AUTHOR, SCENARIO_WRITER, TaskSpec, TaskState

AT = datetime(2026, 12, 30, 11, 0, tzinfo=UTC)
SCENARIO_ID = 7


def build_board_with_errored_proof_writer() -> tuple[TaskBoard, str]:
    board = TaskBoard()
    fix_id = board.add(TaskSpec(prompt="Fix finding F1", role="coder"))
    board.set_status(fix_id, "running", AT)
    prompt = word_proof_scenario("F1", "Lost row", "The row is lost.", ("spec/x.py",), fix_id)
    writer_id = board.add(TaskSpec(prompt=prompt, role=SCENARIO_WRITER))
    board.set_status(writer_id, "running", AT)
    board.link_scenario(writer_id, SCENARIO_ID)
    board.set_status(writer_id, "error", AT)
    return board, fix_id


def build_proposed_line(fix_id: str) -> StoredScenario:
    scenario = Scenario(
        session_id="session-1",
        title="Lost row",
        sentence="Given a row, When it's saved, Then it's kept.",
        interface="orbit flag",
        needs=(fix_id,),
        author=PLANNER_SCENARIO_AUTHOR,
        at=AT,
        status="waiting",
        approval="draft",
        writing="unwritten",
    )
    return StoredScenario(SCENARIO_ID, scenario)


def test_a_line_proposed_by_a_writer_that_errored_before_saving_is_late_once_approved() -> None:
    board, fix_id = build_board_with_errored_proof_writer()
    tasks: tuple[TaskState, ...] = board.tasks
    approved = approve_line(build_proposed_line(fix_id), tasks, ())

    assert isinstance(approved, StoredScenario)
    assert decide_listing(approved, tasks, ()) == "late"
    assert approved.scenario.listing == "late"
    assert find_late_lines((approved,), tasks) == (approved,)
    assert find_unmarked_lines((approved,), tasks) == ()
