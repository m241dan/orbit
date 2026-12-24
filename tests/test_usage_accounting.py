from dataclasses import dataclass, field

from orbit.agent.application.ports import LaunchPlan
from orbit.agent.application.tasks import make_id
from orbit.agent.application.usage_accounting import AccountParts, UsageAccounting
from orbit.agent.domain.agents import Agent
from orbit.agent.domain.role_spend import RoleSpend
from orbit.protocol import (
    CODER,
    EXPERIMENTER,
    PLANNER,
    Event,
    Notice,
    Settings,
    TurnFinished,
    Usage,
)

WORKSPACE = "workspace-1"
OPEN = "session-1"
COST = Usage(cost_usd=0.5)


def launch_of(agent_id: str, role: str) -> LaunchPlan:
    agent = Agent(id=agent_id, role=role, task_id="1", token="token")
    return LaunchPlan(agent, "", "", Settings(), ".", "", (), WORKSPACE, process_tag=make_id())


def turn(agent_id: str | None, usage: Usage | None = COST) -> TurnFinished:
    return TurnFinished(turn_id="turn-1", agent_id=agent_id, reason="completed", usage=usage)


@dataclass
class Books:
    spent: Usage = field(default_factory=Usage)
    spend: RoleSpend = field(default_factory=RoleSpend)
    launches: dict[str, LaunchPlan] = field(default_factory=dict)
    askers: dict[str, str] = field(default_factory=dict)
    log: list[object] = field(default_factory=list)

    def launched(self, agent_id: str | None) -> LaunchPlan | None:
        return None if agent_id is None else self.launches.get(agent_id)

    def asker(self, role: str) -> str | None:
        return self.askers.get(role)

    def record(
        self, workspace_id: str, session_id: str, launch: LaunchPlan | None, usage: Usage
    ) -> None:
        agent_id = None if launch is None else launch.agent.id
        self.log.append(("recorded", workspace_id, session_id, agent_id, usage))

    async def publish(self, event: Event) -> None:
        self.log.append(event)

    def changed(self) -> None:
        self.log.append("changed")

    async def account(self, *events: Event) -> None:
        parts = AccountParts(
            self, self, self.asker, self, WORKSPACE, lambda: OPEN, self.publish, self.changed
        )
        accounting = UsageAccounting(parts)
        for event in events:
            await accounting.publish(event)


async def test_a_turns_cost_is_charged_to_its_role_and_recorded_before_the_state_changes() -> None:
    books = Books(launches={"agent-1": launch_of("agent-1", CODER)})
    ended = turn("agent-1")
    await books.account(ended)
    assert (books.spent, books.spend) == (COST, RoleSpend({CODER: COST}))
    assert books.log == [("recorded", WORKSPACE, OPEN, "agent-1", COST), ended, "changed"]


async def test_turns_add_up() -> None:
    books = Books(launches={"agent-1": launch_of("agent-1", CODER)})
    await books.account(turn("agent-1"), turn("agent-1"))
    assert (books.spent, books.spend) == (COST + COST, RoleSpend({CODER: COST + COST}))


async def test_a_turn_answering_a_consultation_is_charged_to_its_asker_too() -> None:
    books = Books(
        launches={"agent-2": launch_of("agent-2", EXPERIMENTER)}, askers={EXPERIMENTER: PLANNER}
    )
    await books.account(turn("agent-2"))
    assert books.spend == RoleSpend({EXPERIMENTER: COST}, {PLANNER: {EXPERIMENTER: COST}})


async def test_an_agent_not_launched_is_recorded_without_one_and_charged_to_no_role() -> None:
    books = Books()
    ended = turn("agent-9")
    await books.account(ended)
    recorded = ("recorded", WORKSPACE, OPEN, None, COST)
    assert (books.spent, books.spend, books.log) == (
        COST,
        RoleSpend(),
        [recorded, ended, "changed"],
    )


async def test_other_events_and_turns_without_usage_are_only_published() -> None:
    books = Books(launches={"agent-1": launch_of("agent-1", CODER)})
    notice, unknown = Notice(message="Hello."), turn("agent-1", usage=None)
    await books.account(notice, unknown)
    assert (books.spent, books.spend, books.log) == (Usage(), RoleSpend(), [notice, unknown])
