from collections.abc import Mapping
from datetime import UTC, datetime

import pytest

from orbit.agent.application.scenario_writing import ScenarioWriting
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.roles import Role
from orbit.agent.domain.scenario_writing import (
    NEEDS_REMINDER,
    NO_PLAN_RECORD,
    NO_SCENARIO_LINES,
    HeldPlan,
    find_phase_lines,
    find_plan_records,
    find_plan_texts,
    is_background_task,
    word_writer_prompt,
)
from orbit.agent.domain.scenarios import (
    Scenario,
    ScenarioStatus,
    StoredScenario,
)
from orbit.execution import ignore_awaited, ignore_change
from orbit.protocol import (
    CODER,
    PLANNER,
    PLANNER_SCENARIO_AUTHOR,
    REVIEWER,
    SCENARIO_ORIGIN,
    SCENARIO_WRITER,
    TaskSpec,
    TaskState,
)
from tests.agent_fakes import ROLES

SECRET = "zebra-quartz-marker"
FILE_MARKER = "file-marker-9d2a"
AT = datetime(2026, 12, 28, 9, 30, tzinfo=UTC)
RECORD_PATH = "docs/plans/00113-feature-x.md"
RECORD = (
    "---\ntype: plan\ntitle: Fast flag requirements\nstatus: in-progress\ndate: 2026-12-28\n---"
    "\n\n# Fast flag requirements\n\n1. The fast flag skips the slow pass."
)


@pytest.mark.parametrize(
    ("role", "background"),
    [(SCENARIO_WRITER, True), (CODER, False), (PLANNER, False), (REVIEWER, False)],
)
def test_only_a_scenario_writers_task_is_background_work(role: str, background: bool) -> None:
    task = TaskState(id="1", task=TaskSpec(prompt="Write.", role=role), status="running")

    assert is_background_task(task) is background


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


def stored_line(scenario_id: int, needs: tuple[str, ...], status: ScenarioStatus) -> StoredScenario:
    scenario = Scenario(
        session_id="session-1",
        title=f"Case {scenario_id}",
        sentence=f"Given case {scenario_id}, When it runs, Then it passes.",
        interface="orbit flag",
        needs=needs,
        author=PLANNER_SCENARIO_AUTHOR,
        at=AT,
        status=status,
        files={".orbit-hidden/test_case.py": FILE_MARKER},
        command=("pytest", ".orbit-hidden"),
    )
    return StoredScenario(scenario_id, scenario)


def held(
    records: tuple[str, ...] = (),
    paths: tuple[str, ...] = (),
    lines: tuple[StoredScenario, ...] = (),
) -> HeldPlan:
    return HeldPlan(records, paths, lines)


def test_a_record_tasks_prompt_carries_the_records_text_from_its_front_matter() -> None:
    prompt = f"Write the plan's record\n\n{RECORD_PATH}:\n\n{RECORD}\n"
    assert find_plan_texts([prompt, "Where\n- Plan: docs/plans/00113-feature-x.md"]) == (RECORD,)


def test_front_matter_of_another_type_or_none_carries_no_record() -> None:
    concept = "---\ntype: concept\ntitle: Flags\n---\n\n# Flags"
    rule = "Change\n---\nnot front matter\n---\ntype: plan is a phrase"
    assert find_plan_texts([concept, rule, "Add the flag"]) == ()


def test_a_record_carried_twice_is_found_once() -> None:
    assert find_plan_texts([RECORD, f"Again:\n{RECORD}"]) == (RECORD,)


def test_the_phases_lines_are_those_naming_one_of_its_tasks_and_not_retired() -> None:
    lines = (
        stored_line(1, ("1",), "waiting"),
        stored_line(2, ("7",), "waiting"),
        stored_line(3, ("7", "2"), "failing"),
        stored_line(4, ("2",), "retired"),
    )
    assert [stored.id for stored in find_phase_lines(lines, {"1", "2"})] == [1, 3]


def test_the_writers_prompt_names_the_phase_and_its_tasks_by_id_and_title() -> None:
    prompt = word_writer_prompt(2, [("4", "Add the flag"), ("5", "Document it")], held())
    assert prompt.startswith("Write the hidden scenarios of phase 2\n")
    assert "- 4: Add the flag\n- 5: Document it" in prompt
    assert NEEDS_REMINDER in prompt


def test_the_writers_prompt_carries_the_plans_requirements_and_lines() -> None:
    line = stored_line(3, ("4", "5"), "waiting")
    plan = held((RECORD,), (RECORD_PATH,), (line,))
    prompt = word_writer_prompt(1, [("4", "Add the flag")], plan)
    assert f"The plan's requirements, as its record reads:\n\n{RECORD}" in prompt
    assert (
        "The plan's scenario lines:\n"
        "- S3: Case 3: Given case 3, When it runs, Then it passes. (needs 4, 5)"
    ) in prompt
    assert "Read the plan records" not in prompt
    assert NO_PLAN_RECORD not in prompt
    assert NO_SCENARIO_LINES not in prompt
    assert FILE_MARKER not in prompt


def test_the_writers_prompt_names_the_record_only_when_no_text_is_held() -> None:
    prompt = word_writer_prompt(2, [("4", "Add the flag")], held(paths=(RECORD_PATH,)))
    assert f"Read the plan records:\n- {RECORD_PATH}" in prompt
    assert NO_PLAN_RECORD not in prompt


def test_the_writers_prompt_with_nothing_held_points_at_the_plans_index_and_the_lines() -> None:
    prompt = word_writer_prompt(1, [("1", "Add the flag")], held())
    assert NO_PLAN_RECORD in prompt
    assert NO_SCENARIO_LINES in prompt
    assert "requirements" not in prompt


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
    writing = ScenarioWriting(Tasks(board, ignore_awaited), lambda: roles, kicked.append, tuple)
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
    writing = ScenarioWriting(Tasks(board, ignore_awaited), lambda: ROLES, ignore_change, tuple)
    await writing.queue_phase(["1", "2"], 1)
    prompt = board.tasks[-1].task.prompt
    assert "- 1: Add the flag" in prompt
    assert "Document it" not in prompt


async def test_only_the_writers_tasks_are_writing() -> None:
    board, _ = await queue(ROLES)
    writing = ScenarioWriting(Tasks(board, ignore_awaited), lambda: ROLES, ignore_change, tuple)
    assert [writing.is_writing(state.id) for state in board.tasks] == [False, False, False, True]
    assert not writing.is_writing("99")


async def test_a_first_phase_writer_gets_the_unlanded_records_text_and_the_lines_held() -> None:
    board = TaskBoard()
    record_task = f"Write the plan's record\n\n{RECORD_PATH}:\n\n{RECORD}"
    coder_task = f"Add the flag\n\nWhere: Plan: {RECORD_PATH}\n{SECRET}"
    for prompt in (record_task, coder_task):
        board.accept(board.add_draft(TaskSpec(prompt=prompt), PLANNER))
    held_lines: list[StoredScenario] = []
    writing = ScenarioWriting(
        Tasks(board, ignore_awaited), lambda: ROLES, ignore_change, lambda: held_lines
    )
    held_lines.extend((stored_line(1, ("2",), "waiting"), stored_line(2, ("9",), "waiting")))
    await writing.queue_phase(["1", "2"], 1)
    prompt = board.tasks[-1].task.prompt
    assert RECORD in prompt
    assert "- S1: Case 1: Given case 1" in prompt
    assert "S2" not in prompt
    assert SECRET not in prompt
    assert FILE_MARKER not in prompt
    assert "Read the plan records" not in prompt
