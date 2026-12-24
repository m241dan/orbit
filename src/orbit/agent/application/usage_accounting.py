from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from orbit.agent.application.ports import LaunchPlan, Publish
from orbit.agent.domain.role_spend import RoleSpend
from orbit.protocol import Event, TurnFinished, Usage


class Spending(Protocol):
    spent: Usage
    spend: RoleSpend


class Launches(Protocol):
    def launched(self, agent_id: str | None) -> LaunchPlan | None: ...


class Recording(Protocol):
    def record(
        self, workspace_id: str, session_id: str, launch: LaunchPlan | None, usage: Usage
    ) -> None: ...


@dataclass(frozen=True)
class AccountParts:
    spending: Spending
    desk: Launches
    asker: Callable[[str], str | None]
    recorder: Recording
    workspace_id: str
    session: Callable[[], str]
    publish: Publish
    changed: Callable[[], None]


class UsageAccounting:
    def __init__(self, parts: AccountParts) -> None:
        self._parts = parts

    async def publish(self, event: Event) -> None:
        """Publish ``event``, charging a turn's usage to the session first. Publishing never
        suspends, so a turn isn't cancelled between its :class:`TurnFinished` and its own
        bookkeeping."""
        if isinstance(event, TurnFinished) and event.usage is not None:
            self._charge(event.agent_id, event.usage)
        await self._parts.publish(event)
        if isinstance(event, TurnFinished) and event.usage is not None:
            self._parts.changed()

    def _charge(self, agent_id: str | None, usage: Usage) -> None:
        parts = self._parts
        spending = parts.spending
        spending.spent += usage
        launch = parts.desk.launched(agent_id)
        parts.recorder.record(parts.workspace_id, parts.session(), launch, usage)
        if launch is None:
            return
        role = launch.agent.role
        spending.spend = spending.spend.charged(role, usage, parts.asker(role))
