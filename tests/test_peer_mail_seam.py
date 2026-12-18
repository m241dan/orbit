"""A workspace's paired tasks' mail, as its host gives it to the desk: a task's pairing found
through the pairs the control plane keeps, by its own id or the task its fixes started from,
and nothing found, sent, read or counted once there are no pairs."""

from orbit.agent.application.task_pairs import (
    NO_PEER_MAIL,
    PAIR_GONE,
    PeerMail,
    TaskPairs,
)
from orbit.agent.domain.pairs import Contract, TaskPair, TaskRef
from orbit.agent.domain.peer_mail import NO_MAIL, Pairing
from orbit.agent.domain.refusals import ArgumentsRefused
from tests.pair_fakes import FakePairStore

PROVIDER = TaskRef("api", "api-1", "3")
CONSUMER = TaskRef("client", "client-1", "1")
PAIR = TaskPair("p1", "api", PROVIDER, CONSUMER, "c1", "working", 0, 0)
CONTRACT = Contract("c1", "p1", 1, "GET /items.", {}, (), ())


def no_side(workspace: str) -> None:
    """No workspace served."""
    return None


async def kept() -> TaskPairs:
    """The pairs kept in a store holding :data:`PAIR` and its contract."""
    store = FakePairStore()
    await store.save_pair(PAIR)
    await store.save_contract(CONTRACT)
    return TaskPairs(store, no_side)


async def test_a_tasks_pairing_is_found_by_its_own_id_unless_told_what_it_fixes() -> None:
    pairs = await kept()
    mail = PeerMail("api", lambda: "api-1", lambda: pairs)

    assert await mail.find_pairing("3") == Pairing(PAIR, PROVIDER, "provider", CONTRACT)
    assert await mail.find_pairing("4") is None


async def test_a_fixs_pairing_is_that_of_the_task_its_fixes_started_from() -> None:
    pairs = await kept()
    fixes = {"5": "4", "4": "3"}
    mail = PeerMail("api", lambda: "api-1", lambda: pairs, fixes.get)

    assert await mail.find_pairing("5") == Pairing(PAIR, PROVIDER, "provider", CONTRACT)


async def test_with_no_pairs_nothing_is_found_sent_read_or_counted() -> None:
    pairing = Pairing(PAIR, PROVIDER, "provider", CONTRACT)

    assert await NO_PEER_MAIL.find_pairing("3") is None
    assert await NO_PEER_MAIL.send(pairing, "Hello.") == ArgumentsRefused(PAIR_GONE)
    assert await NO_PEER_MAIL.read(pairing) == NO_MAIL
    assert await NO_PEER_MAIL.count(pairing) == 0
