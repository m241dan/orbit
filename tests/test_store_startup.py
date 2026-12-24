from pathlib import Path

import pytest

from orbit.agent.application.recovery import RecoveryFailed
from orbit.agent.external import workspace_registry
from orbit.agent.external.repository import RepositoryUnreadable
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.agent.external.store_startup import OpenedStore, open_workspace_store
from tests.store_views import (
    logged,
    old_sessions,
    park,
    park_in_state,
    parked_notice,
    workspace_id_of,
)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A workspace outside git, so its orbit directory is ``.orbit`` in it."""
    path = tmp_path / "project"
    path.mkdir()
    return path


@pytest.fixture
def state(tmp_path: Path) -> Path:
    return tmp_path / "state"


async def park_in_repository(state: Path, root: Path, *seqs: int, session: str = "s1") -> Path:
    workspace_id = await workspace_id_of(state, root)
    return park(root / ".orbit" / "fallback" / f"{workspace_id}-{session}.jsonl", *seqs)


async def opened_notes(state: Path, root: Path) -> list[str]:
    store = await SqliteStore.open(state)
    try:
        return (await open_workspace_store(store, root, owned=True)).notes
    finally:
        await store.close()


async def test_the_store_is_opened_with_the_workspaces_fallback_files(
    state: Path, root: Path
) -> None:
    store = await SqliteStore.open(state)
    try:
        opened = await open_workspace_store(store, root, owned=True)
        assert isinstance(opened, OpenedStore)
        assert opened.notes == []
        workspace_id = opened.store.workspace_id
        assert opened.fallback.places("s1") == [
            state / "fallback" / f"{workspace_id}-s1.jsonl",
            root / ".orbit" / "fallback" / f"{workspace_id}-s1.jsonl",
        ]
    finally:
        await store.close()


async def test_old_session_files_are_left_alone_and_unnoted(state: Path, root: Path) -> None:
    sessions = old_sessions(root / ".orbit")

    assert await opened_notes(state, root) == []
    assert (sessions / "abc.json").exists()
    assert not (root / ".orbit" / "sessions.imported").exists()
    assert await logged(state, root) == []


async def test_a_fallback_file_named_without_its_workspace_is_left_unread(
    state: Path, root: Path
) -> None:
    path = park(root / ".orbit" / "fallback" / "s1.jsonl", 1)
    scoped = await park_in_repository(state, root, 2)

    assert await opened_notes(state, root) == [
        f"Recovered 1 event from {scoped.relative_to(root)} into the session's log."
    ]
    assert path.exists()
    assert await logged(state, root) == [parked_notice(2)]


async def test_a_moved_repository_re_attached_is_noted_first(
    monkeypatch: pytest.MonkeyPatch, state: Path, root: Path, tmp_path: Path
) -> None:
    monkeypatch.setattr(workspace_registry, "workspace_fingerprint", lambda path: f"{'a' * 40} ")
    old = tmp_path / "old"
    old.mkdir()
    old_id = await workspace_id_of(state, old)
    old.rmdir()
    store = await SqliteStore.open(state)
    try:
        opened = await open_workspace_store(store, root, owned=True)
    finally:
        await store.close()
    moved = f"Re-attached the sessions of {old}, which moved to {root}."
    assert opened.store.workspace_id == old_id and opened.notes == [moved]


async def test_each_recovered_file_holding_new_events_is_noted(state: Path, root: Path) -> None:
    outside = await park_in_state(state, root, 2, 1)
    await park_in_repository(state, root, session="s2")

    assert await opened_notes(state, root) == [
        f"Recovered 2 events from {outside} into the session's log."
    ]
    assert await logged(state, root) == [parked_notice(1), parked_notice(2)]


async def test_only_the_events_newly_stored_are_counted_in_the_note(
    state: Path, root: Path
) -> None:
    await park_in_state(state, root, 1, 2)
    await opened_notes(state, root)
    path = await park_in_state(state, root, 1, 2, 3)

    assert await opened_notes(state, root) == [
        f"Recovered 1 event from {path} into the session's log."
    ]
    assert not path.exists()


async def test_a_file_whose_events_are_all_stored_is_removed_without_a_note(
    state: Path, root: Path
) -> None:
    await park_in_state(state, root, 1, 2)
    await opened_notes(state, root)
    path = await park_in_state(state, root, 2, 1)

    assert await opened_notes(state, root) == []
    assert not path.exists()


async def test_a_parked_file_in_the_workspace_is_named_within_it(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    state = root / "state"
    path = await park_in_state(state, root, 1)

    assert await opened_notes(state, root) == [
        f"Recovered 1 event from {path.relative_to(root)} into the session's log."
    ]


async def test_a_failed_recovery_keeps_the_fallback_file(state: Path, root: Path) -> None:
    path = await park_in_repository(state, root)
    path.write_text("not an envelope\n")
    with pytest.raises(RecoveryFailed, match="Not JSON"):
        await opened_notes(state, root)

    assert path.exists()


async def opened_unowned(state: Path, root: Path) -> list[str]:
    store = await SqliteStore.open(state)
    try:
        return (await open_workspace_store(store, root, owned=False)).notes
    finally:
        await store.close()


async def test_an_orbit_not_owning_the_workspace_leaves_its_fallback_files(
    state: Path, root: Path
) -> None:
    outside = await park_in_state(state, root, 1)
    inside = await park_in_repository(state, root, 2, session="s2")

    assert await opened_unowned(state, root) == []
    assert outside.exists() and inside.exists()
    assert await logged(state, root) == []


async def test_recovering_later_imports_and_deletes_the_fallback_files_with_notes(
    state: Path, root: Path
) -> None:
    path = await park_in_repository(state, root, 2, 1)
    store = await SqliteStore.open(state)
    try:
        opened = await open_workspace_store(store, root, owned=False)
        assert await opened.recover() == [
            f"Recovered 2 events from {path.relative_to(root)} into the session's log."
        ]
    finally:
        await store.close()

    assert not path.exists()
    assert await logged(state, root) == [parked_notice(1), parked_notice(2)]


async def test_a_repository_git_cant_read_stops_the_opening(state: Path, root: Path) -> None:
    (root / ".git").write_text(f"gitdir: {root / 'nowhere'}\n")

    with pytest.raises(RepositoryUnreadable, match=r"not a git repository"):
        await opened_notes(state, root)
    assert not (root / ".orbit").exists()
