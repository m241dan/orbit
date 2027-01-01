from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from orbit.agent.application.ports import Reply
from orbit.agent.domain.scenarios import Scenario
from orbit.protocol import PLANNER_SCENARIO_AUTHOR, ScenarioChanged, TurnEndReason
from tests.agent_fakes import Call, FakeStore, plan, session_for

AT = datetime(2026, 12, 28, 9, 30, tzinfo=UTC)

PROPOSAL: dict[str, Any] = {
    "title": "A late login is refused",
    "sentence": "Given an expired token, When a user logs in, Then the login is refused.",
    "needs": ["1"],
    "interface": "POST /login",
    "without": "a user whose token ran out still logs in",
    "adds": "a token expires at the second it names",
}


@dataclass(frozen=True)
class Planned:
    replies: list[Reply]
    store: FakeStore
    shown: tuple[ScenarioChanged, ...]


async def plan_with(*calls: tuple[str, dict[str, Any]]) -> Planned:
    replies: list[Reply] = []

    async def proposes(call: Call) -> TurnEndReason:
        await call("propose_task", title="Refuse late logins", prompt="Refuse expired tokens.")
        for tool, arguments in calls:
            replies.append(await call(tool, **arguments))
        return "completed"

    store = FakeStore()
    session, _, launcher = session_for(store=store, clock=lambda: AT)
    launcher.planner_turns = [proposes]
    await plan(session, "Refuse late logins.")
    shown = tuple(session.scenarios.snapshot)
    await session.close()
    return Planned(replies, store, shown)


async def test_a_planners_scenario_carries_why_it_matters_and_what_it_adds_to_frontends() -> None:
    planned = await plan_with(("propose_scenario", PROPOSAL))

    [shown] = planned.shown
    assert (shown.without, shown.adds) == (PROPOSAL["without"], PROPOSAL["adds"])


async def test_a_planners_scenario_needing_its_draft_is_stored_as_the_planners_draft() -> None:
    planned = await plan_with(("propose_scenario", PROPOSAL))
    replies, store = planned.replies, planned.store

    assert replies == [
        Reply("Proposed S1: A late login is refused. It counts once the owner approves its title.")
    ]
    assert store.scenarios == {
        1: Scenario(
            session_id="session-1",
            title=PROPOSAL["title"],
            sentence=PROPOSAL["sentence"],
            interface="POST /login",
            needs=("1",),
            author=PLANNER_SCENARIO_AUTHOR,
            at=AT,
            without=PROPOSAL["without"],
            adds=PROPOSAL["adds"],
        )
    }
    assert (store.scenarios[1].approval, store.scenarios[1].status) == ("draft", "waiting")


async def test_a_planners_scenario_needing_a_task_not_on_the_board_is_refused() -> None:
    planned = await plan_with(("propose_scenario", {**PROPOSAL, "needs": ["9"]}))

    assert planned.replies == [
        Reply("Task 9 isn't on the board; needs names its tasks.", is_error=True)
    ]
    assert planned.store.scenarios == {}


async def test_the_planner_cant_save_list_or_read_scenarios() -> None:
    tools = ("save_scenario", "list_scenarios", "read_scenario")
    replies = (await plan_with(*((tool, {"id": 1}) for tool in tools))).replies

    assert replies == [
        Reply(f"Your role (planner) can't use {tool}.", is_error=True) for tool in tools
    ]


async def test_the_planners_limit_on_scenarios_starts_again_each_turn() -> None:
    replies: list[Reply] = []

    async def proposes(count: int, call: Call) -> TurnEndReason:
        for n in range(count):
            replies.append(await call("propose_scenario", **{**PROPOSAL, "title": f"Case {n}"}))
        return "completed"

    async def first(call: Call) -> TurnEndReason:
        await call("propose_task", title="Refuse late logins", prompt="Refuse expired tokens.")
        return await proposes(31, call)

    async def second(call: Call) -> TurnEndReason:
        return await proposes(1, call)

    store = FakeStore()
    session, _, launcher = session_for(store=store)
    launcher.planner_turns = [first, second]
    await plan(session, "Refuse late logins.")
    await plan(session, "One more.")
    await session.close()

    assert [reply.is_error for reply in replies] == [False] * 30 + [True, False]
    assert replies[30].text == "A task proposes at most 30 scenarios."
    assert len(store.scenarios) == 31
