import asyncio
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from orbit import __version__
from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.ownership import WorkspaceOwner
from orbit.agent.domain.roles import Role
from orbit.agent.domain.sessions import SessionRecord
from orbit.agent.external.workspace_lock import WorkspaceLock
from orbit.agent.external.workspace_registry import WorkspaceRegistry
from orbit.cli import app
from orbit.cli.backend import Backend, Directories, open_backend, resolve_workspace, run_in_process
from orbit.cli.errors import exit_on, fail, read_configured, refuse
from tests.git_repo import init_repo
from tests.store_views import (
    SAVED,
    WHEN,
    open_view,
    store_threads,
)

runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == __version__


def test_exit_on_echoes_the_error_and_exits_2(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(typer.Exit) as exited, exit_on(KeyError, ValueError):
        raise ValueError("no good")
    assert exited.value.exit_code == 2
    assert exited.value.__suppress_context__
    assert capsys.readouterr().err == "no good\n"


def test_fail_echoes_the_message_to_stderr_and_exits_1(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(typer.Exit) as exited:
        fail("No good.")
    assert exited.value.exit_code == 1
    assert capsys.readouterr().err == "No good.\n"


def test_refuse_echoes_the_message_to_stderr_and_exits_2(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(typer.Exit) as exited:
        refuse("Not like that.")
    assert exited.value.exit_code == 2
    assert capsys.readouterr().err == "Not like that.\n"


def test_fail_hides_the_error_being_handled() -> None:
    with pytest.raises(typer.Exit) as exited:
        try:
            raise ValueError("no good")
        except ValueError:
            fail("No good.")
    assert exited.value.__suppress_context__


def test_exit_on_echoes_the_message_made_of_the_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(typer.Exit), exit_on(ValueError, message=lambda exc: f"Bad: {exc}!"):
        raise ValueError("no good")
    assert capsys.readouterr().err == "Bad: no good!\n"


def test_configured_gives_what_was_read() -> None:
    assert read_configured(lambda: 3) == 3


def test_configured_exits_2_saying_the_configuration_is_invalid(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def read() -> int:
        raise ConfigError("no port")

    with pytest.raises(typer.Exit) as exited:
        read_configured(read)
    assert exited.value.exit_code == 2
    assert capsys.readouterr().err == "Invalid orbit configuration: no port\n"


def test_exit_on_lets_other_errors_through(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(OSError, match="elsewhere"), exit_on(ValueError):
        raise OSError("elsewhere")
    assert capsys.readouterr().err == ""


def test_exit_on_does_nothing_without_an_error() -> None:
    with exit_on(ValueError):
        pass


@pytest.fixture(autouse=True)
def restore_cwd(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Each test starts in an empty directory, so chat never imports the sessions of the
    repository the tests run in."""
    start = tmp_path / "start"
    start.mkdir()
    monkeypatch.chdir(start)


async def saved_sessions(state: Path, workspace: Path, *ids: str) -> None:
    store = await open_view(state, workspace)
    try:
        for session_id in ids:
            await store.save(SessionRecord(id=session_id, name="x", created=WHEN, last_active=WHEN))
    finally:
        await store.close()


def backed_up_ids(path: Path) -> list[str]:
    with closing(sqlite3.connect(path)) as connection:
        rows = connection.execute("SELECT id FROM sessions ORDER BY id").fetchall()
    return [str(session_id) for (session_id,) in rows]


def test_db_backup_copies_the_database_for_the_owner_alone(state: Path, tmp_path: Path) -> None:
    asyncio.run(saved_sessions(state, tmp_path, "first", "second"))
    result = runner.invoke(app, ["db", "backup", "out.db"])

    assert result.exit_code == 0
    target = Path("out.db").absolute()
    assert str(target) in result.stdout
    assert target.stat().st_mode & 0o777 == 0o600
    assert backed_up_ids(target) == ["first", "second"]


def test_db_backup_takes_the_state_directory_option(tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    asyncio.run(saved_sessions(elsewhere, tmp_path, "abc"))
    result = runner.invoke(app, ["db", "backup", "out.db", "--state-dir", str(elsewhere)])

    assert result.exit_code == 0
    assert backed_up_ids(Path("out.db")) == ["abc"]


def test_db_backup_refuses_an_existing_file(state: Path, tmp_path: Path) -> None:
    asyncio.run(saved_sessions(state, tmp_path, "abc"))
    Path("out.db").write_text("mine")
    result = runner.invoke(app, ["db", "backup", "out.db"])

    assert result.exit_code == 2
    assert "already exists" in result.stderr
    assert "--force" in result.stderr
    assert Path("out.db").read_text() == "mine"


def test_db_backup_force_replaces_an_existing_file(state: Path, tmp_path: Path) -> None:
    asyncio.run(saved_sessions(state, tmp_path, "abc"))
    Path("out.db").write_text("mine")
    result = runner.invoke(app, ["db", "backup", "out.db", "--force"])

    assert result.exit_code == 0
    assert backed_up_ids(Path("out.db")) == ["abc"]


def test_db_backup_without_a_database_has_nothing_to_back_up(state: Path) -> None:
    result = runner.invoke(app, ["db", "backup", "out.db"])

    assert result.exit_code == 2
    assert "nothing to back up" in result.stderr
    assert not (state / "orbit.db").exists()
    assert not Path("out.db").exists()


def test_db_backup_that_fails_stops_with_the_reason(state: Path, tmp_path: Path) -> None:
    asyncio.run(saved_sessions(state, tmp_path, "abc"))
    result = runner.invoke(app, ["db", "backup", "missing/out.db"])

    assert result.exit_code == 2
    assert "Couldn't back up the database" in result.stderr
    assert store_threads() == []


@pytest.mark.parametrize("link", [False, True])
def test_db_backup_refuses_to_overwrite_the_database(
    state: Path, tmp_path: Path, link: bool
) -> None:
    asyncio.run(saved_sessions(state, tmp_path, "abc"))
    target = state / "orbit.db"
    if link:
        target = tmp_path / "link.db"
        target.symlink_to(state / "orbit.db")
    result = runner.invoke(app, ["db", "backup", str(target), "--force"])

    assert result.exit_code == 2
    assert "onto itself" in result.stderr
    assert backed_up_ids(state / "orbit.db") == ["abc"]


def test_db_backup_that_fails_keeps_the_file_it_would_have_replaced(
    monkeypatch: pytest.MonkeyPatch, state: Path, tmp_path: Path
) -> None:
    asyncio.run(saved_sessions(state, tmp_path, "abc"))
    Path("out.db").write_text("mine")
    monkeypatch.setattr("orbit.agent.external.sqlite_store.copy_to", failing_copy)
    result = runner.invoke(app, ["db", "backup", "out.db", "--force"])

    assert result.exit_code == 2
    assert "Couldn't back up the database" in result.stderr
    assert Path("out.db").read_text() == "mine"


def failing_copy(source: sqlite3.Connection, target: Path) -> None:
    raise sqlite3.OperationalError("disk I/O error")


def test_db_backup_while_another_orbit_has_the_database_open(state: Path, tmp_path: Path) -> None:
    async def backed_up_while_open() -> int:
        store = await open_view(state, tmp_path)
        try:
            await store.save(SAVED)
            result = await asyncio.to_thread(runner.invoke, app, ["db", "backup", "out.db"])
            return result.exit_code
        finally:
            await store.close()

    assert asyncio.run(backed_up_while_open()) == 0
    assert backed_up_ids(Path("out.db")) == ["abc"]


@pytest.fixture
def directories(tmp_path: Path) -> Directories:
    return Directories(init_repo(tmp_path / "project"), tmp_path / "state", tmp_path / "config")


FLAGS = Backend("opus", None, None, True, True, False, None)


def test_the_in_process_setup_holds_the_workspace_lock_while_its_block_runs(
    directories: Directories,
) -> None:
    with run_in_process(FLAGS, directories, pick_session=True, make=open_backend) as in_process:
        assert WorkspaceLock(directories.root / ".git" / "orbit").take() == WorkspaceOwner(
            pid=os.getpid()
        )
        assert in_process.owner is None
        registry = WorkspaceRegistry(in_process.store)
        found = asyncio.run(registry.find_or_register(str(directories.root))).workspace_id
        served = asyncio.run(registry.served())
    after = WorkspaceLock(directories.root / ".git" / "orbit")
    assert after.take() is None
    after.close()
    assert in_process.workspace_id == found and served == []


def test_the_in_process_plane_runs_no_background_test(directories: Directories) -> None:
    with run_in_process(FLAGS, directories, pick_session=True, make=open_backend) as in_process:
        plane = in_process.build()
        enabled = plane.background_tests
        asyncio.run(plane.close())

    assert enabled == "off"


def test_the_in_process_setup_leaves_the_current_directory_alone(
    directories: Directories,
) -> None:
    before = Path.cwd()
    with run_in_process(FLAGS, directories, pick_session=True, make=open_backend):
        assert Path.cwd() == before != directories.root
    assert Path.cwd() == before


def test_the_in_process_setup_lets_the_lock_go_and_closes_the_store_when_its_block_raises(
    directories: Directories,
) -> None:
    with (
        pytest.raises(RuntimeError, match="broken"),
        run_in_process(FLAGS, directories, pick_session=True, make=open_backend) as in_process,
    ):
        raise RuntimeError("broken")
    after = WorkspaceLock(directories.root / ".git" / "orbit")
    assert after.take() is None
    after.close()
    assert in_process.store._closed


def test_a_workspace_that_isnt_a_directory_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = tmp_path / "notes.txt"
    file.write_text("")

    with pytest.raises(typer.Exit) as raised:
        resolve_workspace(file)

    assert raised.value.exit_code == 2
    assert capsys.readouterr().err == f"Workspace {file} isn't a directory.\n"


def test_the_in_process_backend_rereads_the_planners_role_from_the_project_file(
    directories: Directories,
) -> None:
    project = directories.root / ".orbit"
    with run_in_process(FLAGS, directories, pick_session=True, make=open_backend) as in_process:
        (host,) = in_process.build()._hosts.values()
        assert host.agents is not None and host.agents.planner_role is not None
        read = host.agents.planner_role
        project.mkdir(exist_ok=True)
        (project / "config.toml").write_text('[roles.planner]\nmodel = "haiku"\n')
        reread = read()
        (project / "config.toml").write_text("[roles.planner]\nmodel = 3\n")
        invalid = read()

    assert isinstance(reread, Role) and reread.model == "haiku"
    assert isinstance(invalid, ConfigError)
