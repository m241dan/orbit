from collections.abc import Mapping
from dataclasses import replace
from functools import partial
from typing import Any

from orbit.agent.application.outbox import PairsRead
from orbit.agent.application.task_pairs import TaskPairs
from orbit.agent.application.workspace_pairs import NO_WORKSPACE_PAIRS, WorkspacePairs
from orbit.agent.domain.contract_changes import REQUEST_GONE, ChangeRequest
from orbit.agent.domain.fix_chains import find_root_id_even_removed
from orbit.agent.domain.pair_proposals import PAIRS_UNAVAILABLE, PairProposed
from orbit.agent.domain.pairs import Contract, TaskPair, TaskRef
from orbit.agent.domain.peer_mail import NO_MAIL, PAIR_GONE, Pairing
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.protocol import INTERNAL, ErrorOccurred, TaskSpec, TaskState
from tests.pair_fakes import FakePairStore, find_no_side

PROVIDER = TaskRef("api", "api-1", "3")
CONSUMER = TaskRef("client", "client-1", "1")
PAIR = TaskPair("p1", "api", PROVIDER, CONSUMER, "c1", "working", 0, 0)
CONTRACT = Contract("c1", "p1", 1, "GET /items.", {}, (), ())
PAIRING = Pairing(PAIR, PROVIDER, "provider", CONTRACT)
PROPOSED = PairProposed("p1", "3", "client", "1")
REQUEST = ChangeRequest("Add a field.", "The client needs it.")
DESCRIBED = PairsRead(error=ErrorOccurred(code=INTERNAL, message="Unreadable."))


class FakeTaskPairs(TaskPairs):
    """Pairs that answer each command with a canned answer, recording it in :attr:`calls` by
    name with what it was given."""

    def __init__(self) -> None:
        super().__init__(FakePairStore(), find_no_side)
        self.calls: list[tuple[str, object]] = []

    async def propose(
        self, owner_workspace: str, planner_role: str, arguments: Mapping[str, Any]
    ) -> PairProposed | ArgumentsRefused:
        self.calls.append(("propose", (owner_workspace, planner_role, arguments)))
        return PROPOSED

    async def revise(
        self, owner_workspace: str, arguments: Mapping[str, Any], limit: int
    ) -> str | ArgumentsRefused:
        self.calls.append(("revise", (owner_workspace, arguments, limit)))
        return "Revised."

    async def describe_pairs(self, workspace_id: str) -> PairsRead:
        self.calls.append(("describe_pairs", workspace_id))
        return DESCRIBED

    async def check_accept(self, task: TaskRef) -> None:
        self.calls.append(("check_accept", task))

    async def note_accepted(self, task: TaskRef) -> None:
        self.calls.append(("note_accepted", task))

    async def note_removed(self, task: TaskRef) -> None:
        self.calls.append(("note_removed", task))

    async def find_pairing(self, task: TaskRef) -> Pairing | None:
        self.calls.append(("find_pairing", task))
        return PAIRING

    async def find_contract(self, task: TaskRef) -> Contract | None:
        self.calls.append(("find_contract", task))
        return CONTRACT

    async def find_escalated(self, task: TaskRef) -> TaskPair | None:
        self.calls.append(("find_escalated", task))
        return PAIR

    async def send_mail(self, pairing: Pairing, text: str) -> str | ArgumentsRefused:
        self.calls.append(("send_mail", (pairing, text)))
        return "Sent."

    async def read_mail(self, pairing: Pairing) -> str:
        self.calls.append(("read_mail", pairing))
        return "Hello."

    async def count_mail(self, task: TaskRef) -> int:
        self.calls.append(("count_mail", task))
        return 2

    async def note_parked(self, task: TaskRef) -> None:
        self.calls.append(("note_parked", task))

    async def request_change(
        self, pairing: Pairing, request: ChangeRequest
    ) -> str | ArgumentsRefused:
        self.calls.append(("request_change", (pairing, request)))
        return "Asked."


def given(pairs: TaskPairs | None, board: Mapping[str, str | None] | None = None) -> WorkspacePairs:
    found = {
        task_id: TaskState(id=task_id, task=TaskSpec(prompt="Fix it."), fixes=fixes)
        for task_id, fixes in (board or {}).items()
    }
    find_root = partial(find_root_id_even_removed, find=found.get)
    return WorkspacePairs("api", lambda: "api-1", lambda: pairs, find_root, lambda: 3)


async def test_a_proposal_and_a_revision_reach_the_pairs_from_this_workspace() -> None:
    pairs = FakeTaskPairs()
    workspace = given(pairs)

    assert await workspace.propose("planner", {"title": "T"}) == PROPOSED
    assert await workspace.revise("planner", {"pair_id": "p1"}) == "Revised."
    assert pairs.calls == [
        ("propose", ("api", "planner", {"title": "T"})),
        ("revise", ("api", {"pair_id": "p1"}, 3)),
    ]


async def test_the_pairs_described_are_this_workspaces() -> None:
    pairs = FakeTaskPairs()

    assert await given(pairs).describe() == DESCRIBED
    assert pairs.calls == [("describe_pairs", "api")]


async def test_each_draft_command_names_the_task_in_the_open_session() -> None:
    pairs = FakeTaskPairs()
    workspace = given(pairs)

    await workspace.check_accept("3")
    await workspace.note_accepted("3")
    await workspace.note_removed("4")

    assert pairs.calls == [
        ("check_accept", TaskRef("api", "api-1", "3")),
        ("note_accepted", TaskRef("api", "api-1", "3")),
        ("note_removed", TaskRef("api", "api-1", "4")),
    ]


async def test_a_fixs_pairing_and_escalation_are_those_of_the_task_its_fixes_started_from() -> None:
    pairs = FakeTaskPairs()
    workspace = given(pairs, {"5": "4", "4": "3", "3": None})

    assert await workspace.find_pairing("5") == PAIRING
    assert await workspace.find_contract("5") == CONTRACT
    assert await workspace.find_escalated("5") == PAIR
    assert pairs.calls == [
        ("find_pairing", PROVIDER),
        ("find_contract", PROVIDER),
        ("find_escalated", PROVIDER),
    ]


async def test_a_fix_of_a_cycle_of_fixes_finds_a_pairing_once_the_cycle_ends() -> None:
    pairs = FakeTaskPairs()
    workspace = given(pairs, {"5": "3", "3": "5"})

    assert await workspace.find_pairing("5") == PAIRING
    assert pairs.calls == [("find_pairing", PROVIDER)]


async def test_a_fix_whose_root_was_removed_from_the_board_finds_the_roots_pairing() -> None:
    pairs = FakeTaskPairs()
    workspace = given(pairs, {"5": "4", "4": "3"})

    assert await workspace.find_pairing("5") == PAIRING
    assert pairs.calls == [("find_pairing", PROVIDER)]


async def test_mail_is_sent_read_counted_parked_and_asked_of_through_the_pairs() -> None:
    pairs = FakeTaskPairs()
    workspace = given(pairs)

    assert await workspace.send(PAIRING, "Hi.") == "Sent."
    assert await workspace.read(PAIRING) == "Hello."
    assert await workspace.count(PAIRING) == 2
    await workspace.note_parked(PAIRING)
    assert await workspace.request_change(PAIRING, REQUEST) == "Asked."
    assert pairs.calls == [
        ("send_mail", (PAIRING, "Hi.")),
        ("read_mail", PAIRING),
        ("count_mail", PROVIDER),
        ("note_parked", PROVIDER),
        ("request_change", (PAIRING, REQUEST)),
    ]


async def test_a_tasks_pairing_is_found_in_the_pairs_the_control_plane_keeps() -> None:
    store = FakePairStore()
    await store.save_pair(PAIR)
    await store.save_contract(CONTRACT)
    workspace = given(TaskPairs(store, find_no_side))

    assert await workspace.find_pairing("3") == PAIRING
    assert await workspace.find_pairing("4") is None


async def test_a_landing_sides_contract_is_its_pairs_latest_though_no_pairing_is_found() -> None:
    store = FakePairStore()
    await store.save_pair(replace(PAIR, state="landing"))
    await store.save_contract(CONTRACT)
    latest = replace(CONTRACT, version=2, text="GET /items?page=1.")
    await store.save_contract(latest)
    workspace = given(TaskPairs(store, find_no_side))

    assert await workspace.find_pairing("3") is None
    assert await workspace.find_contract("3") == latest
    assert await workspace.find_contract("4") is None


async def test_a_side_of_a_pair_that_gave_up_or_landed_has_no_contract() -> None:
    for state in ("draft", "landed", "escalated", "given_up"):
        store = FakePairStore()
        await store.save_pair(replace(PAIR, state=state))
        await store.save_contract(CONTRACT)

        assert await given(TaskPairs(store, find_no_side)).find_contract("3") is None


async def test_with_no_pairs_proposals_and_revisions_are_refused_and_none_described() -> None:
    for workspace in (NO_WORKSPACE_PAIRS, given(None)):
        assert await workspace.propose("planner", {}) == ArgumentsRefused(PAIRS_UNAVAILABLE)
        assert await workspace.revise("planner", {}) == ArgumentsRefused(PAIRS_UNAVAILABLE)
        assert await workspace.describe() == PairsRead()


async def test_with_no_limit_on_changes_a_revision_is_refused_and_no_task_counts_as_a_fix() -> None:
    pairs = FakeTaskPairs()
    workspace = WorkspacePairs("api", lambda: "api-1", lambda: pairs)

    assert await workspace.revise("planner", {}) == ArgumentsRefused(PAIRS_UNAVAILABLE)
    assert await workspace.find_pairing("3") == PAIRING
    assert pairs.calls == [("find_pairing", PROVIDER)]


async def test_with_no_pairs_drafts_change_nothing_and_no_pairing_is_found() -> None:
    for workspace in (NO_WORKSPACE_PAIRS, given(None)):
        await workspace.check_accept("3")
        await workspace.note_accepted("3")
        await workspace.note_removed("3")
        await workspace.note_parked(PAIRING)
        assert await workspace.find_pairing("3") is None
        assert await workspace.find_contract("3") is None
        assert await workspace.find_escalated("3") is None


async def test_with_no_pairs_mail_is_refused_and_none_waits() -> None:
    for workspace in (NO_WORKSPACE_PAIRS, given(None)):
        assert await workspace.send(PAIRING, "Hi.") == ArgumentsRefused(PAIR_GONE)
        assert await workspace.read(PAIRING) == NO_MAIL
        assert await workspace.count(PAIRING) == 0
        assert await workspace.request_change(PAIRING, REQUEST) == ArgumentsRefused(REQUEST_GONE)
