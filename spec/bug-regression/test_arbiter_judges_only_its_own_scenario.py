import asyncio
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.run_mounts import RunPlace
from orbit.agent.application.scenario_judging import JudgingParts, ScenarioJudging
from orbit.agent.application.scenario_writing import ScenarioRepairs, ScenarioWriting
from orbit.agent.application.scenarios import Scenarios
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.scenarios import ScenarioFiles, StoredScenario, approve_scenario
from orbit.agent.domain.trees import NotTaken
from orbit.execution import ignore_awaited, ignore_change
from orbit.protocol import ARBITER, SCENARIO_FIX_ORIGIN, Event, TaskSpec, TurnEndReason
from tests.agent_fakes import ROLES, Call, FakeStore, build_desk
from tests.scenario_helpers import SCENARIO

COPY = "/state/checkouts/ws/copy-1"
WRITTEN = ScenarioFiles({"test_login.py": "def test_login():\n    assert True\n"}, ("pytest",))
WORDS = "A login with an expired token is let in; it should be refused."


async def add_approved(scenarios: Scenarios) -> StoredScenario:
    added = await scenarios.add(SCENARIO)
    assert isinstance(added, StoredScenario)
    await scenarios.save_files(added.id, WRITTEN)
    await scenarios.change(added.id, approve_scenario)
    return added


async def judge_other_scenario(verdict: str) -> tuple[tuple[str, bool], TaskBoard, Scenarios, int]:
    replies: list[tuple[str, bool]] = []

    async def publish(event: Event) -> None:
        return None

    store = FakeStore()
    scenarios = Scenarios(store, publish)
    await scenarios.open(SCENARIO.session_id)
    await add_approved(scenarios)
    other = await add_approved(scenarios)
    arguments: dict[str, Any] = {"scenario": other.id, "verdict": verdict, "words": WORDS}

    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        reply = await call("judge_scenario", **arguments)
        replies.append((reply.text, reply.is_error))
        return "completed"

    board = TaskBoard()
    tasks = Tasks(board, publish)
    task_id = board.add(TaskSpec(prompt="Judge hidden scenario S1: x", role=ARBITER))
    writing = ScenarioWriting(tasks, lambda: ROLES, ignore_change, lambda: scenarios.stored)
    judging = ScenarioJudging(
        JudgingParts(
            tasks,
            scenarios,
            lambda: ROLES,
            ignore_change,
            ScenarioRepairs(writing, ignore_awaited),
            publish,
            lambda: 3,
        )
    )
    desk, _ = build_desk(publish, script)
    desk.judge_scenario = judging.judge
    run = AgentRun(task_id, tasks, None, desk)
    await asyncio.wait_for(run.run(NotTaken(), COPY, place=RunPlace(COPY, COPY, ())), 5)
    return replies[0], board, scenarios, other.id


async def test_an_arbiter_for_s1_disputing_s2_is_refused_and_leaves_s2_approved() -> None:
    reply, _, scenarios, other_id = await judge_other_scenario("scenario")

    stored = scenarios.find(other_id)
    assert stored is not None
    assert (reply[1], stored.scenario.approval, stored.scenario.status) == (
        True,
        "approved",
        "waiting",
    )


async def test_an_arbiter_for_s1_judging_s2s_code_wrong_queues_no_fix() -> None:
    reply, board, scenarios, other_id = await judge_other_scenario("code")

    stored = scenarios.find(other_id)
    fixes = [state for state in board.tasks if state.origin == SCENARIO_FIX_ORIGIN]
    assert stored is not None
    assert (reply[1], len(fixes), stored.scenario.fix_attempts) == (True, 0, 0)
