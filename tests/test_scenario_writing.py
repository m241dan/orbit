from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from orbit.agent.application.scenario_writing import NoWriter, ScenarioRepairs, ScenarioWriting
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.roles import Role
from orbit.agent.domain.scenario_writing import (
    NEEDS_REMINDER,
    NO_PLAN_RECORD,
    NO_SCENARIO_LINES,
    HeldPlan,
    approve_line,
    decide_listing,
    decide_repair,
    decide_undecided_lines,
    find_late_lines,
    find_phase_lines,
    find_plan_records,
    find_plan_texts,
    find_unmarked_lines,
    is_background_task,
    is_listing_line,
    word_disputed_repair,
    word_late_title,
    word_phase_title,
    word_repair_capped,
    word_scenario_repair,
    word_writer_prompt,
)
from orbit.agent.domain.scenarios import (
    Scenario,
    ScenarioRefused,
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
    Event,
    Notice,
    TaskSpec,
    TaskState,
    TaskStatus,
)
from orbit.tracing import AttributeKey, SpanEventName
from tests.agent_fakes import ROLES
from tests.telemetry_helpers import Traced

SECRET = "zebra-quartz-marker"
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
        writing="written",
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
    prompt = word_writer_prompt(
        word_phase_title(2), [("4", "Add the flag"), ("5", "Document it")], held()
    )
    assert prompt.startswith("Write the hidden scenarios of phase 2\n")
    assert "- 4: Add the flag\n- 5: Document it" in prompt
    assert NEEDS_REMINDER in prompt


def test_the_writers_prompt_carries_the_plans_requirements_and_lines() -> None:
    line = stored_line(3, ("4", "5"), "waiting")
    plan = held((RECORD,), (RECORD_PATH,), (line,))
    prompt = word_writer_prompt(word_phase_title(1), [("4", "Add the flag")], plan)
    assert f"The plan's requirements, as its record reads:\n\n{RECORD}" in prompt
    assert (
        "The plan's scenario lines:\n"
        "- S3: Case 3: Given case 3, When it runs, Then it passes. (needs 4, 5)"
    ) in prompt
    assert "Read the plan records" not in prompt
    assert NO_PLAN_RECORD not in prompt
    assert NO_SCENARIO_LINES not in prompt


def test_the_writers_prompt_names_the_record_only_when_no_text_is_held() -> None:
    prompt = word_writer_prompt(
        word_phase_title(2), [("4", "Add the flag")], held(paths=(RECORD_PATH,))
    )
    assert f"Read the plan records:\n- {RECORD_PATH}" in prompt
    assert NO_PLAN_RECORD not in prompt


def test_the_writers_prompt_with_nothing_held_points_at_the_plans_index_and_the_lines() -> None:
    prompt = word_writer_prompt(word_phase_title(1), [("1", "Add the flag")], held())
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


async def test_an_opening_phase_is_held_until_its_writers_task_is_on_the_board() -> None:
    board = phase_board()
    seen: list[tuple[frozenset[str], int]] = []

    async def publish(event: Event) -> None:
        seen.append((writing.opening, len(board.tasks)))

    writing = ScenarioWriting(Tasks(board, publish), lambda: ROLES, ignore_change, tuple)
    writing.open_phase(("1", "2"))
    held = writing.opening
    await writing.queue_phase(["1", "2"], 1)

    assert held == {"1", "2"}
    assert seen == [(frozenset(), 4)]


async def test_an_opening_phase_with_the_writer_disabled_is_let_go_as_it_would_queue() -> None:
    roles = with_writer(enabled=False)
    writing = ScenarioWriting(
        Tasks(phase_board(), ignore_awaited), lambda: roles, ignore_change, tuple
    )
    writing.open_phase(("1",))

    await writing.queue_phase(["1"], 1)

    assert writing.opening == frozenset()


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
        Tasks(board, ignore_awaited),
        lambda: ROLES,
        ignore_change,
        lambda: held_lines,
    )
    held_lines.extend((stored_line(1, ("2",), "waiting"), stored_line(2, ("9",), "waiting")))
    await writing.queue_phase(["1", "2"], 1)
    prompt = board.tasks[-1].task.prompt
    assert RECORD in prompt
    assert "- S1: Case 1: Given case 1" in prompt
    assert "S2" not in prompt
    assert SECRET not in prompt
    assert "Read the plan records" not in prompt


def stored_repair(write_attempts: int = 1, scenario_id: int = 3) -> StoredScenario:
    stored = stored_line(scenario_id, ("1",), "waiting")
    return replace(stored, scenario=replace(stored.scenario, write_attempts=write_attempts))


def writer_state(prompt: str, status: TaskStatus, role: str = SCENARIO_WRITER) -> TaskState:
    task = TaskSpec(prompt=prompt, role=role)
    return TaskState(id="9", task=task, status=status, origin=SCENARIO_ORIGIN)


def test_a_repair_prompt_names_the_scenario_and_its_line_but_never_its_files_or_output() -> None:
    prompt = word_scenario_repair(stored_repair())
    assert prompt == (
        "Repair hidden scenario S3: Case 3\n\n"
        "Its run couldn't start, so Orbit counts it as a harness error, not a failure of the"
        " code. Call read_scenario with id 3 for its files, command and last output, fix them,"
        " and call save_scenario again.\n\n"
        "Sentence: Given case 3, When it runs, Then it passes.\n\n"
        "Interface: orbit flag"
    )


@pytest.mark.parametrize(
    ("tasks", "write_attempts", "decided"),
    [
        ((), 1, "queue"),
        ((), 2, "queue"),
        ((), 3, "capped"),
        ((), 4, "capped"),
        ((writer_state("Repair hidden scenario S3: Case 3", "pending"),), 1, "going"),
        ((writer_state("Repair hidden scenario S3: Case 3", "running"),), 1, "going"),
        ((writer_state("Repair hidden scenario S3: Case 3", "completed"),), 1, "queue"),
        ((writer_state("Repair hidden scenario S3: Case 3", "pending", CODER),), 1, "queue"),
        ((writer_state("Repair hidden scenario S31: Case 31", "pending"),), 1, "queue"),
        ((writer_state("Write the hidden scenarios of phase 1", "pending"),), 1, "queue"),
    ],
    ids=[
        "first write",
        "second write",
        "third write",
        "past the cap",
        "a repair pending",
        "a repair running",
        "a repair done",
        "a coder's task so titled",
        "another scenario's repair",
        "a phase's writer",
    ],
)
def test_a_repair_is_queued_unless_one_is_going_or_the_writes_reached_three(
    tasks: tuple[TaskState, ...], write_attempts: int, decided: str
) -> None:
    assert decide_repair(stored_repair(write_attempts), tasks, "enabled") == decided


@pytest.mark.parametrize(
    ("tasks", "write_attempts", "decided"),
    [
        ((), 1, "no_writer"),
        ((writer_state("Repair hidden scenario S3: Case 3", "pending"),), 1, "no_writer"),
        ((), 3, "capped"),
    ],
    ids=["first write", "a repair pending", "past the cap"],
)
def test_a_repair_with_no_writer_available_is_left_unless_the_writes_reached_three(
    tasks: tuple[TaskState, ...], write_attempts: int, decided: str
) -> None:
    assert decide_repair(stored_repair(write_attempts), tasks, "missing") == decided


def test_a_capped_scenarios_notice_names_it_and_its_title() -> None:
    assert word_repair_capped(stored_repair(3)) == (
        "S3 couldn't run after 3 tries to write it, so Orbit has stopped repairing it: Case 3."
    )


def repairing(roles: Mapping[str, Role]) -> tuple[ScenarioRepairs, TaskBoard, list[Event]]:
    board = TaskBoard()
    published: list[Event] = []

    async def publish(event: Event) -> None:
        published.append(event)

    writing = ScenarioWriting(Tasks(board, ignore_awaited), lambda: roles, ignore_change, tuple)
    return ScenarioRepairs(writing, publish), board, published


async def test_a_repair_queues_one_writer_task_while_it_is_pending() -> None:
    repairs, board, _ = repairing(ROLES)

    await repairs.repair(stored_repair())
    await repairs.repair(stored_repair())

    [writer] = board.tasks
    assert (writer.task.role, writer.origin, writer.status) == (
        SCENARIO_WRITER,
        SCENARIO_ORIGIN,
        "pending",
    )
    assert writer.task.prompt == word_scenario_repair(stored_repair())


async def test_a_repair_with_the_writer_disabled_queues_nothing() -> None:
    repairs, board, published = repairing(with_writer(enabled=False))

    await repairs.repair(stored_repair())

    assert board.tasks == ()
    assert published == []


async def test_a_capped_repair_queues_nothing_and_tells_the_owner_once() -> None:
    repairs, board, published = repairing(ROLES)

    for _ in range(2):
        await repairs.repair(stored_repair(3))

    assert board.tasks == ()
    assert published == [Notice(message=word_repair_capped(stored_repair(3)))]


def test_a_disputed_repair_prompt_carries_the_arbiters_words_in_place_of_the_harness_error() -> (
    None
):
    prompt = word_disputed_repair(stored_repair(), "It reads the flag from the wrong place.")
    assert prompt == (
        "Repair hidden scenario S3: Case 3\n\n"
        "The arbiter found the scenario wrong: It reads the flag from the wrong place. Call"
        " read_scenario with id 3 for its files, command and last output, fix them, and call"
        " save_scenario again.\n\n"
        "Sentence: Given case 3, When it runs, Then it passes.\n\n"
        "Interface: orbit flag"
    )


class Disputing:
    """A change function disputing the scenario it's given, recording each id it changed."""

    def __init__(self, stored: StoredScenario) -> None:
        self.stored = stored
        self.changed: list[int] = []

    async def __call__(self, scenario_id: int) -> StoredScenario:
        self.changed.append(scenario_id)
        return replace(self.stored, scenario=replace(self.stored.scenario, status="disputed"))


def prompt_disputed(stored: StoredScenario) -> str:
    return word_disputed_repair(stored, f"It is {stored.scenario.status}.")


async def test_a_dispute_with_no_writer_is_noted_and_changes_nothing() -> None:
    repairs, board, published = repairing(with_writer(enabled=False))
    disputing = Disputing(stored_repair())
    traced = Traced()

    with traced.telemetry.span("disputing"):
        sent = await repairs.dispute_and_send(stored_repair(), disputing, prompt_disputed)

    assert sent == NoWriter(3)
    assert (disputing.changed, board.tasks, published) == ([], (), [])
    [span] = traced.spans("disputing")
    assert [event.name for event in span.events] == [SpanEventName.SCENARIO_UNREPAIRED]
    assert dict(span.events[0].attributes or {}) == {AttributeKey.SCENARIO_ID: 3}


async def test_a_dispute_with_a_writer_disputes_and_queues_one_repair_with_the_callers_prompt() -> (
    None
):
    repairs, board, _ = repairing(ROLES)
    disputing = Disputing(stored_repair())

    sent = await repairs.dispute_and_send(stored_repair(), disputing, prompt_disputed)
    await repairs.dispute_and_send(stored_repair(), disputing, prompt_disputed)

    assert isinstance(sent, StoredScenario)
    assert sent.scenario.status == "disputed"
    assert disputing.changed == [3, 3]
    [writer] = board.tasks
    assert (writer.task.role, writer.origin) == (SCENARIO_WRITER, SCENARIO_ORIGIN)
    assert writer.task.prompt == word_disputed_repair(sent, "It is disputed.")


async def test_a_dispute_the_change_refuses_returns_its_answer_and_queues_nothing() -> None:
    repairs, board, _ = repairing(ROLES)

    async def refuse(scenario_id: int) -> str:
        return f"S{scenario_id} is stale."

    sent = await repairs.dispute_and_send(stored_repair(), refuse, prompt_disputed)

    assert sent == "S3 is stale."
    assert board.tasks == ()


async def test_a_capped_dispute_queues_nothing_and_tells_the_owner_once() -> None:
    repairs, board, published = repairing(ROLES)

    await repairs.dispute_and_send(stored_repair(3), Disputing(stored_repair(3)), prompt_disputed)
    await repairs.repair(stored_repair(3))

    assert board.tasks == ()
    assert published == [Notice(message=word_repair_capped(stored_repair(3)))]


def late_line(scenario_id: int = 32, **fields: object) -> StoredScenario:
    stored = stored_line(scenario_id, ("1",), "waiting")
    scenario = replace(stored.scenario, approval="approved", writing="unwritten")
    return StoredScenario(scenario_id, replace(scenario, **fields))  # type: ignore[arg-type]


def need(status: TaskStatus) -> TaskState:
    return TaskState(id="1", task=TaskSpec(prompt="Add the flag", role=CODER), status=status)


def writer_listing(prompt: str, status: TaskStatus) -> TaskState:
    task = TaskSpec(prompt=prompt, role=SCENARIO_WRITER)
    return TaskState(id="2", task=task, status=status, origin=SCENARIO_ORIGIN)


PHASE_PROMPT = word_writer_prompt(
    word_phase_title(4), [("1", "Add the flag")], held(lines=(late_line(),))
)


@pytest.mark.parametrize(
    ("line", "tasks", "late"),
    [
        (late_line(listing="late"), (), True),
        (late_line(), (need("running"),), False),
        (late_line(listing="late", approval="draft"), (), False),
        (late_line(listing="late", status="retired"), (), False),
        (late_line(listing="late", writing="written"), (), False),
        (late_line(listing="late", write_attempts=1), (), False),
        (late_line(listing="listed"), (need("running"),), False),
        (late_line(listing="late"), (writer_listing(PHASE_PROMPT, "pending"),), False),
        (late_line(listing="late"), (writer_listing(PHASE_PROMPT, "completed"),), False),
        (late_line(320, listing="late"), (writer_listing(PHASE_PROMPT, "pending"),), True),
    ],
    ids=[
        "found late as approved",
        "never found late, its need since queued",
        "unapproved",
        "retired",
        "written",
        "a write tried",
        "marked listed with no writer left",
        "a pending writer lists it",
        "a finished writer listed it",
        "a writer lists another line",
    ],
)
def test_a_line_is_late_when_found_late_as_approved_unwritten_and_no_writer_has_it(
    line: StoredScenario, tasks: tuple[TaskState, ...], late: bool
) -> None:
    assert find_late_lines((line,), tasks) == ((line,) if late else ())


@pytest.mark.parametrize(
    ("line", "tasks", "opening", "listing"),
    [
        (late_line(), (need("running"),), (), "late"),
        (late_line(), (need("completed"),), (), "late"),
        (late_line(), (), (), "on_time"),
        (late_line(), (need("draft"),), (), "on_time"),
        (late_line(), (need("running"),), ("1",), "on_time"),
        (late_line(), (need("running"),), ("7",), "late"),
        (late_line(writing="written"), (need("running"),), (), "on_time"),
        (late_line(), (need("running"), writer_listing(PHASE_PROMPT, "pending")), (), "on_time"),
        (late_line(listing="listed"), (need("running"),), (), "listed"),
        (late_line(listing="late"), (need("draft"),), (), "on_time"),
    ],
    ids=[
        "its need running",
        "its need landed",
        "a need not on the board",
        "a need still a draft",
        "a need of the phase opening",
        "another phase opening",
        "written",
        "a writer lists it",
        "marked listed",
        "found late before, its need a draft now",
    ],
)
def test_a_line_is_found_late_as_approved_only_when_its_needs_were_already_queued(
    line: StoredScenario, tasks: tuple[TaskState, ...], opening: tuple[str, ...], listing: str
) -> None:
    assert decide_listing(line, tasks, opening) == listing


def test_approving_a_draft_line_whose_needs_are_queued_marks_it_late() -> None:
    approved = approve_line(late_line(approval="draft"), (need("running"),), ())

    assert isinstance(approved, StoredScenario)
    assert (approved.scenario.approval, approved.scenario.listing) == ("approved", "late")


def test_approving_a_draft_line_whose_need_is_a_draft_marks_it_on_time() -> None:
    approved = approve_line(late_line(approval="draft"), (need("draft"),), ())

    assert isinstance(approved, StoredScenario)
    assert approved.scenario.listing == "on_time"


def test_only_approved_lines_still_unlisted_are_decided_again() -> None:
    lines = (
        late_line(32),
        late_line(33, writing="written"),
        late_line(34, approval="draft"),
        late_line(35, listing="on_time"),
        late_line(36, listing="late"),
        late_line(37, listing="listed"),
    )

    decided = decide_undecided_lines(lines, (need("running"),), ())

    assert [(stored.id, stored.scenario.listing) for stored in decided] == [
        (32, "late"),
        (33, "on_time"),
    ]


def test_an_undecided_line_is_decided_against_the_board_and_the_phase_opening() -> None:
    lines = (late_line(32), late_line(320))
    tasks = (need("running"), writer_listing(PHASE_PROMPT, "completed"))

    opened = decide_undecided_lines(lines, tasks, ("1",))
    decided = decide_undecided_lines(lines, tasks, ())

    assert [stored.scenario.listing for stored in opened] == ["on_time", "on_time"]
    assert [stored.scenario.listing for stored in decided] == ["on_time", "late"]


def test_approving_an_approved_line_leaves_it_as_it_is() -> None:
    line = late_line()

    assert approve_line(line, (need("running"),), ()) is line


def test_approving_a_retired_line_is_refused() -> None:
    refused = approve_line(late_line(approval="draft", status="retired"), (need("running"),), ())

    assert isinstance(refused, ScenarioRefused)


def test_only_a_writers_task_listing_the_lines_name_carries_it() -> None:
    coder = TaskState(id="3", task=TaskSpec(prompt=PHASE_PROMPT, role=CODER), status="pending")
    named = writer_listing("Mentions S32 in passing", "pending")
    assert [is_listing_line(state, 32) for state in (coder, named)] == [False, False]
    assert is_listing_line(writer_listing(PHASE_PROMPT, "cancelled"), 32)


def test_unmarked_lines_are_those_a_writers_task_lists_not_yet_marked_listed() -> None:
    listed, late = late_line(32), late_line(32, listing="late")
    marked, unlisted = late_line(32, listing="listed"), late_line(320)
    tasks = (need("running"), writer_listing(PHASE_PROMPT, "cancelled"))

    assert find_unmarked_lines((listed, late, marked, unlisted), tasks) == (listed, late)


def test_late_lines_are_titled_by_their_names() -> None:
    assert word_late_title((late_line(32), late_line(33))) == "Write hidden scenarios S32, S33"


def late_board() -> TaskBoard:
    board = TaskBoard()
    task_id = board.add(TaskSpec(prompt=f"Add the flag\n\n{SECRET}", role=CODER))
    board.set_status(task_id, "running", AT)
    return board


async def test_late_lines_queue_one_writer_task_naming_them_and_their_needs() -> None:
    board = late_board()
    kicked: list[str] = []
    lines = (
        late_line(32, listing="late"),
        late_line(33, approval="draft", listing="late"),
        late_line(34),
        stored_line(5, ("1",), "waiting"),
    )
    writing = ScenarioWriting(
        Tasks(board, ignore_awaited), lambda: ROLES, kicked.append, lambda: lines
    )

    await writing.queue_late_lines()
    await writing.queue_late_lines()

    writer = board.tasks[-1]
    assert len(board.tasks) == 2
    assert (writer.task.role, writer.origin, writer.status) == (
        SCENARIO_WRITER,
        SCENARIO_ORIGIN,
        "pending",
    )
    prompt = writer.task.prompt
    assert prompt.startswith("Write hidden scenarios S32\n")
    assert "- S32: Case 32: Given case 32" in prompt
    assert "- 1: Add the flag" in prompt
    assert ("S33" in prompt, "S34" in prompt, "S5" in prompt) == (False, False, False)
    assert SECRET not in prompt
    assert kicked == [SCENARIO_WRITER]
    assert writer.scenarios == (32,)


async def test_late_lines_with_the_writer_disabled_queue_nothing() -> None:
    board = late_board()
    roles = with_writer(enabled=False)
    writing = ScenarioWriting(
        Tasks(board, ignore_awaited),
        lambda: roles,
        ignore_change,
        lambda: (late_line(listing="late"),),
    )

    await writing.queue_late_lines()

    assert len(board.tasks) == 1


async def test_no_late_lines_queue_nothing() -> None:
    board = late_board()
    writing = ScenarioWriting(Tasks(board, ignore_awaited), lambda: ROLES, ignore_change, tuple)

    await writing.queue_late_lines()

    assert len(board.tasks) == 1


async def test_a_queued_phase_lists_its_lines_approved_or_not_under_the_same_prompt() -> None:
    board = phase_board()
    lines = (late_line(32, approval="draft", needs=("2",)), late_line(33, needs=("1",)))
    writing = ScenarioWriting(
        Tasks(board, ignore_awaited), lambda: ROLES, ignore_change, lambda: lines
    )

    await writing.queue_phase(["1", "2"], 3)

    plan = held(paths=("docs/plans/00113-feature-x.md",), lines=lines)
    tasks = [("1", "Add the flag"), ("2", "Document it")]
    assert board.tasks[-1].task.prompt == word_writer_prompt(word_phase_title(3), tasks, plan)
    assert board.tasks[-1].scenarios == (32, 33)


async def test_a_queued_phase_with_no_lines_links_its_writer_to_none() -> None:
    board, _ = await queue(ROLES)
    assert board.tasks[-1].scenarios == ()


def linked(prompt: str, scenarios: tuple[int, ...], status: TaskStatus = "pending") -> TaskState:
    return writer_listing(prompt, status).model_copy(update={"scenarios": scenarios})


REPAIR_PROMPT = "Repair hidden scenario S3: Case 3"


@pytest.mark.parametrize(
    ("state", "listing"),
    [
        (linked("Write the hidden scenarios of phase 4", (32,)), True),
        (linked(PHASE_PROMPT, (7,)), False),
        (linked("Start a hidden scenario from finding F2: x", (32, 40)), True),
        (linked("Repair hidden scenario S32: Case 32", (32,)), False),
        (writer_listing(PHASE_PROMPT, "pending"), True),
    ],
    ids=[
        "linked to it",
        "listing it in its prompt but linked to another",
        "a proof's writer that proposed it",
        "its repair",
        "saved before links, by its prompt",
    ],
)
def test_a_writer_lists_the_lines_it_is_linked_to_or_its_prompt_lists_when_unlinked(
    state: TaskState, listing: bool
) -> None:
    assert is_listing_line(state, 32) is listing


@pytest.mark.parametrize(
    ("state", "decided"),
    [
        (linked(REPAIR_PROMPT, (3,)), "going"),
        (linked(REPAIR_PROMPT, (4,)), "queue"),
        (linked("Repair hidden scenario S9: Case 9", (3,)), "going"),
        (linked(REPAIR_PROMPT, (3,), "completed"), "queue"),
        (linked("Write the hidden scenarios of phase 1", (3,)), "queue"),
        (linked("Write hidden scenarios S3", (3,)), "queue"),
    ],
    ids=[
        "a repair linked to it",
        "titled for it but linked to another",
        "linked whatever the title's scenario",
        "linked but done",
        "a phase's writer linked to it",
        "a late lines' writer linked to it",
    ],
)
def test_a_repair_is_going_for_the_scenario_it_is_linked_to(state: TaskState, decided: str) -> None:
    assert decide_repair(stored_repair(), (state,), "enabled") == decided


async def test_a_queued_repair_is_linked_to_its_scenario() -> None:
    repairs, board, _ = repairing(ROLES)

    await repairs.repair(stored_repair(scenario_id=5))

    [writer] = board.tasks
    assert writer.scenarios == (5,)
