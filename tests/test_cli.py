import asyncio
import os
import pstats
import sqlite3
import subprocess
import sys
import threading
from collections.abc import Callable, Mapping
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx2
import pytest
import typer
from typer.testing import CliRunner

from orbit import __version__
from orbit.agent import (
    AddressingRuntime,
    CheckoutCoderTree,
    ClaudeCliRunner,
    ConfigError,
    ControlPlane,
    CredentialsFile,
    EnvironmentCredentials,
    GatewayLink,
    GitCheckouts,
    GitCoderTree,
    HostParts,
    HttpConnector,
    LayeredCredentials,
    Limits,
    McpHost,
    PlaneParts,
    Role,
    RunMounts,
    Setup,
    StdioConnector,
    TransportConnector,
    UsageApi,
    Verification,
    VerificationStep,
    WorkspaceHost,
    WorkspaceLock,
    WorkspaceOwner,
    WorkspaceRegistry,
    WorkspaceStore,
    file_names,
    list_changed_paths,
    read_planner_depths,
    write_workspace_tree,
)
from orbit.agent.application.ports import (
    AgentLauncher,
    HostPlace,
    Reply,
    Spawner,
    StepRunner,
    UsageSource,
)
from orbit.agent.application.run_mounts import MountSite
from orbit.agent.domain.containers import BindMount, name_orbit
from orbit.agent.domain.egress import MCP_PATH, REFUSED_PATH, EgressList
from orbit.agent.domain.habitat_settings import HabitatConfig
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.mounts import UPLOADS_TARGET, UploadsMount
from orbit.agent.domain.ownership import read_only_note
from orbit.agent.domain.reviews import ReviewLimits
from orbit.agent.domain.sessions import SessionRecord, Unreadable, default_name
from orbit.agent.domain.skills import SkillMapping
from orbit.agent.domain.usage import UsageUnavailable
from orbit.agent.domain.verification import CheckSet, StepPassed
from orbit.agent.external.checks import build_step_runner
from orbit.agent.external.container_spawner import ContainerSpawner
from orbit.agent.external.machine import read_machine
from orbit.agent.external.processes import HostSpawner
from orbit.agent.external.runner_client import RunnerClient
from orbit.agent.external.sqlite_schema import MIGRATIONS
from orbit.cli import app
from orbit.cli.backend import Backend, Directories, open_backend, run_in_process
from orbit.cli.errors import exit_on, read_configured
from orbit.cli.runtimes import build_runtimes
from orbit.protocol import (
    BUILT_IN_ROLE_NAMES,
    KNOWLEDGE_REVIEWERS,
    LENS_REVIEWERS,
    PLANNER,
    SUPER_LENS_REVIEWERS,
    SUPER_REVIEW,
    AddTask,
    Catalog,
    Event,
    Notice,
    Settings,
    Snapshot,
    TasksChanged,
    TaskSpec,
    decode_event,
)
from orbit.telemetry import AgentCollector
from orbit.tui.view.settings import tools_label
from tests.agent_fakes import (
    CLAUDE_MODELS,
    FakeTree,
    builds_habitat,
    detects_habitat,
    greeted,
    habitat_config_of,
    queued,
    send,
    sole,
    startup_of,
    store_of,
)
from tests.cli_fakes import LocalApp
from tests.conftest import OFFLINE
from tests.git_repo import git, init_repo
from tests.habitat_fakes import GATEWAY_URL, FakeBuildRuntime, is_gating
from tests.store_views import (
    SAVED,
    WHEN,
    held,
    legacy_sessions,
    logged,
    open_view,
    park_in_state,
    parked_notice,
    store_threads,
)
from tests.waiting import eventually_awaited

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


@pytest.fixture
def launched(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[WorkspaceHost]:
    def session(*args: Any, **kwargs: Any) -> WorkspaceHost:
        built = WorkspaceHost(*args, **kwargs)
        LocalApp.launched.append(built)
        LocalApp.threads.append(threading.current_thread().name)
        return built

    def plane(
        hosts: list[WorkspaceHost], usage: UsageSource | None, parts: PlaneParts
    ) -> ControlPlane:
        LocalApp.usage_sources.append(usage)
        return ControlPlane(hosts, usage, parts=parts)

    monkeypatch.setattr("orbit.cli.chat.OrbitApp", LocalApp)
    monkeypatch.setattr("orbit.cli.backend.WorkspaceHost", session)
    monkeypatch.setattr("orbit.cli.backend.ControlPlane", plane)
    LocalApp.launched = []
    LocalApp.threads = []
    LocalApp.usage_sources = []
    LocalApp.profile_dir = tmp_path / "profile"
    LocalApp.profiling = []
    LocalApp.during = None
    LocalApp.halted = None
    LocalApp.picks = []
    LocalApp.repositories = []
    return LocalApp.launched


@pytest.fixture(autouse=True)
def restore_cwd(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Each test starts in an empty directory, so chat never imports the sessions of the
    repository the tests run in."""
    start = tmp_path / "start"
    start.mkdir()
    monkeypatch.chdir(start)


@dataclass(frozen=True)
class Greeted:
    """What a chat's session publishes once greeted, before anything runs: its ``notices``."""

    notices: list[str]


@pytest.fixture
def greetings(launched: list[WorkspaceHost]) -> list[Greeted]:
    """What each chat's session publishes once greeted, while its app runs."""
    seen: list[Greeted] = []

    async def greet_it(session: WorkspaceHost) -> None:
        await greeted(session)
        events = queued(session)
        notices = [e.message for e in events if isinstance(e, Notice)]
        seen.append(Greeted(notices))

    LocalApp.during = greet_it
    return seen


def test_chat_works_in_the_current_directory_by_default(
    greetings: list[Greeted], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["chat"])

    assert result.exit_code == 0
    assert Path.cwd() == tmp_path.resolve()
    [greeting] = greetings
    assert f"Workspace: {tmp_path.resolve()}" in greeting.notices


@pytest.mark.parametrize("flag", ["-C", "--workspace"])
def test_chat_works_in_the_workspace_it_is_given(
    launched: list[WorkspaceHost],
    greetings: list[Greeted],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    flag: str,
) -> None:
    project = tmp_path / "project"
    (project / ".orbit").mkdir(parents=True)
    (project / ".orbit" / "config.toml").write_text("fix_attempts = 3\nmax_checks = 4\n")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    result = runner.invoke(app, ["chat", flag, str(project)])

    assert result.exit_code == 0
    # Chat stays where it was started: the workspace's root is passed to whatever needs it.
    assert Path.cwd() == elsewhere
    [session] = launched
    [greeting] = greetings
    # The project's own configuration is read, from the workspace, where agents work.
    assert session.agents is not None
    assert session.agents.limits == Limits(max_attempts=3, max_checks=4)
    assert session.agents.root == str(project.resolve())
    assert f"Workspace: {project.resolve()}" in greeting.notices


def test_chat_gives_agents_the_workspaces_skills_and_their_mappings(
    launched: list[WorkspaceHost], tmp_path: Path
) -> None:
    (tmp_path / "src").mkdir()
    house = tmp_path / ".orbit" / "skills" / "house"
    house.mkdir(parents=True)
    (house / "SKILL.md").write_text("---\nname: house\ndescription: Ours.\n---\n\nBe kind.\n")
    mapping = '[[skills]]\npaths = ["src"]\nuse = ["house"]\n'
    (tmp_path / ".orbit" / "config.toml").write_text(mapping)
    assert runner.invoke(app, ["chat", "-C", str(tmp_path)]).exit_code == 0
    [session] = launched
    assert session.agents is not None
    assert session.agents.skill_library.skills["house"].body == "Be kind.\n"
    assert "code-style" in session.agents.skill_library.skills
    assert session.agents.skill_mappings == (SkillMapping(paths=("src",), use=("house",)),)


def test_chat_tells_agents_this_machines_size(
    launched: list[WorkspaceHost], tmp_path: Path
) -> None:
    assert runner.invoke(app, ["chat", "-C", str(tmp_path)]).exit_code == 0
    [session] = launched
    assert session.agents is not None
    assert session.agents.machine == read_machine()


def test_a_workspace_inside_a_git_repository_is_its_top_level(
    launched: list[WorkspaceHost], greetings: list[Greeted], tmp_path: Path
) -> None:
    repo = tmp_path / "repo"
    sub = repo / "src" / "pkg"
    sub.mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    result = runner.invoke(app, ["chat", "-C", str(sub)])

    assert result.exit_code == 0
    [session] = launched
    [greeting] = greetings
    assert session.agents is not None
    assert session.agents.root == str(repo.resolve())
    assert isinstance(session.agents.tree, GitCoderTree)
    assert f"Workspace: {repo.resolve()}" in greeting.notices


def test_a_workspace_outside_git_is_used_as_given(
    launched: list[WorkspaceHost], tmp_path: Path
) -> None:
    plain = tmp_path / "plain" / "sub"
    plain.mkdir(parents=True)
    result = runner.invoke(app, ["chat", "-C", str(plain)])

    assert result.exit_code == 0
    [session] = launched
    assert session.agents is not None and session.agents.tree is None
    assert session.agents.root == str(plain.resolve())


def store_in(session: WorkspaceHost) -> WorkspaceStore:
    store = store_of(session)
    assert isinstance(store, WorkspaceStore)
    return store


async def stored_ids(state: Path, workspace: Path) -> list[str]:
    """The ids of the sessions saved in ``state`` for ``workspace``."""
    store = await open_view(state, workspace)
    try:
        return [stored.id for stored in await store.sessions()]
    finally:
        await store.close()


def test_chat_keeps_sessions_in_the_store_in_the_state_directory(
    launched: list[WorkspaceHost], state: Path, tmp_path: Path
) -> None:
    assert runner.invoke(app, ["chat", "-C", str(tmp_path)]).exit_code == 0

    [session] = launched
    assert store_in(session)._store.state_dir == state
    assert (state / "orbit.db").exists()
    # Only the workspace lock is kept in the workspace outside git.
    assert [p.name for p in (tmp_path / ".orbit").iterdir()] == ["workspace.lock"]
    assert store_threads() == []  # The store was closed once the app ended.


def adds_tasks(*prompts: str, before_last: Callable[[], None] = lambda: None) -> list[str]:
    """Have each chat's session given a task for each of ``prompts``, calling ``before_last``
    before the last, once the tasks before it are logged; the ids of the sessions, as they're
    given their tasks."""
    ids: list[str] = []

    async def add(session: WorkspaceHost) -> None:
        for n, prompt in enumerate(prompts, 1):
            if n == len(prompts):
                await logged_tasks(session, n - 1)
                before_last()
            await send(session, AddTask(task=TaskSpec(prompt=prompt)))
            queued(session)
        ids.append(session.saved_session.id)

    LocalApp.during = add
    return ids


async def logged_tasks(session: WorkspaceHost, count: int) -> None:
    """Wait until the latest task list the session logged in its store holds ``count`` tasks,
    as the log is written behind the events' delivery."""

    async def all_logged() -> bool:
        return not count or await logged_task_count(session) == count

    await eventually_awaited(all_logged, timeout=60)


async def logged_task_count(session: WorkspaceHost) -> int | None:
    """How many tasks the latest task list the session logged in its store holds; ``None``
    before it logged one."""
    events = await store_in(session).recent(session.saved_session.id, 100)
    lists = [len(e.payload.tasks) for e in events if isinstance(e.payload, TasksChanged)]
    return lists[-1] if lists else None


async def log_of(state: Path, workspace: Path, session_id: str) -> tuple[list[str], bool]:
    """The prompts on the latest task list the session ``session_id`` logged in the store in
    ``state`` for ``workspace``, and whether its log was trimmed."""
    store = await open_view(state, workspace)
    try:
        events = [e.payload for e in await store.recent(session_id, 100)]
        trimmed = await store.trimmed(session_id)
    finally:
        await store.close()
    tasks = [e for e in events if isinstance(e, TasksChanged)][-1].tasks
    return [task.task.prompt for task in tasks], trimmed


def unwritable_log(state: Path) -> Callable[[], None]:
    """What has the store in ``state`` refuse every event it's asked to log from then on."""

    def refuse() -> None:
        with closing(sqlite3.connect(state / "orbit.db", isolation_level=None)) as connection:
            connection.execute(
                "CREATE TRIGGER refuse BEFORE INSERT ON events"
                " BEGIN SELECT RAISE(ABORT, 'unwritable'); END"
            )

    return refuse


LONG = "x" * 2048


def test_chat_parks_unsaved_events_in_the_state_directory(
    launched: list[WorkspaceHost], state: Path, tmp_path: Path
) -> None:
    ids = adds_tasks("Saved, so its events are kept.", "parked", before_last=unwritable_log(state))
    assert runner.invoke(app, ["chat", "-C", str(tmp_path)]).exit_code == 0

    [session] = launched
    [session_id] = ids
    workspace_id = store_in(session).workspace_id
    parked = state / "fallback" / f"{workspace_id}-{session_id}.jsonl"
    events = [decode_event(line) for line in parked.read_text().splitlines()]
    assert any(
        e is not None and isinstance(e.payload, TasksChanged) and len(e.payload.tasks) == 2
        for e in events
    )


def test_the_state_directory_option_wins_over_the_environment(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["chat", "--state-dir", "elsewhere"]).exit_code == 0

    [session] = launched
    assert store_in(session)._store.state_dir == tmp_path / "elsewhere"
    assert (tmp_path / "elsewhere" / "orbit.db").exists()


def test_without_a_user_config_chat_keeps_long_text_whole_and_logs_untrimmed(
    launched: list[WorkspaceHost], tmp_path: Path
) -> None:
    ids = adds_tasks(LONG)
    assert runner.invoke(app, ["chat"]).exit_code == 0

    [session_id] = ids
    workspace = (tmp_path / "start").resolve()
    assert asyncio.run(log_of(tmp_path / "state", workspace, session_id)) == ([LONG], False)


def test_chat_without_a_user_config_writes_none(
    launched: list[WorkspaceHost], config_dir: Path
) -> None:
    assert runner.invoke(app, ["chat"]).exit_code == 0

    assert not (config_dir / "config.toml").exists()


def test_chat_cuts_long_text_as_the_storage_settings_in_the_config_directory_say(
    launched: list[WorkspaceHost], config_dir: Path, state: Path, tmp_path: Path
) -> None:
    config_dir.mkdir()
    (config_dir / "config.toml").write_text("[storage]\ntool_output_kb = 1\n\n[server]\n")
    ids = adds_tasks(LONG)
    assert runner.invoke(app, ["chat"]).exit_code == 0

    [session_id] = ids
    [prompt], _ = asyncio.run(log_of(state, (tmp_path / "start").resolve(), session_id))
    assert prompt != LONG
    assert len(prompt) < len(LONG)


def test_chat_trims_the_log_as_the_storage_settings_in_the_config_directory_say(
    launched: list[WorkspaceHost], config_dir: Path, state: Path, tmp_path: Path
) -> None:
    config_dir.mkdir()
    (config_dir / "config.toml").write_text("[storage]\ntool_output_kb = 0\nsession_log_mb = 1\n")
    big = "x" * 400_000  # The second task list logs both, taking the log over 1 MB.
    ids = adds_tasks(big, big)
    assert runner.invoke(app, ["chat"]).exit_code == 0

    [session_id] = ids
    prompts, trimmed = asyncio.run(log_of(state, (tmp_path / "start").resolve(), session_id))
    assert prompts == [big, big]
    assert trimmed


def test_the_config_directory_option_wins_over_the_environment(
    launched: list[WorkspaceHost], state: Path, tmp_path: Path
) -> None:
    (tmp_path / "start" / "mine").mkdir()
    (tmp_path / "start" / "mine" / "config.toml").write_text("[storage]\ntool_output_kb = 1\n")
    workspace = tmp_path / "project"
    workspace.mkdir()
    ids = adds_tasks(LONG)
    # A relative directory is taken from where orbit started, not the workspace.
    result = runner.invoke(app, ["chat", "--config-dir", "mine", "-C", str(workspace)])

    assert result.exit_code == 0
    [session_id] = ids
    [prompt], _ = asyncio.run(log_of(state, workspace.resolve(), session_id))
    assert prompt != LONG


@pytest.mark.parametrize(
    ("line", "key"),
    [
        ("tool_output = 3", "storage.tool_output"),
        ("tool_output_kb = -1", "storage.tool_output_kb"),
        ('tool_output_kb = "64"', "storage.tool_output_kb"),
    ],
)
def test_an_invalid_storage_setting_stops_chat_naming_the_file_and_the_key(
    launched: list[WorkspaceHost], config_dir: Path, line: str, key: str
) -> None:
    config_dir.mkdir()
    path = config_dir / "config.toml"
    path.write_text(f"[storage]\n{line}\n")
    result = runner.invoke(app, ["chat"])

    assert result.exit_code == 2
    assert f"Invalid orbit configuration: {path}: {key}: " in result.stderr
    assert launched == []


@pytest.mark.parametrize(
    ("line", "key"),
    [
        ("foo = 1", "habitats.foo"),
        ('enabled = "yes"', "habitats.enabled"),
        ('runner = "http://x"', "habitats.runner"),
    ],
)
def test_an_invalid_habitat_setting_stops_chat_naming_the_file_and_the_key(
    launched: list[WorkspaceHost], config_dir: Path, line: str, key: str
) -> None:
    config_dir.mkdir()
    path = config_dir / "config.toml"
    path.write_text(f"[habitats]\n{line}\n")
    result = runner.invoke(app, ["chat"])

    assert result.exit_code == 2
    assert f"Invalid orbit configuration: {path}: {key}: " in result.stderr
    assert launched == []


def test_chat_imports_an_older_orbits_session_files(
    greetings: list[Greeted], repo: Path, state: Path
) -> None:
    legacy_sessions(repo / ".git" / "orbit")
    # Without verification steps, nothing queued as it opens saves the new session too.
    assert runner.invoke(app, ["chat", "-C", str(repo)]).exit_code == 0

    assert asyncio.run(stored_ids(state, repo)) == ["abc"]
    assert (repo / ".git" / "orbit" / "sessions.imported" / "abc.json").exists()
    assert not (repo / ".git" / "orbit" / "sessions").exists()
    [greeting] = greetings
    assert greeting.notices[-1:] == [
        "Imported 1 saved session from .git/orbit/sessions; the old folder is now"
        " sessions.imported."
    ]


@dataclass(frozen=True)
class Order:
    """Where the Snapshot and each notice came in what a chat's session published first."""

    snapshot: int
    notices: dict[str, int]


@pytest.fixture
def orders(launched: list[WorkspaceHost]) -> list[Order]:
    """Where the Snapshot and the notices come in what each chat's session publishes first."""
    seen: list[Order] = []

    async def greet_it(session: WorkspaceHost) -> None:
        await greeted(session)
        events = queued(session)
        snapshot = next(n for n, event in enumerate(events) if isinstance(event, Snapshot))
        notices = {e.message: n for n, e in enumerate(events) if isinstance(e, Notice)}
        seen.append(Order(snapshot, notices))

    LocalApp.during = greet_it
    return seen


def test_chat_recovers_parked_events_and_notes_it_after_the_snapshot(
    orders: list[Order], state: Path, tmp_path: Path
) -> None:
    path = asyncio.run(park_in_state(state, tmp_path.resolve(), 2, 1))
    assert runner.invoke(app, ["chat", "-C", str(tmp_path)]).exit_code == 0

    assert asyncio.run(logged(state, tmp_path.resolve())) == [parked_notice(1), parked_notice(2)]
    assert not path.exists()
    [order] = orders
    shown = path.relative_to(tmp_path)  # The state directory is in the workspace here.
    note = f"Recovered 2 events from {shown} into the session's log."
    assert order.notices[note] > order.snapshot


def test_a_parked_file_that_cant_be_read_stops_chat_naming_it(
    launched: list[WorkspaceHost], state: Path, tmp_path: Path
) -> None:
    path = asyncio.run(park_in_state(state, tmp_path.resolve(), 1))
    path.write_text("not an envelope\n")
    result = runner.invoke(app, ["chat", "-C", str(tmp_path)])

    assert result.exit_code == 2
    assert f"Couldn't recover the events parked in {path}: Not JSON" in result.stderr
    assert launched == []
    assert store_threads() == []
    assert path.exists()


def test_a_database_newer_than_orbit_stops_chat(
    launched: list[WorkspaceHost], state: Path, tmp_path: Path
) -> None:
    state.mkdir()
    with closing(sqlite3.connect(state / "orbit.db", isolation_level=None)) as connection:
        connection.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
        connection.execute("INSERT INTO schema_version (version) VALUES (99)")
    result = runner.invoke(app, ["chat", "-C", str(tmp_path)])

    assert result.exit_code == 2
    assert f"has schema version 99, newer than this orbit's {len(MIGRATIONS)}" in result.output
    assert launched == []
    assert store_threads() == []


def test_old_sessions_another_orbit_has_open_stop_chat(
    launched: list[WorkspaceHost], state: Path, tmp_path: Path
) -> None:
    sessions = legacy_sessions(tmp_path / ".orbit")
    with held(sessions / "abc.lock"):
        result = runner.invoke(app, ["chat", "-C", str(tmp_path)])

    assert result.exit_code == 2
    assert "an orbit still has a session there open" in result.output
    assert launched == []
    assert store_threads() == []
    assert (sessions / "abc.json").exists()
    assert asyncio.run(stored_ids(state, tmp_path)) == []


def test_two_orbits_with_one_state_directory_cant_open_one_session_at_once(
    launched: list[WorkspaceHost], state: Path, tmp_path: Path
) -> None:
    taken: list[bool] = []

    async def open_twice(session: WorkspaceHost) -> None:
        taken.append(await store_in(session).acquire("abc"))
        other = await open_view(state, tmp_path.resolve())
        try:
            taken.append(await other.acquire("abc"))
        finally:
            await other.close()

    LocalApp.during = open_twice
    assert runner.invoke(app, ["chat", "-C", str(tmp_path)]).exit_code == 0
    assert taken == [True, False]


def test_a_session_saved_opens_again_after_a_restart(
    launched: list[WorkspaceHost], tmp_path: Path
) -> None:
    loaded: list[SessionRecord | Unreadable] = []

    async def save(session: WorkspaceHost) -> None:
        await store_in(session).save(SAVED)

    async def load(session: WorkspaceHost) -> None:
        loaded.append(await store_in(session).load("abc"))

    for during in (save, load):
        LocalApp.during = during
        assert runner.invoke(app, ["chat", "-C", str(tmp_path)]).exit_code == 0
    assert loaded == [SAVED]


def test_a_missing_workspace_stops_chat(launched: list[WorkspaceHost], tmp_path: Path) -> None:
    before = Path.cwd()
    result = runner.invoke(app, ["chat", "-C", str(tmp_path / "nowhere")])

    assert result.exit_code == 2
    assert "doesn't exist" in result.output
    assert Path.cwd() == before
    assert launched == []


def test_a_workspace_that_is_a_file_stops_chat(
    launched: list[WorkspaceHost], tmp_path: Path
) -> None:
    file = tmp_path / "notes.txt"
    file.write_text("hi\n")
    result = runner.invoke(app, ["chat", "--workspace", str(file)])

    assert result.exit_code == 2
    assert "isn't a directory" in result.output
    assert launched == []


def test_chat_builds_the_backend_on_its_own_thread(launched: list[WorkspaceHost]) -> None:
    assert runner.invoke(app, ["chat"]).exit_code == 0

    assert len(launched) == 1
    assert LocalApp.threads == ["orbit-backend"]


def test_chat_runs_tui_against_claude_cli(launched: list[WorkspaceHost]) -> None:
    result = runner.invoke(app, ["chat"])

    assert result.exit_code == 0
    [session] = launched
    assert session.agents is not None
    assert isinstance(session.agents.launcher(PLANNER), ClaudeCliRunner)
    assert list(session.agents.launchers) == ["claude"]
    assert session.settings == Settings()
    assert session.pinned == ()
    claude = session.agents.models["claude"]
    assert claude == CLAUDE_MODELS


def test_chat_gives_its_agents_the_aliases_the_user_config_adds(
    launched: list[WorkspaceHost], config_dir: Path
) -> None:
    config_dir.mkdir()
    (config_dir / "config.toml").write_text('[runtimes.claude.models]\nfast = "claude-haiku-5-5"\n')
    assert runner.invoke(app, ["chat"]).exit_code == 0

    [session] = launched
    assert session.agents is not None
    assert session.agents.launch_model(PLANNER, "fast") == "claude-haiku-5-5"


def test_aliases_for_a_runtime_this_version_doesnt_know_stop_chat_naming_the_file(
    launched: list[WorkspaceHost], config_dir: Path
) -> None:
    config_dir.mkdir()
    path = config_dir / "config.toml"
    path.write_text('[runtimes.nope.models]\nfast = "nope-1"\n')
    result = runner.invoke(app, ["chat"])

    assert result.exit_code == 2
    assert f"{path}: runtimes.nope: this version of orbit knows the runtimes claude, kiro." in (
        result.stderr
    )
    assert launched == []


def test_chat_has_the_user_pick_a_session_at_startup(
    greetings: list[Greeted], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["chat"]).exit_code == 0

    assert len(greetings) == 1
    assert LocalApp.picks == [True]
    assert LocalApp.repositories == [str(tmp_path.resolve())]


def test_chat_new_starts_a_new_session_named_for_the_time(
    launched: list[WorkspaceHost],
    greetings: list[Greeted],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["chat", "--new"]).exit_code == 0

    [session] = launched
    assert len(greetings) == 1
    assert LocalApp.picks == [False]
    assert session.saved_session.name == default_name(session.saved_session.created)


def test_chat_name_starts_a_new_session_with_that_name(
    launched: list[WorkspaceHost],
    greetings: list[Greeted],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["chat", "--name", "auth rework"]).exit_code == 0

    [session] = launched
    assert len(greetings) == 1
    assert LocalApp.picks == [False]
    assert session.saved_session.name == "auth rework"


def test_chat_accepts_model_and_workspace_level(launched: list[WorkspaceHost]) -> None:
    result = runner.invoke(app, ["chat", "--model", "opus", "--tools", "shell"])

    assert result.exit_code == 0
    [session] = launched
    assert session.settings == Settings(model="opus", workspace_level="shell")
    assert session.pinned == ("model", "workspace_level")


def test_chat_pins_only_the_settings_given(launched: list[WorkspaceHost]) -> None:
    result = runner.invoke(app, ["chat", "--tools", "none"])

    assert result.exit_code == 0
    [session] = launched
    assert session.settings == Settings(workspace_level="none")
    assert session.pinned == ("workspace_level",)


def test_chat_takes_a_level_without_web(launched: list[WorkspaceHost]) -> None:
    result = runner.invoke(app, ["chat", "--tools", "write", "--no-web"])

    assert result.exit_code == 0
    [session] = launched
    assert session.settings == Settings(workspace_level="write", web=False)
    assert session.pinned == ("workspace_level", "web")
    assert tools_label(session.settings) == "write"


def test_chat_with_web_pins_only_web(launched: list[WorkspaceHost]) -> None:
    result = runner.invoke(app, ["chat", "--web"])

    assert result.exit_code == 0
    [session] = launched
    assert session.settings == Settings(web=True)
    assert session.pinned == ("web",)


@pytest.mark.parametrize("tools", ["sometimes", "full"])
def test_chat_rejects_unknown_workspace_levels(launched: list[WorkspaceHost], tools: str) -> None:
    result = runner.invoke(app, ["chat", "--tools", tools])

    assert result.exit_code == 2
    assert launched == []


def wired(verification: Verification) -> Verification:
    """How the CLI verifies tasks, with ``verification``'s step runner, which compares only by
    identity."""
    return Verification(
        verification.run_step, write_workspace_tree, changed_paths=list_changed_paths
    )


def test_chat_verifies_tasks_with_the_project_files_steps(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / ".orbit").mkdir()
    (tmp_path / ".orbit" / "config.toml").write_text(
        '[[verification.steps]]\nname = "Lint"\ncommand = ["ruff", "check"]\n'
    )
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["chat"])

    assert result.exit_code == 0
    [session] = launched
    # The checks run as processes; tasks that change no files in the working tree skip them.
    steps = (VerificationStep(name="Lint", command=("ruff", "check")),)
    assert session.verification == wired(session.verification)
    # Its step runner starts steps on the host.
    passing = VerificationStep(name="Pass", command=("true",))
    outcome = asyncio.run(session.verification.run_step(passing, str(tmp_path), HostPlace()))
    assert outcome == StepPassed("")
    assert session.agents is not None
    assert session.agents.checks.task_checks == steps


def test_chat_verifies_tasks_with_only_the_task_checks(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / ".orbit").mkdir()
    (tmp_path / ".orbit" / "config.toml").write_text(
        '[[verification.steps]]\nname = "A"\ncommand = ["a"]\n'
        '[[verification.steps]]\nname = "C"\ncommand = ["c"]\nset = "slow"\n'
        '[[verification.steps]]\nname = "B"\ncommand = ["b"]\n'
        '[triggers.slow]\non = "commits"\nchecks = "slow"\n'
    )
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["chat"])

    assert result.exit_code == 0
    [session] = launched
    # The startup check, run_check and the task brief all take the agents' task checks, which
    # the verifier asks for; the named sets, the agents' checks with them, run as their
    # triggers ask.
    steps = (VerificationStep("A", ("a",)), VerificationStep("B", ("b",)))
    slow = CheckSet("slow", (VerificationStep("C", ("c",), "slow"),))
    assert session.verification == wired(session.verification)
    assert session.agents is not None
    assert (session.agents.checks.task_checks, session.agents.checks.sets) == (steps, (slow,))


def test_chat_with_only_steps_in_sets_has_no_task_checks(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / ".orbit").mkdir()
    (tmp_path / ".orbit" / "config.toml").write_text(
        '[[verification.steps]]\nname = "C"\ncommand = ["c"]\nset = "slow"\n'
    )
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["chat"])

    assert result.exit_code == 0
    [session] = launched
    slow = CheckSet("slow", (VerificationStep("C", ("c",), "slow"),))
    assert session.verification == wired(session.verification)
    assert session.agents is not None
    assert (session.agents.checks.task_checks, session.agents.checks.sets) == ((), (slow,))


def test_chat_without_steps_verifies_nothing(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["chat"])

    assert result.exit_code == 0
    [session] = launched
    assert session.verification == wired(session.verification)
    assert session.agents is not None
    assert session.agents.checks.task_checks == ()


@pytest.mark.parametrize("flag", ["--no-verify", "--verify"])
def test_chat_refuses_the_removed_verify_flags_as_no_such_option(
    launched: list[WorkspaceHost], flag: str
) -> None:
    result = runner.invoke(app, ["chat", flag])

    assert result.exit_code == 2
    assert f"No such option: {flag}" in result.stderr
    assert launched == []


def test_chat_runs_tasks_through_agents_connected_over_mcp(launched: list[WorkspaceHost]) -> None:
    result = runner.invoke(app, ["chat"])

    assert result.exit_code == 0
    [session] = launched
    agents = session.agents
    assert agents is not None
    assert isinstance(agents.host, McpHost)
    assert isinstance(agents.launcher("coder"), ClaudeCliRunner)
    assert agents.limits == Limits(max_attempts=5)
    first, second = agents.new_token(), agents.new_token()
    assert first != second and len(first) >= 32
    assert agents.file_names is file_names


def test_chat_proxies_the_mcp_servers_started_in_the_state_directory_or_at_their_urls(
    launched: list[WorkspaceHost], state: Path, config_dir: Path, tmp_path: Path
) -> None:
    assert runner.invoke(app, ["chat", "-C", str(tmp_path)]).exit_code == 0

    [session] = launched
    assert session.agents is not None
    mcp = session.agents.mcp
    assert mcp is not None
    assert isinstance(mcp.connector, TransportConnector)
    assert isinstance(mcp.connector.stdio, StdioConnector)
    assert isinstance(mcp.connector.http, HttpConnector)
    assert isinstance(mcp.credentials, LayeredCredentials)
    assert isinstance(mcp.credentials.first, EnvironmentCredentials)
    assert isinstance(mcp.credentials.fallback, CredentialsFile)
    assert mcp.credentials.fallback.path == config_dir / "credentials.toml"
    assert mcp.folder == str(state / "mcp" / store_in(session).workspace_id)
    assert mcp.servers == {}


def test_chat_works_in_the_coder_tree_inside_a_git_repository(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("orbit.cli.backend.in_git_work_tree", lambda path: True)
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 0
    [session] = launched
    assert session.agents is not None
    assert isinstance(session.agents.tree, GitCoderTree)


@pytest.mark.parametrize(
    ("enabled", "kind"), [("true", CheckoutCoderTree), ("false", GitCoderTree)]
)
def test_chat_works_in_the_coder_checkout_only_when_habitats_are_enabled(
    launched: list[WorkspaceHost],
    monkeypatch: pytest.MonkeyPatch,
    config_dir: Path,
    enabled: str,
    kind: type[object],
) -> None:
    config_dir.mkdir()
    (config_dir / "config.toml").write_text(f"[habitats]\nenabled = {enabled}\n")
    monkeypatch.setattr("orbit.cli.backend.in_git_work_tree", lambda path: True)
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 0
    [session] = launched
    assert session.agents is not None
    assert isinstance(session.agents.tree, kind)
    mounts = session.agents.mounts
    if enabled == "true":
        assert isinstance(mounts, RunMounts)
        assert mounts.workspace_id == store_in(session).workspace_id
    else:
        assert mounts is None


@pytest.mark.parametrize("enabled", ["true", "false"])
def test_chat_fetches_pages_for_fetch_page_only_when_habitats_are_enabled(
    launched: list[WorkspaceHost],
    config_dir: Path,
    enabled: str,
) -> None:
    config_dir.mkdir()
    blocked = 'fetch_blocked = ["example.com"]'
    (config_dir / "config.toml").write_text(f"[habitats]\nenabled = {enabled}\n{blocked}\n")
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 0
    [session] = launched
    assert session.agents is not None
    pages = session.agents.pages
    if enabled == "true":
        assert pages is not None and pages.settings.fetch_blocked == ("example.com",)
    else:
        assert pages is None


@pytest.mark.parametrize("enabled", ["true", "false"])
def test_chat_with_habitats_enabled_reaches_contained_runs_through_the_gateway(
    launched: list[WorkspaceHost],
    monkeypatch: pytest.MonkeyPatch,
    config_dir: Path,
    enabled: str,
) -> None:
    config_dir.mkdir()
    (config_dir / "config.toml").write_text(
        f'[habitats]\nenabled = {enabled}\nmcp_listen = "127.0.0.2"\nmcp_upstream_host = "o"\n'
        'network = "allow-list"\n'
    )
    git(init_repo(Path.cwd()), "remote", "add", "origin", "https://git.example/x.git")
    runtime = FakeBuildRuntime()
    monkeypatch.setattr("orbit.cli.backend.RunnerClient", lambda socket: runtime)
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 0
    [session] = launched
    assert session.agents is not None
    host = session.agents.host
    assert isinstance(host, McpHost)
    if enabled == "true":
        assert host.listen == "127.0.0.2"
        gateway = session.agents.gateway
        assert isinstance(gateway, GatewayLink)
        assert asyncio.run(gateway.find_route("http://127.0.0.1:1/mcp")).url == GATEWAY_URL
        [target] = runtime.gateways
        assert (target.upstream_host, target.upstream_port, target.workspace_id) == (
            "o",
            1,
            store_in(session).workspace_id,
        )
        assert target.report_token
        assert asyncio.run(report_refusal(host, target.report_token)) == 204
        assert isinstance(target.egress, EgressList)
        assert "git.example" in target.egress.hosts
    else:
        assert host.listen is None
        assert session.agents.gateway is None


async def answer_nothing(token: str, tool: str, arguments: dict[str, Any]) -> Reply:
    return Reply("")


async def report_refusal(host: McpHost, token: str) -> int:
    """The status ``host``, started, answers a refusal the gateway's proxy reports with
    ``token``."""
    url = await host.start(answer_nothing)
    try:
        async with httpx2.AsyncClient() as http:
            answer = await http.post(
                url.replace(MCP_PATH, REFUSED_PATH),
                json={"client_address": "10.213.1.2", "host": "evil.example"},
                headers={"Authorization": f"Bearer {token}"},
            )
    finally:
        await host.stop()
    return answer.status_code


def test_chat_with_habitats_enabled_and_no_mcp_listen_serves_on_loopback_alone(
    launched: list[WorkspaceHost],
    monkeypatch: pytest.MonkeyPatch,
    config_dir: Path,
) -> None:
    config_dir.mkdir()
    (config_dir / "config.toml").write_text("[habitats]\nenabled = true\n")
    monkeypatch.setattr("orbit.cli.backend.in_git_work_tree", lambda path: True)
    monkeypatch.setattr("orbit.cli.backend.RunnerClient", lambda socket: FakeBuildRuntime())
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 0
    [session] = launched
    assert session.agents is not None
    host = session.agents.host
    assert isinstance(host, McpHost)
    assert host.listen is None


@pytest.mark.parametrize("enabled", [True, False])
def test_chat_gates_containers_on_the_runners_capacity_only_when_habitats_are_enabled(
    launched: list[WorkspaceHost],
    monkeypatch: pytest.MonkeyPatch,
    config_dir: Path,
    enabled: bool,
) -> None:
    config_dir.mkdir()
    (config_dir / "config.toml").write_text(f"[habitats]\nenabled = {str(enabled).lower()}\n")
    monkeypatch.setattr("orbit.cli.backend.in_git_work_tree", lambda path: True)
    runtime = FakeBuildRuntime()
    runtime.memory_capacity = convert_megabytes(4096)
    monkeypatch.setattr("orbit.cli.backend.RunnerClient", lambda socket: runtime)
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 0
    [session] = launched
    assert asyncio.run(is_gating(session.container_memory, convert_megabytes(4096))) is enabled


def test_chat_labels_its_runs_with_its_own_orbit_id(
    launched: list[WorkspaceHost],
    host_parts: list[HostParts],
    monkeypatch: pytest.MonkeyPatch,
    config_dir: Path,
    state: Path,
) -> None:
    config_dir.mkdir()
    (config_dir / "config.toml").write_text("[habitats]\nenabled = true\n")
    monkeypatch.setattr("orbit.cli.backend.in_git_work_tree", lambda path: True)
    runtime = FakeBuildRuntime()
    monkeypatch.setattr("orbit.cli.backend.RunnerClient", lambda socket: runtime)
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 0
    [session] = launched
    assert session.agents is not None and session.agents.containers is not None
    lock = Path.cwd() / ".orbit" / "workspace.lock"
    orbit_id = name_orbit("chat", str(state), str(lock))
    assert session._run_site is not None
    assert session._run_site.orbit_id == orbit_id
    assert [parts.orbit_id for parts in host_parts] == [orbit_id]


def run_chat_read_only(
    monkeypatch: pytest.MonkeyPatch, config_dir: Path, root: Path
) -> list[PlaneParts]:
    """Run a chat with habitats enabled over ``root``, whose lock another orbit holds; the
    parts of its control plane."""
    built: list[PlaneParts] = []

    def make(*args: Any, **kwargs: Any) -> PlaneParts:
        built.append(PlaneParts(*args, **kwargs))
        return built[-1]

    config_dir.mkdir(exist_ok=True)
    (config_dir / "config.toml").write_text("[habitats]\nenabled = true\n")
    monkeypatch.setattr("orbit.cli.backend.in_git_work_tree", lambda path: True)
    monkeypatch.setattr("orbit.cli.backend.RunnerClient", lambda socket: FakeBuildRuntime())
    monkeypatch.setattr("orbit.cli.backend.PlaneParts", make)
    owner = WorkspaceLock(root / ".orbit")
    owner.take()
    try:
        assert runner.invoke(app, ["chat", "-C", str(root)]).exit_code == 0
    finally:
        owner.close()
    return built


def test_a_read_only_chat_labels_its_runs_with_an_id_no_lock_holder_shares(
    launched: list[WorkspaceHost],
    host_parts: list[HostParts],
    monkeypatch: pytest.MonkeyPatch,
    config_dir: Path,
    tmp_path: Path,
) -> None:
    [plane] = run_chat_read_only(monkeypatch, config_dir, tmp_path)

    [session] = launched
    assert session.read_only
    assert session.agents is not None and session.agents.containers is not None
    lock = tmp_path / ".orbit" / "workspace.lock"
    holder = name_orbit("chat", str(tmp_path / "state"), str(lock))
    [parts] = host_parts
    assert session._run_site is not None
    assert session._run_site.orbit_id == parts.orbit_id == plane.orbit_id != holder
    assert plane.prune_containers is None
    assert plane.configure_registries is None


def test_two_read_only_chats_label_their_runs_with_ids_of_their_own(
    launched: list[WorkspaceHost],
    host_parts: list[HostParts],
    monkeypatch: pytest.MonkeyPatch,
    config_dir: Path,
    tmp_path: Path,
) -> None:
    run_chat_read_only(monkeypatch, config_dir, tmp_path)
    run_chat_read_only(monkeypatch, config_dir, tmp_path)

    first, second = host_parts
    assert first.orbit_id != second.orbit_id


def lay_out_uploads(root: Path, outside: Path, layout: str) -> None:
    """Give the workspace at ``root`` an uploads folder as ``layout`` says: ``real``, a
    ``symlinked-uploads`` folder or a ``symlinked-orbit`` directory, each link to a directory
    in ``outside``; or none, with no ``.orbit`` when ``missing``, and an ``.orbit`` without
    one when ``missing-uploads``."""
    (outside / "uploads").mkdir(parents=True)
    if layout == "missing":
        return
    if layout == "symlinked-orbit":
        (root / ".orbit").symlink_to(outside)
        return
    (root / ".orbit").mkdir()
    if layout == "real":
        (root / ".orbit" / "uploads").mkdir()
    elif layout == "symlinked-uploads":
        (root / ".orbit" / "uploads").symlink_to(outside / "uploads")


async def unheard(event: Event) -> None:
    """Publish nothing."""


async def planners_uploads_binds(mounts: RunMounts) -> list[BindMount]:
    """The binds of the uploads folder in the place ``mounts`` make for the planner."""
    site = MountSite(FakeTree(), unheard)
    planner = (UploadsMount(mounts.workspace_id, UPLOADS_TARGET),)
    async with mounts.materialize(planner, site, False) as place:
        return [bind for bind in place.binds if bind.target == UPLOADS_TARGET]


@pytest.mark.parametrize(
    "layout", ["real", "missing", "missing-uploads", "symlinked-uploads", "symlinked-orbit"]
)
def test_chat_with_habitats_enabled_binds_the_planners_uploads_unless_theyre_symlinked(
    launched: list[WorkspaceHost],
    monkeypatch: pytest.MonkeyPatch,
    config_dir: Path,
    tmp_path: Path,
    layout: str,
) -> None:
    config_dir.mkdir()
    (config_dir / "config.toml").write_text("[habitats]\nenabled = true\n")
    root = tmp_path / "project"
    root.mkdir()
    lay_out_uploads(root, tmp_path / "outside", layout)
    monkeypatch.chdir(root)
    monkeypatch.setattr("orbit.cli.backend.in_git_work_tree", lambda path: True)
    assert runner.invoke(app, ["chat"]).exit_code == 0
    [session] = launched
    assert session.agents is not None
    mounts = session.agents.mounts
    assert isinstance(mounts, RunMounts)
    binds = asyncio.run(planners_uploads_binds(mounts))
    uploads = BindMount(str(root / ".orbit" / "uploads"), UPLOADS_TARGET, "read-only")
    assert binds == ([] if layout.startswith("symlinked") else [uploads])
    assert (root / ".orbit" / "uploads").is_dir()


def test_chat_with_habitats_enabled_detects_the_habitat_the_project_configures(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, config_dir: Path, tmp_path: Path
) -> None:
    config_dir.mkdir()
    (config_dir / "config.toml").write_text("[habitats]\nenabled = true\n")
    (tmp_path / ".orbit").mkdir()
    (tmp_path / ".orbit" / "config.toml").write_text(
        '[habitat]\ndockerfile = "build/Containerfile"\ntarget = "dev"\n'
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("orbit.cli.backend.in_git_work_tree", lambda path: True)
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 0
    [session] = launched
    assert habitat_config_of(session) == HabitatConfig(
        dockerfile="build/Containerfile", target="dev"
    )


def test_chat_with_habitats_disabled_detects_no_habitat(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, config_dir: Path, tmp_path: Path
) -> None:
    config_dir.mkdir()
    (config_dir / "config.toml").write_text("[habitats]\nenabled = false\n")
    (tmp_path / ".orbit").mkdir()
    (tmp_path / ".orbit" / "config.toml").write_text('[habitat]\ndockerfile = "Containerfile"\n')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("orbit.cli.backend.in_git_work_tree", lambda path: True)
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 0
    [session] = launched
    assert not detects_habitat(session)


def test_chat_with_habitats_enabled_reads_through_the_coder_tree_it_built(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, config_dir: Path
) -> None:
    config_dir.mkdir()
    (config_dir / "config.toml").write_text("[habitats]\nenabled = true\n")
    monkeypatch.setattr("orbit.cli.backend.in_git_work_tree", lambda path: True)
    built: list[GitCoderTree] = []

    class RecordedTree(GitCoderTree):
        def __init__(self, root: str, setup: Setup | None = None) -> None:
            super().__init__(root, setup)
            built.append(self)

    monkeypatch.setattr("orbit.cli.backend.GitCoderTree", RecordedTree)
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 0
    [session] = launched
    assert session.agents is not None
    tree = session.agents.tree
    assert isinstance(tree, CheckoutCoderTree)
    [main] = built
    assert tree.setup is main.setup
    tree.use_setup(Setup(command=("true",)))
    assert main.setup == Setup(command=("true",))


def test_chat_with_habitats_enabled_works_in_place_outside_a_git_repository(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, config_dir: Path
) -> None:
    config_dir.mkdir()
    (config_dir / "config.toml").write_text("[habitats]\nenabled = true\n")
    monkeypatch.setattr("orbit.cli.backend.in_git_work_tree", lambda path: False)
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 0
    [session] = launched
    assert session.agents is not None and session.agents.tree is None


def test_chat_works_in_place_outside_a_git_repository(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("orbit.cli.backend.in_git_work_tree", lambda path: False)
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 0
    [session] = launched
    assert session.agents is not None and session.agents.tree is None


def test_chat_can_turn_the_coder_tree_off(launched: list[WorkspaceHost]) -> None:
    result = runner.invoke(app, ["chat", "--no-worktree"])
    assert result.exit_code == 0
    [session] = launched
    assert session.agents is not None and session.agents.tree is None


def test_chat_reads_roles_and_limits_from_the_project_file(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / ".orbit").mkdir()
    (tmp_path / ".orbit" / "config.toml").write_text(
        'fix_attempts = 2\n[roles.coder]\nmodel = "sonnet"\n'
    )
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 0
    [session] = launched
    assert session.agents is not None
    assert session.agents.limits == Limits(max_attempts=2)
    assert session.agents.roles["coder"].model == "sonnet"


def test_chat_gives_verification_the_project_files_fallback_fixes(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / ".orbit").mkdir()
    (tmp_path / ".orbit" / "config.toml").write_text("fix_attempts = 2\nfallback_fixes = 7\n")
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 0
    [session] = launched
    assert session.verification.fallback_fixes == 7
    assert session.agents is not None
    assert session.agents.limits == Limits(max_attempts=2)


def test_chat_sets_up_the_coder_tree_as_the_project_file_says(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / ".orbit").mkdir()
    (tmp_path / ".orbit" / "config.toml").write_text(
        '[setup]\ncommand = ["make", "deps"]\nwatch = ["deps.lock"]\n'
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("orbit.cli.backend.in_git_work_tree", lambda path: True)
    runner.invoke(app, ["chat"])
    [session] = launched
    assert session.agents is not None
    assert isinstance(session.agents.tree, GitCoderTree)
    assert session.agents.tree.setup == Setup(command=("make", "deps"), watch=("deps.lock",))


def planner_role_read_after(config: Path, text: str, launched: list[WorkspaceHost]) -> object:
    """The planner's role the chat's session reads again once ``config`` reads ``text``."""
    [session] = launched
    assert session.agents is not None and session.agents.planner_role is not None
    config.write_text(text)
    return session.agents.planner_role()


def test_chat_rereads_the_planners_role_from_the_project_file(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / ".orbit").mkdir()
    config = tmp_path / ".orbit" / "config.toml"
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["chat"]).exit_code == 0
    role = planner_role_read_after(config, '[roles.planner]\nmodel = "opus"\n', launched)
    assert isinstance(role, Role) and role.model == "opus"


def test_chat_takes_the_role_fields_the_user_config_sets_beneath_the_project_files(
    launched: list[WorkspaceHost], config_dir: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config_dir.mkdir()
    (config_dir / "config.toml").write_text(
        '[roles]\nmodel = "haiku"\n\n[roles.planner]\neffort = "max"\n'
    )
    (tmp_path / ".orbit").mkdir()
    (tmp_path / ".orbit" / "config.toml").write_text('[roles.coder]\nmodel = "sonnet"\n')
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["chat"]).exit_code == 0
    [session] = launched
    assert session.agents is not None
    roles = session.agents.roles
    assert (roles["coder"].model, roles["reviewer"].model) == ("sonnet", "haiku")
    assert roles[PLANNER].effort == "max"


def test_chat_rereads_the_planners_role_with_the_user_configs_fields(
    launched: list[WorkspaceHost], config_dir: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["chat"]).exit_code == 0
    config_dir.mkdir()
    text = '[roles.planner]\nmodel = "opus"\n'
    role = planner_role_read_after(config_dir / "config.toml", text, launched)
    assert isinstance(role, Role) and role.model == "opus"


def test_a_role_field_the_user_config_cant_set_stops_chat_naming_it_and_the_files(
    launched: list[WorkspaceHost], config_dir: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config_dir.mkdir()
    path = config_dir / "config.toml"
    path.write_text("[roles.coder]\nverify = false\n")
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 2
    assert (
        f"{path}: roles.coder.verify: belongs in the project's .orbit/config.toml" in result.output
    )
    assert launched == []


def write_personal_helper(config_dir: Path) -> None:
    """A user config in ``config_dir`` defining the personal role ``helper``, its instructions
    in a file beside it."""
    (config_dir / "roles").mkdir(parents=True)
    (config_dir / "roles" / "helper.md").write_text("You help.\n")
    (config_dir / "config.toml").write_text(
        '[roles.helper]\ninstructions = "roles/helper.md"\nlane = "helper"\n'
        'workspace = "snapshot"\nmerge = false\nverify = false\n'
    )


def test_chat_takes_the_user_configs_personal_roles(
    launched: list[WorkspaceHost], config_dir: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    write_personal_helper(config_dir)
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["chat"]).exit_code == 0
    [session] = launched
    assert session.agents is not None
    assert session.agents.roles["helper"].instructions == "You help."
    assert session.personal == {"helper"}


def test_chat_tells_the_planner_the_depths_orbit_ships(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["chat"]).exit_code == 0
    [session] = launched
    assert session.agents is not None
    assert session.agents.planner_depths == read_planner_depths()


def test_chat_exits_with_status_2_naming_a_depth_file_it_cant_read(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def unreadable() -> dict[str, str]:
        raise ConfigError("/orbit/instructions/planner-product.md: No such file or directory")

    monkeypatch.setattr("orbit.cli.backend.read_planner_depths", unreadable)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 2
    assert "planner-product.md: No such file or directory" in result.output
    assert launched == []


def test_chat_notes_a_project_role_replacing_a_personal_one_after_the_snapshot(
    orders: list[Order], config_dir: Path, tmp_path: Path
) -> None:
    write_personal_helper(config_dir)
    (tmp_path / ".orbit").mkdir()
    (tmp_path / ".orbit" / "config.toml").write_text('[roles.helper]\ninstructions = "Ours."\n')
    assert runner.invoke(app, ["chat", "-C", str(tmp_path)]).exit_code == 0
    [order] = orders
    note = "The project's role helper replaces your personal role of that name."
    assert order.notices[note] > order.snapshot


def runtimes_of(session: WorkspaceHost) -> dict[str, str]:
    """The runtime each of ``session``'s roles runs on, by name."""
    assert session.agents is not None
    return {name: role.runtime for name, role in session.agents.roles.items()}


def test_chat_refuses_a_runtime_it_doesnt_know_naming_those_it_does(
    launched: list[WorkspaceHost],
) -> None:
    result = runner.invoke(app, ["chat", "--runtime", "nope"])

    assert result.exit_code == 2
    assert result.stderr == (
        "--runtime nope: this version of orbit knows the runtimes claude, kiro.\n"
    )
    assert launched == []


@pytest.mark.usefixtures("fake_runtime")
def test_chat_runs_each_role_that_doesnt_name_its_own_runtime_on_the_one_given(
    launched: list[WorkspaceHost], config_dir: Path, tmp_path: Path
) -> None:
    config_dir.mkdir()
    (config_dir / "config.toml").write_text(
        '[roles]\nruntime = "fake"\n\n[roles.planner]\nruntime = "fake"\n'
    )
    (tmp_path / ".orbit").mkdir()
    (tmp_path / ".orbit" / "config.toml").write_text('[roles.reviewer]\nruntime = "fake"\n')
    assert runner.invoke(app, ["chat", "-C", str(tmp_path), "--runtime", "claude"]).exit_code == 0

    [session] = launched
    assert runtimes_of(session) == {
        PLANNER: "fake",
        "experimenter": "claude",
        "coder": "claude",
        "reviewer": "fake",
        **dict.fromkeys(LENS_REVIEWERS, "claude"),
        **dict.fromkeys(SUPER_LENS_REVIEWERS, "claude"),
        **dict.fromkeys(KNOWLEDGE_REVIEWERS, "claude"),
        "overview-writer": "claude",
        "habitat-builder": "claude",
    }
    assert session.agents is not None
    assert set(session.agents.launchers) == {"claude", "fake"}


@pytest.mark.usefixtures("fake_runtime")
def test_chat_rereads_the_planners_role_with_the_runtime_given(
    launched: list[WorkspaceHost], tmp_path: Path
) -> None:
    (tmp_path / ".orbit").mkdir()
    config = tmp_path / ".orbit" / "config.toml"
    assert runner.invoke(app, ["chat", "-C", str(tmp_path), "--runtime", "fake"]).exit_code == 0
    role = planner_role_read_after(config, '[roles.planner]\nmodel = "opus"\n', launched)
    assert isinstance(role, Role) and (role.model, role.runtime) == ("opus", "fake")


def test_chat_stops_naming_the_roles_whose_runtime_isnt_on_path(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    result = runner.invoke(app, ["chat", "-C", str(tmp_path)])

    assert result.exit_code == 2
    assert result.stderr == (
        f"Roles {', '.join(BUILT_IN_ROLE_NAMES)} use the runtime claude, but claude isn't on PATH."
        " Install Claude Code, or set those roles' runtime to one you have.\n"
    )
    assert launched == []


def test_chat_stops_naming_the_roles_on_kiro_when_kiro_cli_isnt_on_path(
    launched: list[WorkspaceHost],
    monkeypatch: pytest.MonkeyPatch,
    stand_in_bin: Path,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("PATH", str(stand_in_bin))
    (tmp_path / ".orbit").mkdir()
    (tmp_path / ".orbit" / "config.toml").write_text('[roles.coder]\nruntime = "kiro"\n')
    result = runner.invoke(app, ["chat", "-C", str(tmp_path)])

    assert result.exit_code == 2
    assert result.stderr == (
        "Roles coder use the runtime kiro, but kiro-cli isn't on PATH. Install the Kiro CLI and"
        " log in, or set those roles' runtime to one you have.\n"
    )
    assert launched == []


def test_chat_doesnt_look_for_claude_when_no_enabled_role_runs_on_it(
    launched: list[WorkspaceHost],
    fake_runtime: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("PATH", str(fake_runtime))
    result = runner.invoke(app, ["chat", "-C", str(tmp_path), "--runtime", "fake"])

    assert result.exit_code == 0, result.output
    [session] = launched
    assert set(runtimes_of(session).values()) == {"fake"}
    assert session.agents is not None
    assert list(session.agents.launchers) == ["fake"]


@pytest.mark.usefixtures("limited_runtime")
def test_chat_stops_naming_a_role_that_asks_for_what_its_runtime_cant_do(
    launched: list[WorkspaceHost], tmp_path: Path
) -> None:
    (tmp_path / ".orbit").mkdir()
    path = tmp_path / ".orbit" / "config.toml"
    path.write_text('[roles.coder]\nruntime = "lite"\n')
    result = runner.invoke(app, ["chat", "-C", str(tmp_path)])

    assert result.exit_code == 2
    assert result.stderr == (
        f'Invalid orbit configuration: {path}: roles.coder asks for workspace_level "shell",'
        ' but its runtime lite accepts only workspace_level "read".\n'
    )
    assert launched == []


@pytest.mark.usefixtures("limited_runtime")
def test_chat_runs_a_role_on_a_runtime_without_usage_leaving_its_usage_unknown(
    launched: list[WorkspaceHost], tmp_path: Path
) -> None:
    (tmp_path / ".orbit").mkdir()
    (tmp_path / ".orbit" / "config.toml").write_text('[roles.reviewer]\nruntime = "lite"\n')
    assert runner.invoke(app, ["chat", "-C", str(tmp_path)]).exit_code == 0

    [session] = launched
    assert session.usage_unknown == frozenset({"reviewer"})


def test_rereading_an_invalid_project_file_gives_its_problems(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / ".orbit").mkdir()
    config = tmp_path / ".orbit" / "config.toml"
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["chat"]).exit_code == 0
    error = planner_role_read_after(config, "[roles.planner.tools]\norbit = ['fly']\n", launched)
    assert isinstance(error, ConfigError) and "roles.planner.tools.orbit" in str(error)


def test_an_invalid_project_file_stops_chat_with_its_problems(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / ".orbit").mkdir()
    (tmp_path / ".orbit" / "config.toml").write_text("[roles.coder]\ntool_access = 'maybe'\n")
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 2
    assert "roles.coder.tool_access" in result.output
    assert launched == []


def test_a_non_utf8_project_file_stops_chat_as_invalid(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / ".orbit").mkdir()
    (tmp_path / ".orbit" / "config.toml").write_bytes(b"fix_attempts = '\xff'\n")
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 2
    assert "Invalid orbit configuration:" in result.output
    assert launched == []


def test_a_project_file_that_is_a_directory_stops_chat_as_invalid(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / ".orbit" / "config.toml").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 2
    assert "Invalid orbit configuration:" in result.output
    assert launched == []


def test_chat_reviews_landed_work_with_the_files_limits(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / ".orbit").mkdir()
    (tmp_path / ".orbit" / "config.toml").write_text(
        "review_rounds = 2\nreview_suggestions = 4\nsuper_review_every = 7\n"
        "super_review_suggestions = 6\nsuper_review_sample = 3\n"
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("orbit.cli.backend.in_git_work_tree", lambda path: True)
    runner.invoke(app, ["chat"])
    [session] = launched
    agents = session.agents
    assert agents is not None
    assert agents.review
    assert agents.review_limits == ReviewLimits(
        rounds=2, suggestions=4, super_suggestions=6, super_sample=3
    )
    assert agents.triggers[SUPER_REVIEW].every == 7


def test_chat_can_turn_review_off(launched: list[WorkspaceHost]) -> None:
    runner.invoke(app, ["chat", "--no-review"])
    [session] = launched
    assert session.agents is not None and not session.agents.review


def test_chat_checks_the_steps_at_startup(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / ".orbit").mkdir()
    (tmp_path / ".orbit" / "config.toml").write_text(
        '[[verification.steps]]\nname = "Lint"\ncommand = ["ruff", "check"]\n'
    )
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["chat"]).exit_code == 0

    [checked] = launched
    assert startup_of(checked) is not None


@pytest.fixture
def usage_sources(launched: list[WorkspaceHost]) -> list[UsageSource | None]:
    """The usage sources chat gives its sessions."""
    return LocalApp.usage_sources


def test_chat_shows_usage_limits_from_the_claude_login(
    launched: list[WorkspaceHost], usage_sources: list[UsageSource | None]
) -> None:
    assert runner.invoke(app, ["chat"]).exit_code == 0
    [source] = usage_sources
    assert isinstance(source, UsageApi)
    assert source.credentials == Path("~/.claude/.credentials.json").expanduser()


def test_chat_fetches_no_real_usage_in_tests(
    launched: list[WorkspaceHost], usage_sources: list[UsageSource | None]
) -> None:
    # A real fetch would use the login of whoever runs the tests, and the network.
    assert runner.invoke(app, ["chat"]).exit_code == 0
    [source] = usage_sources
    assert isinstance(source, UsageApi)
    assert asyncio.run(source()) == UsageUnavailable(OFFLINE)


def test_chat_can_turn_usage_limits_off(
    launched: list[WorkspaceHost], usage_sources: list[UsageSource | None]
) -> None:
    assert runner.invoke(app, ["chat", "--no-usage"]).exit_code == 0
    assert usage_sources == [None]
    assert len(launched) == 1


def test_chat_can_profile_the_app(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["chat", "-C", str(project), "--profile", "profile"])

    assert result.exit_code == 0
    assert len(launched) == 1
    # The directory is relative to where chat started, not the workspace. The app and the
    # backend ran while their loops were watched, and the profile, which sees both threads,
    # was written when the app ended.
    assert LocalApp.profiling == [["backend-blocked.log", "ui-blocked.log"]]
    assert sorted(p.name for p in LocalApp.profile_dir.iterdir()) == [
        "backend-blocked.log",
        "ui-blocked.log",
        "ui.prof",
    ]
    stats = pstats.Stats(str(tmp_path / "profile" / "ui.prof"))
    assert stats.total_calls > 0  # type: ignore[attr-defined]


def test_chat_runs_the_app_unprofiled_by_default(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["chat"]).exit_code == 0

    assert len(launched) == 1
    assert LocalApp.profiling == []
    assert not LocalApp.profile_dir.exists()


def test_exiting_while_halted_prints_why_to_stderr(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    LocalApp.halted = "Orbit stopped this session: saving the event log failed."
    result = runner.invoke(app, ["chat"])

    assert result.exit_code == 0
    assert result.stderr == "Orbit stopped this session: saving the event log failed.\n"


def test_exiting_while_halted_after_profiling_prints_why_too(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    LocalApp.halted = "Halted."
    result = runner.invoke(app, ["chat", "--profile", "profile"])

    assert result.stderr == "Halted.\n"


def test_exiting_unhalted_prints_nothing(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["chat"]).stderr == ""


# Backups


async def saved_sessions(state: Path, workspace: Path, *ids: str) -> None:
    """Save sessions with ``ids`` for ``workspace`` in the store in ``state``."""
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


@dataclass(frozen=True)
class Standing:
    """Whether a chat's session, once greeted, was read-only by its ``catalog`` and its
    ``snapshot``, and its ``notices``."""

    catalog: bool
    snapshot: bool
    notices: list[str]


@pytest.fixture
def standings(launched: list[WorkspaceHost]) -> list[Standing]:
    """How each chat's session stood once greeted, while its app ran."""
    seen: list[Standing] = []

    async def greet_it(session: WorkspaceHost) -> None:
        await greeted(session)
        events = queued(session)
        notices = [e.message for e in events if isinstance(e, Notice)]
        catalog, snapshot = sole(events, Catalog), sole(events, Snapshot)
        [workspace] = catalog.workspaces
        seen.append(Standing(workspace.read_only, snapshot.read_only, notices))

    LocalApp.during = greet_it
    return seen


def test_a_chat_on_a_repository_another_orbit_owns_is_read_only_naming_it(
    standings: list[Standing], tmp_path: Path
) -> None:
    owner = WorkspaceLock(tmp_path / ".orbit")
    owner.take()
    try:
        assert runner.invoke(app, ["chat", "-C", str(tmp_path)]).exit_code == 0
    finally:
        owner.close()

    [standing] = standings
    assert standing.catalog and standing.snapshot
    assert read_only_note(WorkspaceOwner(pid=os.getpid())) in standing.notices


def test_a_chat_on_a_repository_another_orbit_owns_leaves_its_parked_events(
    standings: list[Standing], state: Path, tmp_path: Path
) -> None:
    path = asyncio.run(park_in_state(state, tmp_path.resolve(), 1))
    owner = WorkspaceLock(tmp_path / ".orbit")
    owner.take()
    try:
        assert runner.invoke(app, ["chat", "-C", str(tmp_path)]).exit_code == 0
    finally:
        owner.close()

    assert path.exists()
    assert asyncio.run(logged(state, tmp_path.resolve())) == []
    [standing] = standings
    assert not any(note.startswith("Recovered") for note in standing.notices)


def test_a_chat_owns_a_repository_no_other_orbit_holds_until_it_ends(
    launched: list[WorkspaceHost], tmp_path: Path
) -> None:
    refused: list[WorkspaceOwner | None] = []

    async def try_to_take(session: WorkspaceHost) -> None:
        refused.append(WorkspaceLock(tmp_path / ".orbit").take())

    LocalApp.during = try_to_take
    assert runner.invoke(app, ["chat", "-C", str(tmp_path)]).exit_code == 0

    [session] = launched
    assert not session.read_only
    assert refused == [WorkspaceOwner(pid=os.getpid())]
    after = WorkspaceLock(tmp_path / ".orbit")
    assert after.take() is None
    after.close()


def test_a_chat_owns_a_repository_whose_owners_process_ended(
    standings: list[Standing], tmp_path: Path
) -> None:
    script = (
        "import sys; from pathlib import Path;"
        " from orbit.agent import WorkspaceLock;"
        " assert WorkspaceLock(Path(sys.argv[1])).take() is None"
    )
    subprocess.run([sys.executable, "-c", script, str(tmp_path / ".orbit")], check=True)
    assert runner.invoke(app, ["chat", "-C", str(tmp_path)]).exit_code == 0

    [standing] = standings
    assert not standing.catalog and not standing.snapshot
    assert not any(note.startswith("Read-only") for note in standing.notices)


def test_a_repository_that_cant_be_locked_stops_chat(
    launched: list[WorkspaceHost], tmp_path: Path
) -> None:
    (tmp_path / ".orbit").write_text("a file, not orbit's directory")
    result = runner.invoke(app, ["chat", "-C", str(tmp_path)])

    assert result.exit_code == 2
    assert f"Couldn't lock the repository with {tmp_path / '.orbit' / 'workspace.lock'}" in (
        result.output
    )
    assert launched == []


@pytest.fixture
def directories(tmp_path: Path) -> Directories:
    return Directories(tmp_path, tmp_path / "state", tmp_path / "config")


FLAGS = Backend("opus", None, None, True, True, True, False, None)


def test_the_in_process_setup_holds_the_workspace_lock_while_its_block_runs(
    directories: Directories,
) -> None:
    with run_in_process(FLAGS, directories, pick_session=True, make=open_backend) as in_process:
        assert WorkspaceLock(directories.root / ".orbit").take() == WorkspaceOwner(pid=os.getpid())
        assert in_process.owner is None
        registry = WorkspaceRegistry(in_process.store)
        found = asyncio.run(registry.find_or_register(str(directories.root))).workspace_id
        served = asyncio.run(registry.served())
    after = WorkspaceLock(directories.root / ".orbit")
    assert after.take() is None
    after.close()
    assert in_process.workspace_id == found and served == []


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
    after = WorkspaceLock(directories.root / ".orbit")
    assert after.take() is None
    after.close()
    assert in_process.store._closed


def test_chat_closes_the_store_when_the_app_fails(
    launched: list[WorkspaceHost], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fails(tui: object, profile: Path | None) -> None:
        raise RuntimeError("broken")

    monkeypatch.setattr("orbit.cli.chat._launch", fails)
    result = runner.invoke(app, ["chat", "-C", str(tmp_path)])

    assert isinstance(result.exception, RuntimeError)
    assert store_threads() == []


def record_spawners(monkeypatch: pytest.MonkeyPatch) -> list[Spawner]:
    """The spawners the backend gives the runtimes and the step runner, in the order it gives
    them, recorded as it builds each workspace's host."""
    spawners: list[Spawner] = []

    def record_runtimes(
        roles: Mapping[str, Role], spawner: Spawner, collector: AgentCollector
    ) -> dict[str, AgentLauncher]:
        spawners.append(spawner)
        return build_runtimes(roles, spawner, collector)

    def record_step_runner(spawner: Spawner) -> StepRunner:
        spawners.append(spawner)
        return build_step_runner(spawner)

    monkeypatch.setattr("orbit.cli.backend.build_runtimes", record_runtimes)
    monkeypatch.setattr("orbit.cli.backend.build_step_runner", record_step_runner)
    return spawners


def record_host_parts(monkeypatch: pytest.MonkeyPatch) -> list[HostParts]:
    """The parts the backend builds each workspace's host from, in the order it builds them."""
    built: list[HostParts] = []

    def record(**fields: Any) -> HostParts:
        parts = HostParts(**fields)
        built.append(parts)
        return parts

    monkeypatch.setattr("orbit.cli.backend.HostParts", record)
    return built


def test_chat_with_habitats_enabled_starts_processes_through_the_configured_runner(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, config_dir: Path
) -> None:
    config_dir.mkdir()
    (config_dir / "config.toml").write_text(
        '[habitats]\nenabled = true\nrunner = "unix:///tmp/orbit-test/runner.sock"\n'
    )
    spawners = record_spawners(monkeypatch)
    host_parts = record_host_parts(monkeypatch)
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 0
    [step_spawner, runtimes_spawner] = spawners
    assert step_spawner is runtimes_spawner
    assert isinstance(step_spawner, ContainerSpawner)
    assert isinstance(step_spawner.host, HostSpawner)
    assert isinstance(step_spawner.runtime, AddressingRuntime)
    client = step_spawner.runtime._runtime
    assert isinstance(client, RunnerClient)
    assert client._socket_path == Path("/tmp/orbit-test/runner.sock")
    [parts] = host_parts
    assert parts.habitat_runtime is step_spawner.runtime


def test_chat_with_habitats_disabled_starts_processes_on_the_host(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch
) -> None:
    spawners = record_spawners(monkeypatch)
    host_parts = record_host_parts(monkeypatch)
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 0
    [step_spawner, runtimes_spawner] = spawners
    assert step_spawner is runtimes_spawner
    assert isinstance(step_spawner, HostSpawner)
    [parts] = host_parts
    assert parts.habitat_runtime is None
    assert parts.habitat_checkouts is None


def test_chat_with_habitats_enabled_builds_the_habitat_in_checkouts_of_the_mirror(
    launched: list[WorkspaceHost], monkeypatch: pytest.MonkeyPatch, config_dir: Path
) -> None:
    config_dir.mkdir()
    (config_dir / "config.toml").write_text("[habitats]\nenabled = true\n")
    monkeypatch.setattr("orbit.cli.backend.in_git_work_tree", lambda path: True)
    host_parts = record_host_parts(monkeypatch)
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 0
    [parts] = host_parts
    made = parts.habitat_checkouts
    assert made is not None
    assert isinstance(made.checkouts, GitCheckouts)
    assert Path(made.mirror).name == f"{parts.workspace_id}.git"
    assert Path(made.mirror).parent.name == "mirrors"
    [session] = launched
    assert builds_habitat(session)
