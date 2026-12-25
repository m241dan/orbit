import asyncio
import fcntl
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from orbit.agent.application.ports import IdentityStateFailed
from orbit.agent.domain.mounts import choose_state_binds
from orbit.agent.external.identity_homes import IdentityHomes
from tests.file_modes import read_mode
from tests.waiting import never_awaited

KIRO_FILES = ("data.sqlite3", "data.sqlite3-wal", "data.sqlite3-shm")

STATE_FILES = (".seeded", ".seeding")


def make_kiro_database(directory: Path, token: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(directory / "data.sqlite3")) as database:
        database.execute("PRAGMA journal_mode=WAL")
        database.execute("PRAGMA wal_autocheckpoint=0")
        database.execute("CREATE TABLE auth (token TEXT)")
        database.execute("INSERT INTO auth VALUES (?)", (token,))
        database.commit()
        database.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)


def read_kiro_tokens(directory: Path) -> list[str]:
    uri = f"{(directory / 'data.sqlite3').as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as database:
        return [token for (token,) in database.execute("SELECT token FROM auth")]


def assert_bind_sources_exist(root: Path, runtime: str) -> None:
    for bind in choose_state_binds(str(root), runtime, "/home/orbit-agent"):
        source = Path(bind.source)
        assert read_mode(source) == (0o700 if source.is_dir() else 0o600)


@pytest.fixture
def state(tmp_path: Path) -> Path:
    path = tmp_path / "state"
    path.mkdir()
    return path


@pytest.fixture
def own_home(tmp_path: Path) -> Path:
    home = tmp_path / "own"
    (home / ".claude" / "projects" / "p").mkdir(parents=True)
    (home / ".claude" / ".credentials.json").write_text('{"token": "claude"}')
    (home / ".claude" / "projects" / "p" / "c.jsonl").write_text("conversation")
    kiro = home / ".local" / "share" / "kiro-cli"
    make_kiro_database(kiro, "kiro")
    (kiro / "node").write_text("runs")
    return home


@pytest.fixture
def empty_home(tmp_path: Path) -> Path:
    home = tmp_path / "empty"
    home.mkdir()
    return home


async def test_claudes_login_is_copied_owner_only_and_the_original_left(
    state: Path, own_home: Path
) -> None:
    root = Path(await IdentityHomes(state, own_home).prepare("orbit-agent", "claude"))

    credentials = root / "claude" / ".credentials.json"
    assert root == state / "homes" / "orbit-agent"
    assert credentials.read_text() == '{"token": "claude"}'
    assert read_mode(credentials) == 0o600
    assert (own_home / ".claude" / ".credentials.json").read_text() == '{"token": "claude"}'
    for directory in (state / "homes", root, root / "claude", root / "claude" / "projects"):
        assert read_mode(directory) == 0o700


async def test_claudes_conversations_arent_copied(state: Path, own_home: Path) -> None:
    root = Path(await IdentityHomes(state, own_home).prepare("orbit-agent", "claude"))

    assert list((root / "claude" / "projects").iterdir()) == []


async def test_kiros_database_is_copied_whole_with_its_log_folded_in_and_nothing_else(
    state: Path, own_home: Path
) -> None:
    root = Path(await IdentityHomes(state, own_home).prepare("orbit-agent", "kiro"))

    database = root / "kiro" / "kiro-cli-db"
    assert sorted(path.name for path in database.iterdir()) == sorted(KIRO_FILES)
    assert read_kiro_tokens(database) == ["kiro"]
    for name in KIRO_FILES:
        assert read_mode(database / name) == 0o600
    assert (database / "data.sqlite3-wal").read_bytes() == b""
    assert read_kiro_tokens(own_home / ".local" / "share" / "kiro-cli") == ["kiro"]
    assert sorted(path.name for path in (root / "kiro").iterdir()) == sorted(
        ("kiro-cli-db", "session-index", "sessions", *STATE_FILES)
    )
    assert read_mode(root / "kiro" / "sessions") == 0o700
    assert read_mode(root / "kiro" / ".seeded") == 0o600


async def test_a_second_use_copies_nothing(state: Path, own_home: Path) -> None:
    homes = IdentityHomes(state, own_home)
    root = Path(await homes.prepare("orbit-agent", "claude"))
    (own_home / ".claude" / ".credentials.json").write_text('{"token": "newer"}')

    await homes.prepare("orbit-agent", "claude")

    assert (root / "claude" / ".credentials.json").read_text() == '{"token": "claude"}'


@pytest.mark.parametrize("runtime", ["claude", "kiro"])
async def test_a_missing_login_leaves_an_empty_login_and_every_bind_source(
    state: Path, empty_home: Path, runtime: str
) -> None:
    root = Path(await IdentityHomes(state, empty_home).prepare("orbit-agent", runtime))

    assert_bind_sources_exist(root, runtime)
    assert not (root / runtime / ".seeded").exists()


async def test_claude_without_a_login_gets_an_empty_credentials_file(
    state: Path, empty_home: Path
) -> None:
    root = Path(await IdentityHomes(state, empty_home).prepare("orbit-agent", "claude"))

    assert (root / "claude" / ".credentials.json").read_bytes() == b""
    assert (root / "claude" / "projects").is_dir()


async def test_kiro_without_a_login_gets_empty_database_files(
    state: Path, empty_home: Path
) -> None:
    root = Path(await IdentityHomes(state, empty_home).prepare("orbit-agent", "kiro"))

    for name in KIRO_FILES:
        assert (root / "kiro" / "kiro-cli-db" / name).read_bytes() == b""


async def test_claudes_login_appearing_later_is_seeded(
    state: Path, empty_home: Path, own_home: Path
) -> None:
    await IdentityHomes(state, empty_home).prepare("orbit-agent", "claude")

    root = Path(await IdentityHomes(state, own_home).prepare("orbit-agent", "claude"))

    assert (root / "claude" / ".credentials.json").read_text() == '{"token": "claude"}'


async def test_kiros_login_appearing_later_is_seeded_over_what_kiro_wrote_meanwhile(
    state: Path, empty_home: Path, own_home: Path
) -> None:
    root = Path(await IdentityHomes(state, empty_home).prepare("orbit-agent", "kiro"))
    database = root / "kiro" / "kiro-cli-db"
    make_kiro_database(database, "none yet")

    await IdentityHomes(state, own_home).prepare("orbit-agent", "kiro")

    assert read_kiro_tokens(database) == ["kiro"]
    assert (database / "data.sqlite3-wal").read_bytes() == b""


async def test_a_kiro_log_that_cant_be_read_fails_and_the_next_prepare_seeds(
    state: Path, own_home: Path
) -> None:
    wal = own_home / ".local" / "share" / "kiro-cli" / "data.sqlite3-wal"
    homes = IdentityHomes(state, own_home)
    wal.chmod(0)

    with pytest.raises(IdentityStateFailed, match="orbit-agent's kiro state"):
        await homes.prepare("orbit-agent", "kiro")

    wal.chmod(0o600)
    root = Path(await homes.prepare("orbit-agent", "kiro"))
    assert read_kiro_tokens(root / "kiro" / "kiro-cli-db") == ["kiro"]
    assert (root / "kiro" / ".seeded").exists()


@pytest.mark.parametrize("runtime", ["claude", "kiro"])
async def test_racing_prepares_all_succeed_with_the_layout_owner_only(
    state: Path, own_home: Path, runtime: str
) -> None:
    homes = IdentityHomes(state, own_home)

    roots = await asyncio.gather(*(homes.prepare("orbit-agent", runtime) for _ in range(8)))

    assert set(roots) == {str(state / "homes" / "orbit-agent")}
    assert_bind_sources_exist(Path(roots[0]), runtime)
    assert (Path(roots[0]) / runtime / ".seeded").exists()


async def test_a_seeding_waits_for_the_lock_and_then_finds_the_state_seeded(
    state: Path, own_home: Path
) -> None:
    kiro = state / "homes" / "orbit-agent" / "kiro"
    kiro.mkdir(mode=0o700, parents=True)
    descriptor = os.open(kiro / ".seeding", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        preparing = asyncio.create_task(
            IdentityHomes(state, own_home).prepare("orbit-agent", "kiro")
        )

        async def is_prepared() -> bool:
            return preparing.done()

        await never_awaited(is_prepared, window=0.5)
        make_kiro_database(kiro / "kiro-cli-db", "seeded meanwhile")
        (kiro / ".seeded").touch(mode=0o600)
    finally:
        os.close(descriptor)

    async with asyncio.timeout(5):
        await preparing

    database = kiro / "kiro-cli-db"
    assert read_kiro_tokens(database) == ["seeded meanwhile"]
    assert (database / "data.sqlite3-wal").read_bytes() != b""


async def test_a_runtime_orbit_doesnt_know_gets_only_its_directory(
    state: Path, own_home: Path
) -> None:
    root = Path(await IdentityHomes(state, own_home).prepare("orbit-agent", "unknown"))

    assert list((root / "unknown").iterdir()) == []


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

    assert [path.name for path in (state / "homes" / "orbit-agent" / "claude").iterdir()] == [
        ".seeding"
    ]


async def test_a_database_copy_that_fails_partway_leaves_no_temporary_file(
    state: Path, own_home: Path
) -> None:
    wal = own_home / ".local" / "share" / "kiro-cli" / "data.sqlite3-wal"
    wal.chmod(0)

    with pytest.raises(IdentityStateFailed, match="orbit-agent's kiro state"):
        await IdentityHomes(state, own_home).prepare("orbit-agent", "kiro")

    database = state / "homes" / "orbit-agent" / "kiro" / "kiro-cli-db"
    assert sorted(path.name for path in database.iterdir()) == sorted(KIRO_FILES[1:])


async def test_a_failure_with_no_code_fails_with_its_message(
    state: Path, own_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(source: object, target: object) -> None:
        raise OSError("boom")

    monkeypatch.setattr(os, "replace", refuse)

    with pytest.raises(IdentityStateFailed, match=r"orbit-agent's claude state in .*: boom$"):
        await IdentityHomes(state, own_home).prepare("orbit-agent", "claude")
