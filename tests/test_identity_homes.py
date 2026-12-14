"""Identity runtime states in a temp state directory: seeded once from orbit's own user's login
files, owner-only, with the originals left in place, and the binds' sources made."""

import os
import stat
from pathlib import Path

import pytest

from orbit.agent.application.ports import IdentityStateFailed
from orbit.agent.external.identity_homes import IdentityHomes

KIRO_FILES = ("data.sqlite3", "data.sqlite3-wal", "data.sqlite3-shm")


def mode(path: Path) -> int:
    """The permission bits of ``path``."""
    return stat.S_IMODE(path.stat().st_mode)


@pytest.fixture
def state(tmp_path: Path) -> Path:
    """An empty state directory."""
    path = tmp_path / "state"
    path.mkdir()
    return path


@pytest.fixture
def own_home(tmp_path: Path) -> Path:
    """Orbit's own user's home, logged in to both runtimes, with a Claude conversation."""
    home = tmp_path / "own"
    (home / ".claude" / "projects" / "p").mkdir(parents=True)
    (home / ".claude" / ".credentials.json").write_text('{"token": "claude"}')
    (home / ".claude" / "projects" / "p" / "c.jsonl").write_text("conversation")
    kiro = home / ".local" / "share" / "kiro-cli"
    kiro.mkdir(parents=True)
    for name in KIRO_FILES:
        (kiro / name).write_text(f"kiro {name}")
    (kiro / "node").write_text("runs")
    return home


async def test_claudes_login_is_copied_owner_only_and_the_original_left(
    state: Path, own_home: Path
) -> None:
    root = Path(await IdentityHomes(state, own_home).prepare("orbit-agent", "claude"))

    credentials = root / "claude" / ".credentials.json"
    assert root == state / "homes" / "orbit-agent"
    assert credentials.read_text() == '{"token": "claude"}'
    assert mode(credentials) == 0o600
    assert (own_home / ".claude" / ".credentials.json").read_text() == '{"token": "claude"}'
    for directory in (state / "homes", root, root / "claude", root / "claude" / "projects"):
        assert mode(directory) == 0o700


async def test_claudes_conversations_arent_copied(state: Path, own_home: Path) -> None:
    root = Path(await IdentityHomes(state, own_home).prepare("orbit-agent", "claude"))

    assert list((root / "claude" / "projects").iterdir()) == []


async def test_kiros_database_files_are_copied_owner_only_and_nothing_else(
    state: Path, own_home: Path
) -> None:
    root = Path(await IdentityHomes(state, own_home).prepare("orbit-agent", "kiro"))

    database = root / "kiro" / "kiro-cli-db"
    assert sorted(path.name for path in database.iterdir()) == sorted(KIRO_FILES)
    for name in KIRO_FILES:
        assert (database / name).read_text() == f"kiro {name}"
        assert mode(database / name) == 0o600
        assert (own_home / ".local" / "share" / "kiro-cli" / name).exists()
    assert sorted(path.name for path in (root / "kiro").iterdir()) == [
        "kiro-cli-db",
        "session-index",
        "sessions",
    ]
    assert mode(root / "kiro" / "sessions") == 0o700


async def test_a_second_use_copies_nothing(state: Path, own_home: Path) -> None:
    homes = IdentityHomes(state, own_home)
    root = Path(await homes.prepare("orbit-agent", "claude"))
    (own_home / ".claude" / ".credentials.json").write_text('{"token": "newer"}')

    await homes.prepare("orbit-agent", "claude")

    assert (root / "claude" / ".credentials.json").read_text() == '{"token": "claude"}'


async def test_a_missing_login_leaves_the_state_without_one(state: Path, tmp_path: Path) -> None:
    empty_home = tmp_path / "empty"
    empty_home.mkdir()

    root = Path(await IdentityHomes(state, empty_home).prepare("orbit-agent", "claude"))

    assert not (root / "claude" / ".credentials.json").exists()
    assert (root / "claude" / "projects").is_dir()


async def test_kiro_without_a_login_gets_empty_log_files_and_no_database(
    state: Path, tmp_path: Path
) -> None:
    empty_home = tmp_path / "empty"
    empty_home.mkdir()

    root = Path(await IdentityHomes(state, empty_home).prepare("orbit-agent", "kiro"))

    database = root / "kiro" / "kiro-cli-db"
    assert not (database / "data.sqlite3").exists()
    for name in KIRO_FILES[1:]:
        assert (database / name).read_bytes() == b""
        assert mode(database / name) == 0o600


async def test_a_login_appearing_later_is_seeded_over_the_empty_log_files(
    state: Path, own_home: Path, tmp_path: Path
) -> None:
    empty_home = tmp_path / "empty"
    empty_home.mkdir()
    await IdentityHomes(state, empty_home).prepare("orbit-agent", "kiro")

    root = Path(await IdentityHomes(state, own_home).prepare("orbit-agent", "kiro"))

    wal = root / "kiro" / "kiro-cli-db" / "data.sqlite3-wal"
    assert wal.read_text() == "kiro data.sqlite3-wal"


async def test_a_state_that_cant_be_made_fails_naming_the_identity(
    tmp_path: Path, own_home: Path
) -> None:
    state = tmp_path / "state"
    state.write_text("not a directory")

    with pytest.raises(IdentityStateFailed, match="orbit-agent's claude state"):
        await IdentityHomes(state, own_home).prepare("orbit-agent", "claude")


async def test_a_copy_that_fails_leaves_no_temporary_file(
    state: Path, own_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(source: object, target: object) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(os, "replace", refuse)

    with pytest.raises(IdentityStateFailed, match="Permission denied"):
        await IdentityHomes(state, own_home).prepare("orbit-agent", "claude")

    assert list((state / "homes" / "orbit-agent" / "claude").iterdir()) == []
