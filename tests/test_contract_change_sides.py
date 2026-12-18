"""``TaskPairs``' contract changes over sides made by hand: a request once the pair no longer
works or with its owner not served, a revision naming no pair or with a contract that isn't
valid, the files of each version written on both sides, both sides' running agents given up as
the pair escalates, and the refusals where there are no pairs."""

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.task_pairs import (
    REQUEST_GONE,
    NoOpenSession,
    PairSide,
    PeerMail,
    TaskPairs,
)
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.contract_changes import (
    CHANGE_REQUESTED,
    ESCALATED_REASON,
    NO_PAIR_ID,
    ChangeRequest,
    word_escalated,
    word_escalation_notice,
)
from orbit.agent.domain.pair_proposals import PAIRS_UNAVAILABLE
from orbit.agent.domain.pairs import Contract, TaskPair, TaskRef
from orbit.agent.domain.peer_mail import Pairing
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.protocol import PLANNER, Event, Notice
from tests.agent_fakes import ROLES, agents_for
from tests.pair_fakes import FakePairStore

API = TaskRef("api", "s1", "3")
CLIENT = TaskRef("client", "s1", "1")
PAIR = TaskPair("p1", "api", API, CLIENT, "c1", "working", 0, 0)
V1 = Contract("c1", "p1", 1, "GET /items returns a list.", {}, (), ())
REQUEST = ChangeRequest("Page the items.", "Too long.")


@dataclass
class HandSide:
    """A side made by hand: the events it published, what its planner heard, the pairs whose
    agents it gave up, and the contracts it wrote."""

    workspace_id: str
    events: list[Event] = field(default_factory=list)
    heard: list[str] = field(default_factory=list)
    given_up: list[tuple[str, str]] = field(default_factory=list)
    written: list[Contract] = field(default_factory=list)

    async def publish(self, event: Event) -> None:
        self.events.append(event)

    async def give_up(self, pair_id: str, reason: str) -> None:
        self.given_up.append((pair_id, reason))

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
            lambda _: True,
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


async def kept(pair: TaskPair = PAIR) -> tuple[TaskPairs, FakePairStore, Served]:
    """``api`` and ``client`` served by hand, keeping ``pair`` and its contract's first
    version."""
    store, served = FakePairStore(), Served(HandSide("api"), HandSide("client"))
    await store.save_pair(pair)
    await store.save_contract(V1)
    now = datetime(2026, 12, 18, tzinfo=UTC)
    return TaskPairs(store, served.find, lambda: "m1", lambda: now), store, served


async def test_a_request_once_the_pair_no_longer_works_is_refused_and_not_kept() -> None:
    pairs, store, served = await kept(replace(PAIR, state="escalated"))

    asked = await pairs.request_change(Pairing(PAIR, CLIENT, "consumer", V1), REQUEST)

    assert asked == ArgumentsRefused(REQUEST_GONE)
    assert store.messages == []
    assert served.sides["api"].heard == []


async def test_a_request_with_its_owner_not_served_is_kept_and_told_to_the_other_side() -> None:
    pairs, store, served = await kept()
    served.closing.add("api")

    asked = await pairs.request_change(Pairing(PAIR, CLIENT, "consumer", V1), REQUEST)

    assert asked == CHANGE_REQUESTED
    [(message, _)] = store.messages
    assert message.kind == "contract_request"
    assert served.sides["api"].heard == []
    assert not [e for e in served.sides["client"].events if isinstance(e, Notice)]


async def test_a_revision_naming_no_pair_is_refused() -> None:
    pairs, _, _ = await kept()

    assert await pairs.revise("api", {"text": "New."}, 3) == ArgumentsRefused(NO_PAIR_ID)


async def test_a_revision_with_a_contract_that_isnt_valid_is_refused_unapplied() -> None:
    pairs, store, _ = await kept()

    revised = await pairs.revise("api", {"pair_id": "p1"}, 3)

    assert isinstance(revised, ArgumentsRefused)
    assert revised.text.startswith("The contract isn't valid: text:")
    assert store.pairs["p1"] == PAIR
    assert len(store.contracts) == 1


async def test_a_revision_writes_the_new_versions_files_on_both_sides() -> None:
    pairs, store, served = await kept()

    await pairs.revise("api", {"pair_id": "p1", "text": "New.", "files": {"a.txt": "a"}}, 3)

    v2 = store.contracts[("c1", 2)]
    assert served.sides["api"].written == [v2]
    assert served.sides["client"].written == [v2]


async def test_an_escalation_gives_up_both_sides_agents_and_tells_both() -> None:
    pairs, store, served = await kept(replace(PAIR, revisions_used=2))

    revised = await pairs.revise("api", {"pair_id": "p1", "text": "New."}, 3)

    escalated = store.pairs["p1"]
    assert revised == ArgumentsRefused(word_escalated(escalated))
    for side in served.sides.values():
        assert side.given_up == [("p1", ESCALATED_REASON)]
        assert Notice(message=word_escalation_notice(escalated)) in side.events
        assert side.written == []


async def test_an_escalation_with_a_side_not_served_gives_up_the_other() -> None:
    pairs, _, served = await kept(replace(PAIR, revisions_used=2))
    served.closing.add("client")

    await pairs.revise("api", {"pair_id": "p1", "text": "New."}, 3)

    assert served.sides["api"].given_up == [("p1", ESCALATED_REASON)]
    assert served.sides["client"].given_up == []


async def test_a_request_where_there_are_no_pairs_is_refused() -> None:
    mail = PeerMail("api", lambda: "s1", lambda: None)

    asked = await mail.request_change(Pairing(PAIR, API, "provider", V1), REQUEST)

    assert asked == ArgumentsRefused(REQUEST_GONE)


async def test_a_desk_no_control_plane_gave_pairs_refuses_revisions() -> None:
    agents, _ = agents_for()
    desk = AgentDesk(agents, HandSide("api").publish)

    revised = await desk.revise_contract(PLANNER, {"pair_id": "p1"})

    assert revised == ArgumentsRefused(PAIRS_UNAVAILABLE)
