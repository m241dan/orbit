import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.outcomes import Outcome
from orbit.agent.application.ports import Reply
from orbit.agent.application.run_mounts import RunPlace
from orbit.agent.application.scenario_judging import JudgingParts, ScenarioJudging
from orbit.agent.application.scenario_writing import ScenarioRepairs, ScenarioWriting
from orbit.agent.application.scenarios import Scenarios
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.scenario_judging import QUOTED, ScenarioJudgement
from orbit.agent.domain.scenarios import ScenarioFiles, StoredScenario, approve_scenario
from orbit.agent.domain.trees import NotTaken
from orbit.execution import ignore_awaited, ignore_change
from orbit.protocol import (
    ARBITER,
    CODER,
    SCENARIO_FIX_ORIGIN,
    Event,
    TaskSpec,
    TurnEndReason,
)
from tests.agent_fakes import ROLES, Call, FakeStore, build_desk
from tests.scenario_helpers import SCENARIO

COPY = "/state/checkouts/ws/copy-1"
FILE_LINE = "assert login(expired_token) is refused_marker_77"
WRITTEN = ScenarioFiles({"test_login.py": f"def test_login():\n    {FILE_LINE}\n"}, ("pytest",))
WORDS = "A login with an expired token is let in; it should be refused."


@dataclass(frozen=True)
class Judged:
    replies: list[tuple[str, bool]]
    outcome: Outcome
    board: TaskBoard
    stored: StoredScenario | None


async def run_arbiter(
    calls: Sequence[tuple[str, dict[str, Any]]], wired: bool = True, breaks_first: bool = False
) -> Judged:
    replies: list[tuple[str, bool]] = []
    published: list[Event] = []

    async def publish(event: Event) -> None:
        published.append(event)

    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        for tool, arguments in calls:
            reply = await call(tool, **arguments)
            replies.append((reply.text, reply.is_error))
        return "completed"

    store = FakeStore()
    scenarios = Scenarios(store, publish)
    await scenarios.open(SCENARIO.session_id)
    added = await scenarios.add(SCENARIO)
    assert isinstance(added, StoredScenario)
    await scenarios.save_files(added.id, WRITTEN)
    await scenarios.change(added.id, approve_scenario)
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
    breaking = [breaks_first]

    async def judge(judgement: ScenarioJudgement) -> Reply:
        if breaking.pop() if breaking else False:
            raise RuntimeError("the store fell over")
        return await judging.judge(judgement)

    desk.judge_scenario = judge if wired else None
    run = AgentRun(task_id, tasks, None, desk)
    outcome = await asyncio.wait_for(run.run(NotTaken(), COPY, place=RunPlace(COPY, COPY, ())), 5)
    return Judged(replies, outcome, board, scenarios.find(added.id))


def judging(verdict: str, words: str = WORDS) -> tuple[str, dict[str, Any]]:
    return ("judge_scenario", {"scenario": 1, "verdict": verdict, "words": words})


async def test_judging_the_code_wrong_queues_a_fix_and_ends_the_arbiters_task() -> None:
    judged = await run_arbiter([judging("code"), ("give_up", {"reason": "again"})])

    fixes = [state for state in judged.board.tasks if state.origin == SCENARIO_FIX_ORIGIN]
    assert judged.replies == [
        ("Judged S1: code. End your turn now.", False),
        ("This task is finished. End your turn now.", True),
    ]
    assert judged.outcome.status == "completed"
    assert [(fix.task.role, WORDS in fix.task.prompt) for fix in fixes] == [(CODER, True)]
    assert judged.stored is not None and judged.stored.scenario.fix_attempts == 1


async def test_a_refused_judgement_leaves_the_arbiter_working_to_judge_again() -> None:
    judged = await run_arbiter(
        [judging("code", f"It did: {FILE_LINE}"), judging("requirement"), judging("scenario")]
    )

    assert judged.replies == [
        (QUOTED, True),
        ('Give the verdict as "code" or "scenario".', True),
        ("Judged S1: scenario. End your turn now.", False),
    ]
    assert judged.stored is not None and judged.stored.scenario.status == "disputed"
    assert judged.outcome.status == "completed"


async def test_an_arbiter_that_never_judges_isnt_verified_or_completed() -> None:
    judged = await run_arbiter([])
    assert judged.outcome.status == "error"


async def test_a_desk_without_judging_refuses_the_call() -> None:
    judged = await run_arbiter([judging("code")], wired=False)
    assert judged.replies == [("Orbit isn't keeping scenarios in this workspace.", True)]


async def test_a_second_judgement_after_the_first_is_refused() -> None:
    judged = await run_arbiter([judging("code"), judging("scenario")])

    assert judged.replies[1] == ("This task is finished. End your turn now.", True)
    assert judged.stored is not None and judged.stored.scenario.status != "disputed"


async def test_a_judgement_that_raises_leaves_the_arbiter_working_to_judge_again() -> None:
    judged = await run_arbiter([judging("code"), judging("code")], breaks_first=True)

    assert judged.replies == [
        ("Orbit failed to handle judge_scenario: the store fell over", True),
        ("Judged S1: code. End your turn now.", False),
    ]
