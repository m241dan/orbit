"""``TaskPairs`` over sides made by hand: an owner with no open session, a side no longer served
as its pair is accepted or removed, a pair that isn't a draft, a draft already gone, also as
its pair is checked before it's accepted, a side with no coder, and the other side's gates
closing between the check and the accept."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace

from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.outbox import PairsRead
from orbit.agent.application.ports import ReadFailed
from orbit.agent.application.task_pairs import NoOpenSession, PairSide, TaskPairs
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.pair_proposals import (
    NO_OPEN_SESSION,
    PAIRS_UNAVAILABLE,
    PairProposed,
    word_proposal_refusal,
    word_unread_pairs,
)
from orbit.agent.domain.pairs import TaskPair, TaskRef
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.roles import Role, disabled_note
from orbit.agent.domain.run_images import refuse_unready
from orbit.protocol import CODER, INTERNAL, PLANNER, ErrorOccurred, Event, PairChanged
from tests.agent_fakes import ROLES, agents_for
from tests.pair_fakes import FakePairStore

PROPOSAL = {
    "other_workspace": "client",
    "contract": {"text": "GET /items returns a list."},
    "this_task": {"title": "Serve the items", "prompt": ""},
    "other_task": {"title": "List the items", "prompt": ""},
}


@dataclass
class HandSide:
    """A side made by hand: its board, the events it published, the roles whose lanes were
    kicked, and whether its habitat is ``ready``."""

    workspace_id: str
    session_id: str = "s1"
    board: TaskBoard = field(default_factory=TaskBoard)
    events: list[Event] = field(default_factory=list)
    kicked: list[str] = field(default_factory=list)
    roles: Mapping[str, Role] = field(default_factory=lambda: ROLES)
    ready: bool = True

    async def publish(self, event: Event) -> None:
        self.events.append(event)

    def side(self) -> PairSide:
        tasks = Tasks(self.board, self.publish)
        return PairSide(
            self.workspace_id,
            self.session_id,
            None,
            "proven",
            tasks,
            self.publish,
            self.roles,
            self.kicked.append,
            lambda _: self.ready,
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


class HeldPairStore(FakePairStore):
    """Pairs kept in memory, where finding a task's pair first does ``meanwhile``, if set, as
    though something changed while the search was awaited."""

    def __init__(self) -> None:
        super().__init__()
        self.meanwhile: Callable[[], None] | None = None

    async def find_pair_of_task(self, task: TaskRef) -> TaskPair | None:
        if self.meanwhile is not None:
            self.meanwhile()
        return await super().find_pair_of_task(task)


async def proposed() -> tuple[TaskPairs, HeldPairStore, Served, PairProposed]:
    """``api`` and ``client`` served by hand, with the pair ``api``'s planner proposed."""
    store, served = HeldPairStore(), Served(HandSide("api"), HandSide("client"))
    pairs = TaskPairs(store, served.find, iter(("p1", "c1")).__next__)
    made = await pairs.propose("api", PLANNER, PROPOSAL)
    assert isinstance(made, PairProposed)
    return pairs, store, served, made


async def test_an_owner_with_no_open_session_is_refused() -> None:
    served = Served(HandSide("api"), HandSide("client"))
    served.closing.add("api")

    made = await TaskPairs(FakePairStore(), served.find).propose("api", PLANNER, PROPOSAL)

    assert made == ArgumentsRefused(word_proposal_refusal(NO_OPEN_SESSION, "api"))


async def test_a_side_without_a_coder_is_refused() -> None:
    client = HandSide("client")
    client.roles = {}
    served = Served(HandSide("api"), client)

    made = await TaskPairs(FakePairStore(), served.find).propose("api", PLANNER, PROPOSAL)

    assert made == ArgumentsRefused(disabled_note(CODER))


async def test_accepting_kicks_the_other_sides_coder_lane() -> None:
    pairs, store, served, made = await proposed()

    await pairs.note_accepted(TaskRef("api", "s1", made.this_task))

    assert served.sides["client"].board.get(made.other_task).status == "pending"
    assert served.sides["client"].kicked == [CODER]
    assert store.pairs["p1"].state == "working"


async def test_accepting_once_the_other_sides_draft_is_gone_still_works_the_pair() -> None:
    pairs, store, served, made = await proposed()
    served.sides["client"].board.remove(made.other_task)

    await pairs.note_accepted(TaskRef("api", "s1", made.this_task))

    assert store.pairs["p1"].state == "working"
    assert served.sides["client"].kicked == []


async def test_accepting_once_the_other_sides_draft_is_gone_isnt_refused() -> None:
    pairs, _, served, made = await proposed()
    served.sides["client"].board.remove(made.other_task)
    served.sides["client"].roles = {
        **ROLES,
        CODER: ROLES[CODER].model_copy(update={"enabled": False}),
    }

    await pairs.check_accept(TaskRef("api", "s1", made.this_task))

    assert served.sides["api"].board.get(made.this_task).status == "draft"


async def test_a_side_no_longer_served_is_left_and_told_nothing() -> None:
    pairs, store, served, made = await proposed()
    client = served.sides.pop("client")
    told = len(client.events)

    await pairs.note_removed(TaskRef("api", "s1", made.this_task))

    assert store.pairs["p1"].state == "given_up"
    assert len(client.events) == told
    assert isinstance(served.sides["api"].events[-1], PairChanged)


async def test_removing_once_the_other_side_was_accepted_leaves_it() -> None:
    pairs, store, served, made = await proposed()
    served.sides["client"].board.accept(made.other_task)

    await pairs.note_removed(TaskRef("api", "s1", made.this_task))

    assert served.sides["client"].board.get(made.other_task).status == "pending"
    assert store.pairs["p1"].state == "given_up"


async def test_a_pair_no_longer_a_draft_is_left_as_it_is() -> None:
    pairs, store, served, made = await proposed()
    await pairs.note_accepted(TaskRef("api", "s1", made.this_task))
    told = len(served.sides["api"].events)

    await pairs.note_removed(TaskRef("client", "s1", made.other_task))
    await pairs.note_accepted(TaskRef("client", "s1", made.other_task))

    assert store.pairs["p1"].state == "working"
    assert len(served.sides["api"].events) == told


async def test_a_task_of_no_pair_changes_nothing() -> None:
    pairs, store, _, _ = await proposed()

    await pairs.note_accepted(TaskRef("api", "s1", "99"))
    await pairs.note_removed(TaskRef("api", "s1", "99"))

    assert store.pairs["p1"].state == "draft"


async def test_a_desk_no_control_plane_gave_pairs_refuses_them_and_ignores_removals() -> None:
    agents, _ = agents_for()
    desk = AgentDesk(agents, HandSide("api").publish)

    assert await desk.propose_pair(PLANNER, PROPOSAL) == ArgumentsRefused(PAIRS_UNAVAILABLE)
    await desk.draft_removed("3")


async def test_accepting_with_the_other_side_no_longer_served_still_works_the_pair() -> None:
    pairs, store, served, made = await proposed()
    del served.sides["client"]

    await pairs.note_accepted(TaskRef("api", "s1", made.this_task))

    assert store.pairs["p1"].state == "working"


async def test_a_workspace_owning_a_pair_without_a_side_in_it_isnt_told_of_it() -> None:
    pairs, store, _, _ = await proposed()
    store.pairs["p1"] = replace(store.pairs["p1"], owner_workspace_id="third")

    assert await pairs.describe_pairs("third") == PairsRead()
    assert [pair.pair_id for pair in (await pairs.describe_pairs("api")).pairs] == ["p1"]


async def test_pairs_that_cant_be_read_are_described_as_none_saying_why() -> None:
    pairs, store, _, _ = await proposed()
    store.read_failure = ReadFailed("database is locked")

    message = word_unread_pairs("database is locked")
    assert await pairs.describe_pairs("api") == PairsRead(
        error=ErrorOccurred(code=INTERNAL, message=message)
    )


def disable_coder(side: HandSide) -> None:
    """Disable ``side``'s coder."""
    side.roles = {**ROLES, CODER: ROLES[CODER].model_copy(update={"enabled": False})}


async def accept_with_client_changed_meanwhile(
    change: Callable[[HandSide], None],
) -> tuple[HeldPairStore, Served, PairProposed]:
    """``api``'s draft of the pair checked and accepted, ``change`` made to ``client`` after the
    check, while the pair is looked up to be worked."""
    pairs, store, served, made = await proposed()
    this_task = TaskRef("api", "s1", made.this_task)
    await pairs.check_accept(this_task)
    served.sides["api"].board.accept(made.this_task)
    store.meanwhile = lambda: change(served.sides["client"])

    await pairs.note_accepted(this_task)

    return store, served, made


async def test_the_other_sides_coder_disabled_after_the_check_leaves_its_draft_and_the_pair() -> (
    None
):
    store, served, made = await accept_with_client_changed_meanwhile(disable_coder)

    client = served.sides["client"]
    assert client.board.get(made.other_task).status == "draft"
    assert client.kicked == []
    assert store.pairs["p1"].state == "draft"
    told = served.sides["api"].events[-1]
    assert isinstance(told, ErrorOccurred)
    assert told.message == (
        "The paired task in workspace 'client' can't be accepted: " + disabled_note(CODER)
    )


async def test_the_other_sides_habitat_unready_after_the_check_leaves_its_draft_and_the_pair() -> (
    None
):
    def unready(side: HandSide) -> None:
        side.ready = False

    store, served, made = await accept_with_client_changed_meanwhile(unready)

    client = served.sides["client"]
    assert client.board.get(made.other_task).status == "draft"
    assert client.kicked == []
    assert store.pairs["p1"].state == "draft"
    told = served.sides["api"].events[-1]
    assert isinstance(told, ErrorOccurred)
    assert told.code == refuse_unready().code
    assert "workspace 'client'" in told.message


async def test_nothing_changing_after_the_check_accepts_both_and_works_the_pair() -> None:
    store, served, made = await accept_with_client_changed_meanwhile(lambda _: None)

    assert served.sides["client"].board.get(made.other_task).status == "pending"
    assert served.sides["client"].kicked == [CODER]
    assert store.pairs["p1"].state == "working"
    assert isinstance(served.sides["client"].events[-1], PairChanged)


async def test_the_other_session_closing_after_the_check_leaves_its_draft_and_works_the_pair() -> (
    None
):
    pairs, store, served, made = await proposed()
    store.meanwhile = lambda: served.closing.add("client")

    await pairs.note_accepted(TaskRef("api", "s1", made.this_task))

    assert served.sides["client"].board.get(made.other_task).status == "draft"
    assert store.pairs["p1"].state == "working"
