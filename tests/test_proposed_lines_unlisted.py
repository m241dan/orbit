import asyncio
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.scenario_writing import (
    HeldPlan,
    approve_line,
    decide_repair,
    decide_undecided_lines,
    find_late_lines,
    find_unmarked_lines,
    is_listing_line,
    word_late_title,
    word_proof_scenario,
    word_writer_prompt,
)
from orbit.agent.domain.scenarios import Scenario, StoredScenario
from orbit.protocol import (
    CODER,
    PLANNER_SCENARIO_AUTHOR,
    SCENARIO_ORIGIN,
    SCENARIO_WRITER,
    AddTask,
    ApproveScenarios,
    RunTasks,
    TaskSpec,
    TaskState,
    TaskStatus,
    TurnEndReason,
)
from tests.agent_fakes import Call, board_of, events_until, idle, send, session_for
from tests.waiting import eventually

AT = datetime(2026, 12, 30, 11, 0, tzinfo=UTC)


def build_line(scenario_id: int, **fields: object) -> StoredScenario:
    scenario = Scenario(
        session_id="session-1",
        title=f"Case {scenario_id}",
        sentence=f"Given case {scenario_id}, When it runs, Then it passes.",
        interface="orbit flag",
        needs=("1",),
        author=PLANNER_SCENARIO_AUTHOR,
        at=AT,
        status="waiting",
        approval="approved",
        writing="unwritten",
    )
    return StoredScenario(scenario_id, replace(scenario, **fields))  # type: ignore[arg-type]


NEED = TaskState(id="1", task=TaskSpec(prompt="Add the flag", role=CODER), status="running")
LATE_PROMPT = word_writer_prompt(
    word_late_title((build_line(51),)),
    [("1", "Add the flag")],
    HeldPlan((), (), (build_line(51),)),
)
PROOF_PROMPT = word_proof_scenario("F1", "Lost row", "The row is lost.", ("spec/x.py",), "1")


def build_writer(prompt: str, scenarios: tuple[int, ...], status: TaskStatus) -> TaskState:
    task = TaskSpec(prompt=prompt, role=SCENARIO_WRITER)
    return TaskState(id="2", task=task, status=status, origin=SCENARIO_ORIGIN, scenarios=scenarios)


@pytest.mark.parametrize(
    "prompt", [PROOF_PROMPT, LATE_PROMPT], ids=["a proof's writer", "a late lines' writer"]
)
@pytest.mark.parametrize("status", ["error", "cancelled"])
def test_a_line_a_writer_proposed_and_never_saved_is_late_once_approved(
    prompt: str, status: TaskStatus
) -> None:
    tasks = (NEED, build_writer(prompt, (51, 58), status))

    approved = approve_line(build_line(58, approval="draft"), tasks, ())

    assert isinstance(approved, StoredScenario)
    assert approved.scenario.listing == "late"
    assert find_late_lines((approved,), tasks) == (approved,)
    assert find_unmarked_lines((approved,), tasks) == ()
    assert not is_listing_line(tasks[1], 58)


def test_a_proposed_line_approved_before_upgrade_is_decided_late() -> None:
    tasks = (NEED, build_writer(LATE_PROMPT, (51, 58), "cancelled"))

    [decided] = decide_undecided_lines((build_line(58),), tasks, ())

    assert decided.scenario.listing == "late"


@pytest.mark.parametrize("status", ["pending", "running", "completed", "error", "cancelled"])
def test_a_line_a_writer_was_queued_with_stays_listed_by_it_in_every_status(
    status: TaskStatus,
) -> None:
    line = build_line(51, listing="late")
    tasks = (NEED, build_writer(LATE_PROMPT, (51, 58), status))

    assert find_late_lines((line,), tasks) == ()
    assert find_unmarked_lines((line,), tasks) == (line,)


def test_a_repair_that_proposed_a_scenario_is_not_that_scenarios_repair() -> None:
    repair = build_writer("Repair hidden scenario S4: Case 4", (4, 3), "running")
    stored = build_line(3, write_attempts=1, writing="written")

    assert decide_repair(stored, (repair,), "enabled") == "queue"


class Gate:
    """An agent's run that fetches its task, sets ``started``, and claims it done once let."""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.gate = asyncio.Event()

    async def play(self, call: Call) -> TurnEndReason:
        await call("get_task")
        self.started.set()
        await self.gate.wait()
        await call("complete_task", summary="done")
        return "completed"

    async def until_started(self) -> None:
        await asyncio.wait_for(self.started.wait(), 5)


async def proposes_then_errors(call: Call) -> TurnEndReason:
    await call("get_task")
    await call(
        "propose_scenario",
        title="Fast skips",
        sentence="Given --fast, When it runs, Then the slow pass is skipped.",
        needs=["1"],
        interface="orbit run --fast",
        without="the slow pass still runs under --fast",
    )
    return "error"


def list_writers(session: WorkspaceHost) -> list[TaskState]:
    return [state for state in board_of(session).tasks if state.task.role == SCENARIO_WRITER]


async def add_and_run(session: WorkspaceHost, task: TaskSpec) -> None:
    await send(session, AddTask(task=task))
    await send(session, RunTasks())


async def test_a_line_a_writer_proposed_before_erroring_gets_a_late_writer_once_approved() -> None:
    coder, late = Gate(), Gate()
    session, _, launcher = session_for(coder.play)
    launcher.writers = [proposes_then_errors, late.play]
    await add_and_run(session, TaskSpec(prompt="Add the flag", role=CODER))
    await coder.until_started()
    await add_and_run(session, TaskSpec(prompt=PROOF_PROMPT, role=SCENARIO_WRITER))
    await eventually(lambda: [state.status for state in list_writers(session)] == ["error"])
    await send(session, ApproveScenarios(scenario_ids=(1,)))
    await late.until_started()
    proof_writer, late_writer = list_writers(session)
    assert proof_writer.scenarios == (1,)
    assert late_writer.task.prompt.startswith("Write hidden scenarios S1\n")
    assert late_writer.scenarios == (1,)
    coder.gate.set()
    late.gate.set()
    await events_until(session, idle())
    await session.close()
