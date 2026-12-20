"""Sides of pairs of tasks made by hand, recording what each was told and asked to do, and the
sides a control plane serves, found by workspace."""

from dataclasses import dataclass, field

from orbit.agent.application.task_pairs import NoOpenSession, PairSide
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.contract_changes import SideEnd
from orbit.agent.domain.pairs import Contract
from orbit.agent.domain.run_images import find_no_refusal
from orbit.protocol import Event
from tests.agent_fakes import ROLES


@dataclass
class HandSide:
    """A side made by hand: the events it published, what its planner heard, the pairs and
    tasks it gave up, each with its reason, how giving one up ``ends``, and the contracts it
    wrote."""

    workspace_id: str
    events: list[Event] = field(default_factory=list)
    heard: list[str] = field(default_factory=list)
    given_up: list[tuple[str, str, str]] = field(default_factory=list)
    ends: SideEnd = "given_up"
    written: list[Contract] = field(default_factory=list)

    async def publish(self, event: Event) -> None:
        self.events.append(event)

    async def give_up(self, pair_id: str, task_id: str, reason: str) -> SideEnd:
        self.given_up.append((pair_id, task_id, reason))
        return self.ends

    async def write(self, contract: Contract) -> None:
        self.written.append(contract)

    def side(self) -> PairSide:
        return PairSide(
            self.workspace_id,
            "s1",
            None,
            "proven",
            Tasks(TaskBoard(), self.publish),
            self.publish,
            ROLES,
            lambda _: None,
            find_no_refusal,
            self.heard.append,
            self.give_up,
            self.write,
        )


class Served:
    """The sides served, by id; one ``closing`` has no open session."""

    def __init__(self, *sides: HandSide) -> None:
        self.sides = {side.workspace_id: side for side in sides}
        self.closing: set[str] = set()

    def find(self, workspace: str) -> PairSide | NoOpenSession | None:
        if workspace in self.closing:
            return NoOpenSession(workspace)
        found = self.sides.get(workspace)
        return None if found is None else found.side()
