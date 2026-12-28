import asyncio
from dataclasses import replace
from datetime import UTC, datetime

from orbit.agent.domain.agent_task import HIDDEN_SCENARIOS_SENTENCE
from orbit.agent.domain.scenarios import Scenario
from orbit.protocol import PLANNER_SCENARIO_AUTHOR, TurnEndReason
from tests.agent_fakes import Call, FakeStore, Steps, run, session_for, verified
from tests.scenario_helpers import SCENARIO as LATE_LOGIN

SCENARIO = replace(
    LATE_LOGIN,
    session_id="session-1",
    sentence="Given an expired token, When a user logs in, Then the login is refused.",
    interface="POST /login",
    author=PLANNER_SCENARIO_AUTHOR,
    at=datetime(2026, 12, 28, 9, 30, tzinfo=UTC),
)


async def fetch_brief(store: FakeStore) -> str:
    briefs: list[str] = []

    async def fetches(call: Call) -> TurnEndReason:
        briefs.append((await call("get_task")).text)
        await call("complete_task", summary="added it")
        return "completed"

    session, _, _ = session_for(fetches, store=store, verification=verified(Steps(True)))
    await asyncio.wait_for(run(session), 5)
    await session.close()
    [brief] = briefs
    return brief


def hold(*scenarios: Scenario) -> FakeStore:
    store = FakeStore()
    store.scenarios = dict(enumerate(scenarios, start=1))
    store.last_scenario_id = len(scenarios)
    return store


async def test_a_coders_brief_ends_saying_hidden_scenarios_check_a_task_a_scenario_needs() -> None:
    brief = await fetch_brief(hold(SCENARIO))

    assert brief.endswith(f"\n\n{HIDDEN_SCENARIOS_SENTENCE}")
    assert SCENARIO.sentence not in brief


async def test_a_coders_brief_says_nothing_of_scenarios_when_none_needs_its_task() -> None:
    brief = await fetch_brief(hold(replace(SCENARIO, needs=("2",))))

    assert HIDDEN_SCENARIOS_SENTENCE not in brief


async def test_a_coders_brief_says_nothing_of_scenarios_when_only_a_retired_one_needs_it() -> None:
    brief = await fetch_brief(hold(replace(SCENARIO, status="retired")))

    assert HIDDEN_SCENARIOS_SENTENCE not in brief
