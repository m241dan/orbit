"""The copies an earlier orbit left for the conversational roles working in a copy, recorded in
their sessions: removed on a reset, by age at startup and every hour, and, left over, once no
session records them."""

import asyncio
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

import pytest

from orbit.agent.application.ports import ReadFailed, TreeFailed
from orbit.agent.application.role_copies import (
    OtherCopies,
    Recorded,
    RoleCopies,
    TreeCopies,
    copy_ttls,
    saved_copies,
)
from orbit.agent.domain.sessions import SavedCopy, SessionRecord
from orbit.protocol import GIT_FAILED, ErrorOccurred, Event
from tests.agent_fakes import ROLES, FakeCopies, FakeStore, FakeTree
from tests.naps import Naps
from tests.waiting import eventually

START = datetime(2026, 10, 25, 12, 0, tzinfo=UTC)


class Clock:
    """A clock at :data:`START` until moved on."""

    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now

    def move(self, hours: float) -> None:
        self.now += timedelta(hours=hours)


class Ledger:
    """Role copies among those :attr:`left`, on :attr:`clock`, publishing into :attr:`events`
    and counting the saves they ask for."""

    def __init__(self, *left: str) -> None:
        self.left = FakeCopies(*left)
        self.clock = Clock()
        self.events: list[Event] = []
        self.saves = 0
        self.copies = RoleCopies(self.left, self.clock, self.publish)
        self.copies.changed = self.save

    async def publish(self, event: Event) -> None:
        self.events.append(event)

    async def save(self) -> None:
        self.saves += 1


def saved(path: str, at: datetime = START) -> SavedCopy:
    return SavedCopy(path=path, last_turn=at)


async def test_dropping_a_roles_copy_removes_it_and_holds_it_no_more() -> None:
    ledger = Ledger("/old/copy")
    ledger.copies.replace({"experimenter": saved("/old/copy")})
    await ledger.copies.drop("experimenter")
    assert (ledger.left.removed, ledger.copies.held) == (["/old/copy"], {})


async def test_dropping_a_role_without_a_copy_does_nothing() -> None:
    ledger = Ledger()
    await ledger.copies.drop("experimenter")
    assert ledger.left.removed == []


async def test_a_copy_that_cant_be_removed_is_left_over_saying_why() -> None:
    ledger = Ledger("/old/copy")
    ledger.copies.replace({"experimenter": saved("/old/copy")})
    ledger.left.failures["remove"] = TreeFailed("busy")
    await ledger.copies.drop("experimenter")
    message = "The copy at /old/copy couldn't be removed and is left over: busy"
    assert ledger.events == [ErrorOccurred(code=GIT_FAILED, message=message)]


async def test_copies_past_their_roles_ttl_are_removed_and_the_session_saved() -> None:
    ledger = Ledger("/old", "/young")
    young = saved("/young", START + timedelta(hours=2))
    ledger.copies.replace({"experimenter": saved("/old"), "architect": young})
    ledger.clock.move(3)
    await ledger.copies.expire({"experimenter": 2, "architect": 2})
    assert ledger.left.removed == ["/old"]
    assert ledger.copies.held == {"architect": young}
    assert ledger.saves == 1


async def test_no_copy_past_its_ttl_saves_nothing() -> None:
    ledger = Ledger("/old")
    ledger.copies.replace({"experimenter": saved("/old")})
    await ledger.copies.expire({"experimenter": 2})
    assert (ledger.left.removed, ledger.saves) == ([], 0)


async def test_a_sweep_removes_expired_recorded_copies_and_unrecorded_leftovers() -> None:
    ledger = Ledger("/mine", "/theirs-old", "/theirs-new", "/stray")
    old = START - timedelta(hours=30)
    ledger.copies.replace({"experimenter": saved("/mine")})
    others = OtherCopies(
        ({"experimenter": saved("/theirs-old", old)}, {"architect": saved("/theirs-new")})
    )
    await ledger.copies.sweep(others, {})
    assert ledger.left.removed == ["/theirs-old", "/stray"]
    assert ledger.copies.held == {"experimenter": saved("/mine")}


async def test_a_sweep_skips_expired_recorded_copies_already_gone() -> None:
    ledger = Ledger()
    others = OtherCopies(({"experimenter": saved("/gone", START - timedelta(hours=30))},))
    await ledger.copies.sweep(others, {})
    await ledger.copies.sweep(others, {})
    assert (ledger.left.removed, ledger.events) == ([], [])


async def test_a_sweep_says_why_an_expired_recorded_copy_cant_be_removed() -> None:
    ledger = Ledger("/theirs")
    ledger.left.failures["remove"] = TreeFailed("busy")
    others = OtherCopies(({"experimenter": saved("/theirs", START - timedelta(hours=30))},))
    await ledger.copies.sweep(others, {})
    message = "The copy at /theirs couldn't be removed and is left over: busy"
    assert ledger.events == [ErrorOccurred(code=GIT_FAILED, message=message)]


async def test_a_sweep_that_cant_list_the_copies_says_why_and_removes_none() -> None:
    ledger = Ledger("/stray")
    ledger.left.failures["leftovers"] = TreeFailed("unreadable")
    await ledger.copies.sweep(OtherCopies(), {})
    message = "Couldn't list the copies: unreadable"
    assert ledger.events == [ErrorOccurred(code=GIT_FAILED, message=message)]
    assert ledger.left.removed == []


async def test_keeping_sweeps_at_once_then_expires_the_sessions_copies_every_hour() -> None:
    ledger = Ledger("/stray", "/old")
    ledger.copies.replace({"experimenter": saved("/old")})
    swept = asyncio.Event()

    async def others() -> OtherCopies:
        swept.set()
        return OtherCopies()

    ttls: Mapping[str, float] = {"experimenter": 1}
    naps = Naps()
    keeping = asyncio.create_task(ledger.copies.keep(others, lambda: ttls, sleep=naps.sleep))
    await swept.wait()
    ledger.clock.move(2)
    await eventually(lambda: "/old" in ledger.left.removed)
    keeping.cancel()
    with pytest.raises(asyncio.CancelledError):
        await keeping
    assert ledger.left.removed == ["/stray", "/old"]
    assert naps.slept and set(naps.slept) == {timedelta(hours=1)}


async def test_a_trees_copies_are_those_it_lists_and_drops() -> None:
    tree = FakeTree()
    tree.copies_left = ["/work/copy-old"]
    copies = TreeCopies(tree)
    assert await copies.leftovers() == ["/work/copy-old"]
    await copies.remove("/work/copy-old")
    assert tree.copies_dropped == ["/work/copy-old"]


def test_each_roles_ttl_is_its_copy_ttl() -> None:
    assert copy_ttls(ROLES)["coder"] == 24


def record(session_id: str, copies: Recorded) -> SessionRecord:
    return SessionRecord(
        id=session_id, name=session_id, created=START, last_active=START, copies=dict(copies)
    )


async def test_the_other_saved_sessions_copies_are_read_from_the_store() -> None:
    mine = {"experimenter": saved("/mine")}
    theirs = {"experimenter": saved("/theirs")}
    store = FakeStore()
    store.saved += [record("s-1", mine), record("s-2", theirs)]
    store.broken["s-3"] = "broken"
    assert await saved_copies(store, "s-1") == OtherCopies((theirs,), complete=False)


async def test_the_copies_of_readable_sessions_are_all_known() -> None:
    store = FakeStore()
    store.saved += [record("s-1", {}), record("s-2", {"experimenter": saved("/theirs")})]
    assert await saved_copies(store, "s-1") == OtherCopies(({"experimenter": saved("/theirs")},))


async def test_no_store_records_no_copies_completely() -> None:
    assert await saved_copies(None, "s-1") == OtherCopies()


async def test_an_unlistable_store_records_no_copies_incompletely() -> None:
    failing = FakeStore()
    failing.list_failure = ReadFailed("locked database")
    assert await saved_copies(failing, "s-1") == OtherCopies(complete=False)


async def test_a_sweep_keeps_leftovers_when_a_store_cant_be_listed() -> None:
    ledger = Ledger("/theirs")
    failing = FakeStore()
    failing.list_failure = ReadFailed("locked database")
    await ledger.copies.sweep(await saved_copies(failing, "s-1"), {})
    assert ledger.left.removed == []


async def test_a_sweep_keeps_leftovers_but_expires_readable_copies_past_an_unreadable() -> None:
    ledger = Ledger("/unreadables", "/theirs-old")
    store = FakeStore()
    old = START - timedelta(hours=30)
    store.saved.append(record("s-2", {"experimenter": saved("/theirs-old", old)}))
    store.broken["s-3"] = "broken"
    await ledger.copies.sweep(await saved_copies(store, "s-1"), {"experimenter": 24})
    assert ledger.left.removed == ["/theirs-old"]
