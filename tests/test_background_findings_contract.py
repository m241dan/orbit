from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from orbit.agent.application.ports import BackgroundFindingStore, StoreFailed
from orbit.agent.external.sqlite_store import SqliteStore
from tests.agent_fakes import FakeBackgroundFindings
from tests.store_views import database

FIRST = datetime(2026, 12, 29, 9, 30, 15, 250000, tzinfo=UTC)
LATER = FIRST + timedelta(hours=2)
REFUSED = "boom"


@dataclass(frozen=True)
class Findings:
    """A store of reported findings, with a way to read when a key was reported and to make
    every write naming :data:`REFUSED` fail."""

    store: BackgroundFindingStore
    find_reported_at: Callable[[str, str, str], datetime | None]
    refuse: Callable[[], None]


def read_sqlite_reported_at(state: Path, workspace_id: str, set_name: str, key: str) -> datetime:
    with database(state) as connection:
        (reported_at,) = connection.execute(
            """SELECT reported_at FROM background_findings
            WHERE workspace_id = ? AND set_name = ? AND key = ?""",
            (workspace_id, set_name, key),
        ).fetchone()
    return datetime.fromisoformat(reported_at)


def refuse_sqlite_writes(state: Path) -> None:
    with database(state) as connection:
        for event, row in (("INSERT", "NEW"), ("DELETE", "OLD")):
            connection.execute(
                f"""CREATE TRIGGER refuse_{event.lower()} BEFORE {event} ON background_findings
                WHEN {row}.key = '{REFUSED}' BEGIN SELECT RAISE(ABORT, 'refused'); END"""
            )


def fake_findings() -> Findings:
    fake = FakeBackgroundFindings()

    def refuse() -> None:
        fake.failing_key = REFUSED

    return Findings(fake, lambda w, s, key: fake.reported[(w, s)].get(key), refuse)


@pytest.fixture(params=["fake", "sqlite"])
async def findings(request: pytest.FixtureRequest, state: Path) -> AsyncIterator[Findings]:
    if request.param == "fake":
        yield fake_findings()
        return
    store = await SqliteStore.open(state)
    yield Findings(
        store,
        lambda w, s, key: read_sqlite_reported_at(state, w, s, key),
        lambda: refuse_sqlite_writes(state),
    )
    await store.close()


async def test_marked_keys_list_for_their_workspace_and_set_only(findings: Findings) -> None:
    store = findings.store

    await store.mark_findings_reported("w1", "fuzz", ("a", "b"), FIRST)

    assert await store.list_reported_findings("w1", "fuzz") == {"a", "b"}
    assert await store.list_reported_findings("w1", "mutation") == frozenset()
    assert await store.list_reported_findings("w2", "fuzz") == frozenset()


async def test_a_key_marked_again_keeps_its_first_reported_time(findings: Findings) -> None:
    store = findings.store
    await store.mark_findings_reported("w1", "fuzz", ("a",), FIRST)

    await store.mark_findings_reported("w1", "fuzz", ("a", "b"), LATER)

    assert findings.find_reported_at("w1", "fuzz", "a") == FIRST
    assert findings.find_reported_at("w1", "fuzz", "b") == LATER


async def test_forgetting_keys_drops_them_and_skips_those_not_kept(findings: Findings) -> None:
    store = findings.store
    await store.mark_findings_reported("w1", "fuzz", ("a", "b"), FIRST)
    await store.mark_findings_reported("w1", "mutation", ("a",), FIRST)

    await store.forget_findings("w1", "fuzz", ("a", "z"))

    assert await store.list_reported_findings("w1", "fuzz") == {"b"}
    assert await store.list_reported_findings("w1", "mutation") == {"a"}


async def test_a_mark_that_fails_partway_records_none_of_its_keys(findings: Findings) -> None:
    findings.refuse()

    with pytest.raises(StoreFailed):
        await findings.store.mark_findings_reported("w1", "fuzz", ("a", REFUSED), FIRST)

    assert await findings.store.list_reported_findings("w1", "fuzz") == frozenset()


async def test_a_forget_that_fails_partway_forgets_none_of_its_keys(findings: Findings) -> None:
    store = findings.store
    await store.mark_findings_reported("w1", "fuzz", ("a", REFUSED), FIRST)
    findings.refuse()

    with pytest.raises(StoreFailed):
        await store.forget_findings("w1", "fuzz", ("a", REFUSED))

    assert await store.list_reported_findings("w1", "fuzz") == {"a", REFUSED}
