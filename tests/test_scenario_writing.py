from collections.abc import Mapping

from orbit.agent.application.scenario_writing import ScenarioWriting
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.roles import Role
from orbit.agent.domain.scenario_writing import (
    NO_PLAN_RECORD,
    find_plan_records,
    word_writer_prompt,
)
from orbit.execution import ignore_awaited, ignore_change
from orbit.protocol import CODER, PLANNER, SCENARIO_ORIGIN, SCENARIO_WRITER, TaskSpec
from tests.agent_fakes import ROLES

SECRET = "zebra-quartz-marker"


def test_plan_records_the_prompts_name_are_found_once_each_in_order() -> None:
    prompts = [
        "Where\n- Plan: docs/plans/00113-feature-x.md (decision 2).",
        "See docs/plans/00113-bugfix-y.md and docs/plans/00113-feature-x.md again.",
    ]
    assert find_plan_records(prompts) == (
        "docs/plans/00113-feature-x.md",
        "docs/plans/00113-bugfix-y.md",
    )


def test_prompts_naming_no_plan_record_find_none() -> None:
    assert find_plan_records(["Fix docs/plans/index.md", "docs/plans/113-short.md"]) == ()


def test_the_writers_prompt_names_the_phase_its_plans_and_its_tasks_by_id_and_title() -> None:
    prompt = word_writer_prompt(
        2, [("4", "Add the flag"), ("5", "Document it")], ["docs/plans/00113-feature-x.md"]
    )
    assert prompt.startswith("Write the hidden scenarios of phase 2\n")
    assert "- docs/plans/00113-feature-x.md" in prompt
    assert "- 4: Add the flag\n- 5: Document it" in prompt
    assert "needs" in prompt
    assert NO_PLAN_RECORD not in prompt


def test_the_writers_prompt_with_no_plan_record_points_at_the_plans_index() -> None:
    prompt = word_writer_prompt(1, [("1", "Add the flag")], [])
    assert NO_PLAN_RECORD in prompt
    assert "docs/plans/index.md" in prompt


def with_writer(**fields: object) -> dict[str, Role]:
    return {**ROLES, SCENARIO_WRITER: ROLES[SCENARIO_WRITER].model_copy(update=fields)}


def phase_board() -> TaskBoard:
    board = TaskBoard()
    for title in ("Add the flag", "Document it"):
        prompt = f"{title}\n\nWhere: docs/plans/00113-feature-x.md\n{SECRET}"
        board.accept(board.add_draft(TaskSpec(prompt=prompt), PLANNER))
    board.add(TaskSpec(prompt="Later work", role=CODER))
    return board


async def queue(roles: Mapping[str, Role]) -> tuple[TaskBoard, list[str]]:
    board = phase_board()
    kicked: list[str] = []
    writing = ScenarioWriting(Tasks(board, ignore_awaited), lambda: roles, kicked.append)
    await writing.queue_phase(["1", "2"], 3)
    return board, kicked


async def test_a_queued_phase_adds_one_writer_task_at_the_end_and_kicks_its_role() -> None:
    board, kicked = await queue(ROLES)
    writer = board.tasks[-1]
    assert len(board.tasks) == 4
    assert (writer.task.role, writer.origin, writer.status) == (
        SCENARIO_WRITER,
        SCENARIO_ORIGIN,
        "pending",
    )
    assert writer.task.prompt.startswith("Write the hidden scenarios of phase 3\n")
    assert "- 1: Add the flag\n- 2: Document it" in writer.task.prompt
    assert "docs/plans/00113-feature-x.md" in writer.task.prompt
    assert SECRET not in writer.task.prompt
    assert writer.task.settings == ROLES[SCENARIO_WRITER].settings
    assert kicked == [SCENARIO_WRITER]


async def test_a_queued_phase_with_the_writer_disabled_queues_nothing() -> None:
    board, kicked = await queue(with_writer(enabled=False))
    assert [state.task.role for state in board.tasks] == [CODER, CODER, CODER]
    assert kicked == []


async def test_a_queued_phase_without_the_writers_role_queues_nothing() -> None:
    roles = {name: role for name, role in ROLES.items() if name != SCENARIO_WRITER}
    board, kicked = await queue(roles)
    assert len(board.tasks) == 3
    assert kicked == []


async def test_a_queued_phase_leaves_out_a_task_removed_meanwhile() -> None:
    board = phase_board()
    board.remove("2")
    writing = ScenarioWriting(Tasks(board, ignore_awaited), lambda: ROLES, ignore_change)
    await writing.queue_phase(["1", "2"], 1)
    prompt = board.tasks[-1].task.prompt
    assert "- 1: Add the flag" in prompt
    assert "Document it" not in prompt


async def test_only_the_writers_tasks_are_writing() -> None:
    board, _ = await queue(ROLES)
    writing = ScenarioWriting(Tasks(board, ignore_awaited), lambda: ROLES, ignore_change)
    assert [writing.is_writing(state.id) for state in board.tasks] == [False, False, False, True]
    assert not writing.is_writing("99")
