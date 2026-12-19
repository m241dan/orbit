"""``TaskPairs``' contract changes over sides made by hand: a request once the pair no longer
works or with its owner not served, or not counted as mail, a revision naming no pair or with
a contract that isn't valid, a version the store fails to keep with its count kept and told to
neither side, the files of each version written on both sides, both sides' tasks given up as
the pair escalates, or a side named not given up where it's not served or verifying, and the
refusals where there are no pairs."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.ports import StorageFailed
from orbit.agent.application.task_pairs import (
    TaskPairs,
    give_up_nothing,
)
from orbit.agent.application.workspace_pairs import WorkspacePairs
from orbit.agent.domain.contract_changes import (
    CHANGE_REQUESTED,
    ESCALATED_REASON,
    NO_PAIR_ID,
    REQUEST_GONE,
    ChangeRequest,
    EscalationEnds,
    word_contract_change,
    word_escalated,
    word_escalation_notice,
    word_revised,
)
from orbit.agent.domain.pair_proposals import PAIRS_UNAVAILABLE
from orbit.agent.domain.pairs import Contract, TaskPair, TaskRef
from orbit.agent.domain.peer_mail import Pairing
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.protocol import PLANNER, Notice, PairChanged
from tests.agent_fakes import agents_for
from tests.pair_fakes import FakePairStore, failing_storage
from tests.pair_hands import HandSide, Served

API = TaskRef("api", "s1", "3")
CLIENT = TaskRef("client", "s1", "1")
PAIR = TaskPair("p1", "api", API, CLIENT, "c1", "working", 0, 0)
V1 = Contract("c1", "p1", 1, "GET /items returns a list.", {}, (), ())
REQUEST = ChangeRequest("Page the items.", "Too long.")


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


async def test_a_request_isnt_counted_as_mail_on_the_pair() -> None:
    pairs, store, served = await kept()

    asked = await pairs.request_change(Pairing(PAIR, CLIENT, "consumer", V1), REQUEST)

    assert asked == CHANGE_REQUESTED
    assert store.pairs["p1"].messages_used == 0
    for side in served.sides.values():
        assert not [e for e in side.events if isinstance(e, PairChanged)]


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


async def test_a_revision_the_store_fails_to_keep_is_neither_counted_nor_told() -> None:
    pairs, store, served = await kept()
    store.revision_failure = failing_storage()

    with pytest.raises(StorageFailed):
        await pairs.revise("api", {"pair_id": "p1", "text": "New."}, 3)

    assert await store.load_latest_contract("c1") == V1
    assert store.pairs["p1"] == PAIR
    for side in served.sides.values():
        assert (side.events, side.written) == ([], [])
    fresh = await pairs.find_pairing(CLIENT)
    assert fresh is not None
    assert word_contract_change(V1, fresh.contract) is None


async def test_a_revision_retried_after_the_store_failed_is_the_next_version_counted_once() -> None:
    pairs, store, _ = await kept()
    store.revision_failure = failing_storage()
    with pytest.raises(StorageFailed):
        await pairs.revise("api", {"pair_id": "p1", "text": "New."}, 3)
    store.revision_failure = None

    revised = await pairs.revise("api", {"pair_id": "p1", "text": "New."}, 3)

    v2 = store.contracts[("c1", 2)]
    assert revised == word_revised(v2)
    assert sorted(store.contracts) == [("c1", 1), ("c1", 2)]
    assert store.pairs["p1"].revisions_used == 1


async def test_a_revision_writes_the_new_versions_files_on_both_sides() -> None:
    pairs, store, served = await kept()

    await pairs.revise("api", {"pair_id": "p1", "text": "New.", "files": {"a.txt": "a"}}, 3)

    v2 = store.contracts[("c1", 2)]
    assert served.sides["api"].written == [v2]
    assert served.sides["client"].written == [v2]


async def test_an_escalation_gives_up_both_sides_tasks_and_tells_both() -> None:
    pairs, store, served = await kept(replace(PAIR, revisions_used=2))

    revised = await pairs.revise("api", {"pair_id": "p1", "text": "New."}, 3)

    escalated, both = store.pairs["p1"], EscalationEnds("given_up", "given_up")
    assert revised == ArgumentsRefused(word_escalated(escalated, both))
    assert served.sides["api"].given_up == [("p1", "3", ESCALATED_REASON)]
    assert served.sides["client"].given_up == [("p1", "1", ESCALATED_REASON)]
    for side in served.sides.values():
        assert Notice(message=word_escalation_notice(escalated, both)) in side.events
        assert side.written == []


async def test_an_escalation_with_a_side_not_served_names_it_not_given_up() -> None:
    pairs, store, served = await kept(replace(PAIR, revisions_used=2))
    served.closing.add("client")

    revised = await pairs.revise("api", {"pair_id": "p1", "text": "New."}, 3)

    escalated, ends = store.pairs["p1"], EscalationEnds("given_up", "not_served")
    assert served.sides["api"].given_up == [("p1", "3", ESCALATED_REASON)]
    assert served.sides["client"].given_up == []
    assert revised == ArgumentsRefused(word_escalated(escalated, ends))
    assert Notice(message=word_escalation_notice(escalated, ends)) in served.sides["api"].events


async def test_an_escalation_with_a_side_in_another_session_names_it_not_given_up() -> None:
    other = replace(PAIR, consumer=replace(CLIENT, session_id="s0"), revisions_used=2)
    pairs, store, served = await kept(other)

    revised = await pairs.revise("api", {"pair_id": "p1", "text": "New."}, 3)

    ends = EscalationEnds("given_up", "not_served")
    assert served.sides["client"].given_up == []
    assert revised == ArgumentsRefused(word_escalated(store.pairs["p1"], ends))


async def test_an_escalation_with_a_side_verifying_names_it_not_given_up() -> None:
    pairs, store, served = await kept(replace(PAIR, revisions_used=2))
    served.sides["client"].ends = "verifying"

    revised = await pairs.revise("api", {"pair_id": "p1", "text": "New."}, 3)

    escalated, ends = store.pairs["p1"], EscalationEnds("given_up", "verifying")
    assert revised == ArgumentsRefused(word_escalated(escalated, ends))
    for side in served.sides.values():
        assert Notice(message=word_escalation_notice(escalated, ends)) in side.events


async def test_a_side_with_nothing_to_give_up_ends_idle() -> None:
    assert await give_up_nothing("p1", "1", ESCALATED_REASON) == "idle"


async def test_a_request_where_there_are_no_pairs_is_refused() -> None:
    mail = WorkspacePairs("api", lambda: "s1", lambda: None)

    asked = await mail.request_change(Pairing(PAIR, API, "provider", V1), REQUEST)

    assert asked == ArgumentsRefused(REQUEST_GONE)


async def test_a_desk_no_control_plane_gave_pairs_refuses_revisions() -> None:
    agents, _ = agents_for()
    desk = AgentDesk(agents, HandSide("api").publish)

    revised = await desk.pairs.revise(PLANNER, {"pair_id": "p1"})

    assert revised == ArgumentsRefused(PAIRS_UNAVAILABLE)
