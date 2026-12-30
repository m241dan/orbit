import asyncio
import fcntl
import os
import sqlite3
import threading
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from orbit.agent.application.ports import IdentityStateFailed
from orbit.agent.domain.mounts import (
    RunKey,
    StateLayout,
    StateSeed,
    choose_conversation_binds,
    choose_state_binds,
    find_state_layout,
)
from orbit.agent.external import identity_homes
from orbit.agent.external.identity_homes import IdentityHomes
from tests.file_modes import read_mode
from tests.waiting import eventually, take_turns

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
    for directory in (state / "homes", root, root / "claude"):
        assert read_mode(directory) == 0o700


@pytest.mark.parametrize(("runtime", "names"), [("claude", ()), ("kiro", ("kiro-cli-db",))])
async def test_a_runtimes_state_holds_only_its_login_and_seeding_files(
    state: Path, own_home: Path, runtime: str, names: tuple[str, ...]
) -> None:
    root = Path(await IdentityHomes(state, own_home).prepare("orbit-agent", runtime))

    login = Path(find_state_layout(runtime).login).parts[0]
    assert sorted(path.name for path in (root / runtime).iterdir()) == sorted(
        {login, *names, *STATE_FILES}
    )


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


class SeenFlock:
    """``fcntl`` as identity homes use it, noting when an exclusive ``flock`` begins."""

    LOCK_EX = fcntl.LOCK_EX

    def __init__(self) -> None:
        self.locking = threading.Event()

    def flock(self, descriptor: int, operation: int) -> None:
        if operation == fcntl.LOCK_EX:
            self.locking.set()
        fcntl.flock(descriptor, operation)


async def test_a_seeding_waits_for_the_lock_and_then_finds_the_state_seeded(
    state: Path, own_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = SeenFlock()
    monkeypatch.setattr(identity_homes, "fcntl", seen)
    kiro = state / "homes" / "orbit-agent" / "kiro"
    kiro.mkdir(mode=0o700, parents=True)
    descriptor = os.open(kiro / ".seeding", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        preparing = asyncio.create_task(
            IdentityHomes(state, own_home).prepare("orbit-agent", "kiro")
        )

        await eventually(seen.locking.is_set)
        await take_turns()
        assert not preparing.done()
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


MARKER = "rm -rf owner-secret-7f3a"

HISTORY_TABLES = find_state_layout("kiro").seeds[0].left_out_tables

KEPT_TABLES = ("auth_kv", "state")


def make_kiro_login(directory: Path, tables: tuple[str, ...], logged: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "data.sqlite3"
    with closing(sqlite3.connect(path)) as database:
        database.execute(f"PRAGMA journal_mode={logged}")
        database.execute("PRAGMA wal_autocheckpoint=0")
        for table in tables:
            database.execute(f"CREATE TABLE {table} (key TEXT, value TEXT)")
            database.execute(f"INSERT INTO {table} VALUES (?, ?)", (table, f"{table} kept"))
        database.commit()
        for table in set(tables) & set(HISTORY_TABLES):
            database.execute(f"INSERT INTO {table} VALUES (?, ?)", ("command", MARKER))
        database.commit()
        database.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)
    return path


def count_rows(path: Path, table: str) -> int:
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as database:
        ((count,),) = database.execute(f"SELECT count(*) FROM {table}").fetchall()
        return int(count)


def read_rows(path: Path, table: str) -> list[tuple[str, str]]:
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as database:
        return [(key, value) for key, value in database.execute(f"SELECT * FROM {table}")]


def read_files(directory: Path, names: tuple[str, ...]) -> dict[str, tuple[bytes, int]]:
    return {
        name: (path.read_bytes(), path.stat().st_mtime_ns)
        for name in names
        if (path := directory / name).exists()
    }


def kiro_source(home: Path) -> Path:
    return home / ".local" / "share" / "kiro-cli"


@pytest.mark.parametrize("logged", ["WAL", "DELETE"])
async def test_kiros_copied_login_has_no_history_and_keeps_every_other_row(
    state: Path, empty_home: Path, logged: str
) -> None:
    source = make_kiro_login(kiro_source(empty_home), HISTORY_TABLES + KEPT_TABLES, logged)

    root = Path(await IdentityHomes(state, empty_home).prepare("orbit-agent", "kiro"))

    target = root / "kiro" / "kiro-cli-db" / "data.sqlite3"
    assert [count_rows(target, table) for table in HISTORY_TABLES] == [0, 0, 0]
    for table in KEPT_TABLES:
        assert read_rows(target, table) == read_rows(source, table)
        assert read_rows(target, table) == [(table, f"{table} kept")]


async def test_a_wal_source_still_logging_its_history_keeps_it_only_in_its_log(
    empty_home: Path,
) -> None:
    source = make_kiro_login(kiro_source(empty_home), HISTORY_TABLES + KEPT_TABLES, "WAL")

    assert MARKER.encode() not in source.read_bytes()
    assert MARKER.encode() in source.with_name("data.sqlite3-wal").read_bytes()


@pytest.mark.parametrize("logged", ["WAL", "DELETE"])
async def test_no_byte_of_a_deleted_row_is_left_beside_kiros_copied_login(
    state: Path, empty_home: Path, logged: str
) -> None:
    make_kiro_login(kiro_source(empty_home), HISTORY_TABLES + KEPT_TABLES, logged)

    root = Path(await IdentityHomes(state, empty_home).prepare("orbit-agent", "kiro"))

    database = root / "kiro" / "kiro-cli-db"
    assert sorted(path.name for path in database.iterdir()) == sorted(KIRO_FILES)
    for path in database.iterdir():
        assert MARKER.encode() not in path.read_bytes()


@pytest.mark.parametrize("logged", ["WAL", "DELETE"])
async def test_seeding_kiros_login_leaves_the_source_and_its_log_byte_for_byte(
    state: Path, empty_home: Path, logged: str
) -> None:
    source = make_kiro_login(kiro_source(empty_home), HISTORY_TABLES + KEPT_TABLES, logged)
    before = read_files(source.parent, KIRO_FILES[:2])

    await IdentityHomes(state, empty_home).prepare("orbit-agent", "kiro")

    assert read_files(source.parent, KIRO_FILES[:2]) == before


@pytest.mark.parametrize("tables", [KEPT_TABLES, ("history", "conversations", *KEPT_TABLES)])
async def test_a_kiro_login_missing_history_tables_still_seeds_keeping_its_rows(
    state: Path, empty_home: Path, tables: tuple[str, ...]
) -> None:
    make_kiro_login(kiro_source(empty_home), tables, "WAL")

    root = Path(await IdentityHomes(state, empty_home).prepare("orbit-agent", "kiro"))

    target = root / "kiro" / "kiro-cli-db" / "data.sqlite3"
    assert (root / "kiro" / ".seeded").exists()
    for table in KEPT_TABLES:
        assert read_rows(target, table) == [(table, f"{table} kept")]
    assert MARKER.encode() not in target.read_bytes()


async def test_a_sqlite_seed_naming_no_tables_keeps_every_tables_rows(
    state: Path, empty_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = make_kiro_login(empty_home / "db", HISTORY_TABLES + KEPT_TABLES, "WAL")
    layout = StateLayout(
        (), (), (), (), (StateSeed("db/data.sqlite3", "data.sqlite3", "sqlite"),), ""
    )
    monkeypatch.setattr(identity_homes, "find_state_layout", lambda runtime: layout)

    root = Path(await IdentityHomes(state, empty_home).prepare("orbit-agent", "other"))

    target = root / "other" / "data.sqlite3"
    for table in HISTORY_TABLES + KEPT_TABLES:
        assert read_rows(target, table) == read_rows(source, table)
    assert count_rows(target, "history") == 2


async def test_a_login_already_seeded_keeps_its_history_untouched(
    state: Path, empty_home: Path
) -> None:
    make_kiro_login(kiro_source(empty_home), KEPT_TABLES, "WAL")
    homes = IdentityHomes(state, empty_home)
    root = Path(await homes.prepare("orbit-agent", "kiro"))
    database = root / "kiro" / "kiro-cli-db"
    make_kiro_login(database, HISTORY_TABLES, "WAL")
    before = read_files(database, KIRO_FILES)

    await homes.prepare("orbit-agent", "kiro")

    assert read_files(database, KIRO_FILES) == before
    assert count_rows(database / "data.sqlite3", "history") == 2


async def test_a_scrub_that_fails_leaves_the_target_and_no_temporary_and_seeds_next_time(
    state: Path, empty_home: Path
) -> None:
    source = make_kiro_login(kiro_source(empty_home), HISTORY_TABLES + KEPT_TABLES, "DELETE")
    with closing(sqlite3.connect(source)) as guarding:
        guarding.execute(
            "CREATE TRIGGER keep BEFORE DELETE ON history BEGIN SELECT RAISE(ABORT, 'kept'); END"
        )
        guarding.commit()
    homes = IdentityHomes(state, empty_home)
    database = state / "homes" / "orbit-agent" / "kiro" / "kiro-cli-db"
    make_kiro_database(database, "none yet")
    before = (database / "data.sqlite3").read_bytes()

    with pytest.raises(IdentityStateFailed, match="orbit-agent's kiro state"):
        await homes.prepare("orbit-agent", "kiro")

    assert (database / "data.sqlite3").read_bytes() == before
    assert sorted(path.name for path in database.iterdir()) == sorted(KIRO_FILES)
    assert not (database.parent / ".seeded").exists()
    with closing(sqlite3.connect(source)) as dropping:
        dropping.execute("DROP TRIGGER keep")
        dropping.commit()
    await homes.prepare("orbit-agent", "kiro")
    assert count_rows(database / "data.sqlite3", "history") == 0
    assert (database.parent / ".seeded").exists()


OLD_SHARED_FILES = ("claude/projects/p/c.jsonl", "kiro/sessions/s.json")


def put_old_shared_files(state: Path) -> dict[Path, bytes]:
    root = state / "homes" / "orbit-agent"
    files = {root / name: f"made-up {name}".encode() for name in OLD_SHARED_FILES}
    for path, data in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return files


@pytest.mark.parametrize("runtime", ["claude", "kiro"])
async def test_a_conversation_folder_is_made_private_with_every_conversation_source(
    state: Path, own_home: Path, runtime: str
) -> None:
    homes = IdentityHomes(state, own_home)

    folder = Path(await homes.prepare_conversations("orbit-agent", runtime, "ws1", "planner"))

    conversations = state / "homes" / "orbit-agent" / "conversations"
    assert folder == conversations / "ws1" / "planner" / runtime
    directories = (conversations, conversations / "ws1", folder.parent, folder)
    sources = [Path(bind.source) for bind in choose_conversation_binds(str(folder), runtime, "/h")]
    assert sources
    for directory in (*directories, *sources):
        assert read_mode(directory) == 0o700
    assert not (state / "homes" / "orbit-agent" / runtime).exists()


async def test_a_runtime_orbit_doesnt_know_gets_only_its_conversation_folder(
    state: Path, own_home: Path
) -> None:
    homes = IdentityHomes(state, own_home)

    folder = Path(await homes.prepare_conversations("orbit-agent", "unknown", "ws1", "planner"))

    assert list(folder.iterdir()) == []


@pytest.mark.parametrize(
    ("workspace_id", "role"),
    [("../x", "planner"), ("a/b", "planner"), ("", "planner"), ("ws1", "..")],
)
async def test_a_workspace_or_role_that_isnt_one_path_segment_is_refused_making_nothing(
    state: Path, own_home: Path, workspace_id: str, role: str
) -> None:
    homes = IdentityHomes(state, own_home)

    with pytest.raises(IdentityStateFailed, match="one path segment"):
        await homes.prepare_conversations("orbit-agent", "claude", workspace_id, role)

    assert list(state.iterdir()) == []


async def test_racing_conversation_preparations_all_succeed(state: Path, own_home: Path) -> None:
    homes = IdentityHomes(state, own_home)

    folders = await asyncio.gather(
        *(homes.prepare_conversations("orbit-agent", "kiro", "ws1", "planner") for _ in range(8))
    )

    assert len(set(folders)) == 1
    assert read_mode(Path(folders[0]) / "sessions") == 0o700


async def test_a_conversation_folder_that_cant_be_made_fails_naming_it(
    state: Path, own_home: Path
) -> None:
    conversations = state / "homes" / "orbit-agent" / "conversations"
    conversations.parent.mkdir(parents=True)
    conversations.write_text("not a directory")

    with pytest.raises(IdentityStateFailed, match=r"orbit-agent's claude conversations in .*ws1"):
        await IdentityHomes(state, own_home).prepare_conversations(
            "orbit-agent", "claude", "ws1", "planner"
        )


async def test_preparing_leaves_the_old_shared_conversation_folders_as_they_were(
    state: Path, own_home: Path
) -> None:
    files = put_old_shared_files(state)
    root = state / "homes" / "orbit-agent"
    homes = IdentityHomes(state, own_home)

    for runtime in ("claude", "kiro"):
        await homes.prepare("orbit-agent", runtime)
        await homes.prepare_conversations("orbit-agent", runtime, "ws1", "planner")

    assert {path: path.read_bytes() for path in files} == files
    assert sorted(path.name for path in (root / "claude" / "projects").iterdir()) == ["p"]
    assert sorted(path.name for path in (root / "kiro" / "sessions").iterdir()) == ["s.json"]
    assert not (root / "kiro" / "session-index").exists()


RUN = RunKey("serve-1", "ws1", "agent-1")


@pytest.mark.parametrize("runtime", ["claude", "kiro"])
async def test_a_runs_conversation_folder_and_every_directory_above_it_are_private(
    state: Path, own_home: Path, runtime: str
) -> None:
    homes = IdentityHomes(state, own_home)

    folder = Path(await homes.prepare_run_conversation("orbit-agent", runtime, RUN))

    runs = state / "homes" / "orbit-agent" / "runs"
    assert folder == runs / "serve-1" / "ws1" / "agent-1" / runtime
    above = [folder.parents[index] for index in range(len(folder.relative_to(state).parts) - 1)]
    sources = [Path(bind.source) for bind in choose_conversation_binds(str(folder), runtime, "/h")]
    assert sources
    for directory in (folder, *above, *sources):
        assert read_mode(directory) == 0o700


@pytest.mark.parametrize(
    "run",
    [
        replace(RUN, workspace_id="../x"),
        replace(RUN, workspace_id="a/b"),
        replace(RUN, workspace_id=""),
        replace(RUN, run_id=".."),
        replace(RUN, run_id="a/b"),
        replace(RUN, orbit_id=""),
        replace(RUN, orbit_id=".."),
        replace(RUN, orbit_id="a/b"),
    ],
)
async def test_an_orbit_workspace_or_run_that_isnt_one_path_segment_is_refused_touching_nothing(
    state: Path, own_home: Path, run: RunKey
) -> None:
    homes = IdentityHomes(state, own_home)

    with pytest.raises(IdentityStateFailed, match="one path segment"):
        await homes.prepare_run_conversation("orbit-agent", "claude", run)
    with pytest.raises(IdentityStateFailed, match="one path segment"):
        await homes.remove_run_conversation("orbit-agent", run)

    assert list(state.iterdir()) == []


@pytest.mark.parametrize("orbit_id", ["", "..", "a/b"])
async def test_removing_the_runs_of_an_orbit_that_isnt_one_path_segment_is_refused_removing_nothing(
    state: Path, own_home: Path, orbit_id: str
) -> None:
    homes = IdentityHomes(state, own_home)
    run = Path(await homes.prepare_run_conversation("orbit-agent", "claude", RUN))

    with pytest.raises(IdentityStateFailed, match="one path segment"):
        await homes.remove_run_conversations("orbit-agent", orbit_id)

    assert run.is_dir()


async def test_a_runs_conversation_folder_that_cant_be_made_fails_naming_it(
    state: Path, own_home: Path
) -> None:
    runs = state / "homes" / "orbit-agent" / "runs"
    runs.parent.mkdir(parents=True)
    runs.write_text("not a directory")

    with pytest.raises(IdentityStateFailed, match=r"orbit-agent's kiro conversations in .*agent-1"):
        await IdentityHomes(state, own_home).prepare_run_conversation("orbit-agent", "kiro", RUN)


async def put_runs_and_planner(homes: IdentityHomes) -> tuple[Path, Path, Path, Path]:
    run = Path(await homes.prepare_run_conversation("orbit-agent", "claude", RUN))
    await homes.prepare_run_conversation("orbit-agent", "kiro", RUN)
    other = Path(
        await homes.prepare_run_conversation(
            "orbit-agent", "claude", replace(RUN, run_id="agent-2")
        )
    )
    elsewhere = Path(
        await homes.prepare_run_conversation(
            "orbit-agent", "claude", replace(RUN, orbit_id="chat-1")
        )
    )
    planner = Path(await homes.prepare_conversations("orbit-agent", "claude", "ws1", "planner"))
    for folder in (run, other, elsewhere, planner):
        (folder / "projects" / "turn").write_text("said")
    return run, other, elsewhere, planner


async def test_removing_a_runs_conversation_removes_it_for_every_runtime_and_nothing_else(
    state: Path, own_home: Path
) -> None:
    homes = IdentityHomes(state, own_home)
    run, other, elsewhere, planner = await put_runs_and_planner(homes)

    await homes.remove_run_conversation("orbit-agent", RUN)

    assert sorted(path.name for path in run.parents[1].iterdir()) == ["agent-2"]
    for folder in (other, elsewhere, planner):
        assert (folder / "projects" / "turn").read_text() == "said"


async def test_two_orbits_with_one_workspace_and_agent_id_keep_their_runs_apart(
    state: Path, own_home: Path
) -> None:
    homes = IdentityHomes(state, own_home)
    run, _, elsewhere, _ = await put_runs_and_planner(homes)

    await homes.remove_run_conversation("orbit-agent", replace(RUN, orbit_id="chat-1"))

    assert run != elsewhere
    assert not elsewhere.exists()
    assert (run / "projects" / "turn").read_text() == "said"


async def test_removing_an_orbits_runs_removes_its_folder_and_keeps_other_orbits_and_the_planners(
    state: Path, own_home: Path
) -> None:
    homes = IdentityHomes(state, own_home)
    _, _, elsewhere, planner = await put_runs_and_planner(homes)

    await homes.remove_run_conversations("orbit-agent", "serve-1")

    runs = state / "homes" / "orbit-agent" / "runs"
    assert sorted(path.name for path in runs.iterdir()) == ["chat-1"]
    assert (elsewhere / "projects" / "turn").read_text() == "said"
    assert (planner / "projects" / "turn").read_text() == "said"


async def test_removing_run_conversations_that_arent_there_is_no_error(
    state: Path, own_home: Path
) -> None:
    homes = IdentityHomes(state, own_home)

    await homes.remove_run_conversation("orbit-agent", RUN)
    await homes.remove_run_conversations("orbit-agent", "serve-1")

    assert list(state.iterdir()) == []


async def test_a_run_conversation_that_cant_be_removed_fails_naming_it(
    state: Path, own_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(directory: Path) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(identity_homes, "remove_moved_aside", refuse)
    homes = IdentityHomes(state, own_home)

    with pytest.raises(IdentityStateFailed, match=r"run conversations in .*ws1/agent-1"):
        await homes.remove_run_conversation("orbit-agent", RUN)
    with pytest.raises(IdentityStateFailed, match=r"run conversations in .*runs/serve-1"):
        await homes.remove_run_conversations("orbit-agent", "serve-1")


CHAT_RUN = replace(RUN, orbit_id="chat-1")


def put_dead_chats_runs(state: Path, orbit_id: str) -> Path:
    turn = state / "homes" / "orbit-agent" / "runs" / orbit_id / "ws1" / "agent-1" / "claude"
    turn.mkdir(parents=True)
    (turn / "turn").write_text("said")
    return turn.parents[2]


def is_held(path: Path) -> bool:
    descriptor = os.open(path, os.O_RDWR)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    finally:
        os.close(descriptor)
    return False


async def test_removing_dead_runs_removes_a_killed_chats_and_keeps_held_serves_and_planners(
    state: Path, own_home: Path
) -> None:
    dead = put_dead_chats_runs(state, "chat-killed")
    holds = state / "homes" / "orbit-agent" / "run-holds"
    live = IdentityHomes(state, own_home)
    run, _, elsewhere, planner = await put_runs_and_planner(live)

    await IdentityHomes(state, own_home).remove_dead_run_conversations("orbit-agent")

    assert not dead.exists()
    assert sorted(path.name for path in holds.iterdir()) == ["chat-1", "serve-1"]
    for folder in (run, elsewhere, planner):
        assert (folder / "projects" / "turn").read_text() == "said"


async def test_a_chats_runs_are_held_until_its_last_run_is_removed(
    state: Path, own_home: Path
) -> None:
    homes = IdentityHomes(state, own_home)
    hold = state / "homes" / "orbit-agent" / "run-holds" / "chat-1"
    other = replace(CHAT_RUN, run_id="agent-2")
    await homes.prepare_run_conversation("orbit-agent", "claude", CHAT_RUN)
    await homes.prepare_run_conversation("orbit-agent", "kiro", CHAT_RUN)
    await homes.prepare_run_conversation("orbit-agent", "claude", other)

    await homes.remove_run_conversation("orbit-agent", CHAT_RUN)
    held_with_one_left = is_held(hold)
    await homes.remove_run_conversation("orbit-agent", other)

    assert held_with_one_left
    assert not is_held(hold)
    await homes.remove_dead_run_conversations("orbit-agent")
    assert not (state / "homes" / "orbit-agent" / "runs" / "chat-1").exists()
    assert not hold.exists()


async def test_a_dead_chats_hold_file_without_runs_is_removed(state: Path, own_home: Path) -> None:
    holds = state / "homes" / "orbit-agent" / "run-holds"
    holds.mkdir(parents=True)
    (holds / "chat-gone").touch()

    await IdentityHomes(state, own_home).remove_dead_run_conversations("orbit-agent")

    assert list(holds.iterdir()) == []


async def test_removing_dead_runs_where_there_are_none_is_no_error_and_makes_nothing(
    state: Path, own_home: Path
) -> None:
    await IdentityHomes(state, own_home).remove_dead_run_conversations("orbit-agent")

    assert list(state.iterdir()) == []


async def test_dead_runs_that_cant_be_removed_fail_naming_where(
    state: Path, own_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(directory: Path) -> None:
        raise PermissionError(13, "Permission denied")

    dead = put_dead_chats_runs(state, "chat-killed")
    monkeypatch.setattr(identity_homes, "remove_moved_aside", refuse)

    with pytest.raises(IdentityStateFailed, match=r"dead run conversations in .*orbit-agent"):
        await IdentityHomes(state, own_home).remove_dead_run_conversations("orbit-agent")

    assert dead.is_dir()
    assert not is_held(state / "homes" / "orbit-agent" / "run-holds" / "chat-killed")


async def test_a_hold_that_cant_be_locked_fails_and_lets_go_of_the_holds_taken(
    state: Path, own_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    put_dead_chats_runs(state, "chat-a")
    put_dead_chats_runs(state, "chat-b")
    locking = fcntl.flock
    calls: list[int] = []

    def fail_second(descriptor: int, operation: int) -> None:
        calls.append(descriptor)
        if len(calls) == 2:
            raise OSError(5, "Input/output error")
        locking(descriptor, operation)

    monkeypatch.setattr(fcntl, "flock", fail_second)

    with pytest.raises(IdentityStateFailed, match="Input/output error"):
        await IdentityHomes(state, own_home).remove_dead_run_conversations("orbit-agent")

    monkeypatch.setattr(fcntl, "flock", locking)
    holds = state / "homes" / "orbit-agent" / "run-holds"
    assert not any(is_held(holds / name) for name in ("chat-a", "chat-b"))


async def test_a_hold_file_removed_while_waiting_for_it_is_made_again_and_held(
    state: Path, own_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hold = state / "homes" / "orbit-agent" / "run-holds" / "chat-1"
    locking = fcntl.flock
    unlinked: list[Path] = []

    def remove_first(descriptor: int, operation: int) -> None:
        if not unlinked:
            hold.unlink()
            unlinked.append(hold)
        locking(descriptor, operation)

    monkeypatch.setattr(fcntl, "flock", remove_first)

    await IdentityHomes(state, own_home).prepare_run_conversation("orbit-agent", "claude", CHAT_RUN)

    monkeypatch.setattr(fcntl, "flock", locking)
    assert unlinked == [hold]
    assert is_held(hold)


async def test_a_hold_that_cant_be_made_fails_naming_it(state: Path, own_home: Path) -> None:
    holds = state / "homes" / "orbit-agent" / "run-holds"
    holds.parent.mkdir(parents=True)
    holds.write_text("not a directory")

    with pytest.raises(IdentityStateFailed, match=r"hold orbit-agent's run conversations by"):
        await IdentityHomes(state, own_home).prepare_run_conversation(
            "orbit-agent", "claude", CHAT_RUN
        )


async def test_two_identity_homes_of_one_process_share_an_orbits_hold(
    state: Path, own_home: Path
) -> None:
    first, second = IdentityHomes(state, own_home), IdentityHomes(state, own_home)
    hold = state / "homes" / "orbit-agent" / "run-holds" / "chat-1"
    other = replace(CHAT_RUN, workspace_id="ws2")
    await first.prepare_run_conversation("orbit-agent", "claude", CHAT_RUN)

    await asyncio.wait_for(second.prepare_run_conversation("orbit-agent", "claude", other), 5)
    await first.remove_run_conversation("orbit-agent", CHAT_RUN)
    held_with_one_left = is_held(hold)
    await second.remove_run_conversation("orbit-agent", other)

    assert held_with_one_left
    assert not is_held(hold)
