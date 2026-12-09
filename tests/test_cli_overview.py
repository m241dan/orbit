"""``orbit overview`` started from the command line: handing the overview to the orbit serve
running for its workspace, else running orbit here in a new session named overview, in place
outside git, and exiting with the status its ending gives."""

import logging
import os
import signal
import ssl
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from orbit.agent import RunFile, WorkspaceHost
from orbit.cli import app
from orbit.cli.backend import Backend, Directories, _InProcess, _MakeBackend, run_in_process
from orbit.client import TokenRejected, messages
from orbit.headless.bundle_progress import Bundling
from orbit.headless.overview_progress import Outcome, Written
from orbit.headless.overview_run import Connection, OverviewRun, write_overview
from orbit.protocol import (
    OVERVIEW_WRITER,
    AgentStarted,
    CancelAgent,
    Event,
    FireTrigger,
    Hello,
    RunTasks,
    SendMessage,
)
from tests.git_repo import commit_file, git, init_repo
from tests.overview_fakes import (
    AGENT,
    TASK,
    FakeConnection,
    accept,
    answering,
    changed,
    greeting_at,
    merged,
)
from tests.server_fakes import URL

runner = CliRunner()


@pytest.fixture(autouse=True)
def project(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Path]:
    """The workspace ``orbit overview`` runs in, the current directory, outside git, with a docs
    bundle."""
    path = tmp_path / "project"
    (path / "docs").mkdir(parents=True)
    (path / "docs" / "index.md").write_text("# Project\n")
    monkeypatch.chdir(path)
    yield path.resolve()


@pytest.fixture
def bundleless(project: Path) -> Path:
    """The workspace ``orbit overview`` runs in, without a docs bundle."""
    (project / "docs" / "index.md").unlink()
    return project


@dataclass
class Joined:
    """The orbit serve found running: whether it takes the token (``None`` turns it away), and
    the connections ``orbit overview`` made to it, each a fake answering as ``connection``
    does."""

    connection: FakeConnection
    answer: bool | None = True
    urls: list[str] = field(default_factory=list)

    async def accepts(
        self, url: str, token: str | None, ssl_context: ssl.SSLContext | None = None
    ) -> bool:
        if self.answer is None:
            raise TokenRejected()
        return self.answer

    def joined_client(self, url: str, joining: Any) -> FakeConnection:
        self.urls.append(url)
        return self.connection


def no_backend(*args: Any, **kwargs: Any) -> _InProcess:
    """Fails the test: a backend was built here."""
    raise AssertionError("orbit overview ran a backend in-process")


@pytest.fixture
def joined(monkeypatch: pytest.MonkeyPatch, project: Path, state: Path, token_file: Path) -> Joined:
    """An orbit serve running for this account, serving the project, whose writer's work lands;
    building a backend here fails the test."""
    run = answering(changed("running"), merged(), changed("completed"))
    fired = answering(changed("pending"))
    connection = FakeConnection(
        {
            Hello: greeting_at(str(project)),
            FireTrigger: lambda command_id: (*fired(command_id), *run("")[:-1]),
        }
    )
    fake = Joined(connection)
    monkeypatch.setattr("orbit.cli.joining.accepts", fake.accepts)
    monkeypatch.setattr("orbit.cli.overview.joined_client", fake.joined_client)
    monkeypatch.setattr("orbit.cli.overview.open_backend", no_backend)
    RunFile(state).write(URL, os.getpid(), None)
    return fake


def test_a_running_orbit_is_handed_the_overview_and_its_landing_exits_0(joined: Joined) -> None:
    result = runner.invoke(app, ["overview"])
    assert result.exit_code == 0, result.output
    assert result.output.splitlines() == [
        "Writing the overview…",
        "Landing…",
        "Landed docs/overview.html in 0123456.",
    ]
    assert joined.urls == [URL]
    assert RunTasks() not in joined.connection.commands
    assert joined.connection.closed


def test_ctrl_c_while_a_running_orbits_writer_works_stops_its_agent_and_exits_130(
    joined: Joined,
) -> None:
    connection = joined.connection

    def start_then_interrupt(command_id: str) -> Sequence[Event]:
        for event in (
            changed("pending"),
            changed("running"),
            AgentStarted(agent_id=AGENT, role=OVERVIEW_WRITER, task_id=TASK),
            *accept(command_id),
        ):
            connection.tell(event)
        signal.raise_signal(signal.SIGINT)
        return ()

    connection.answers[FireTrigger] = start_then_interrupt
    handler = signal.getsignal(signal.SIGINT)
    result = runner.invoke(app, ["overview"])
    assert result.exit_code == 130, result.output
    assert result.output.splitlines()[-1].startswith("Interrupted: ")
    assert CancelAgent(agent_id=AGENT) in connection.commands
    assert signal.getsignal(signal.SIGINT) == handler


def test_a_running_orbit_turning_the_token_away_stops_it_naming_the_token_file(
    joined: Joined, token_file: Path
) -> None:
    joined.answer = None
    result = runner.invoke(app, ["overview"])
    assert result.exit_code == 2
    assert result.stderr.strip() == messages.LOCAL_TOKEN_REFUSED_JOIN_ONLY.format(path=token_file)
    assert "--local" not in result.stderr
    assert joined.urls == []


def test_no_commit_isnt_handed_to_a_running_orbit_and_exits_1(joined: Joined) -> None:
    result = runner.invoke(app, ["overview", "--no-commit"])
    assert result.exit_code == 1
    assert result.stderr.strip() == (
        "--no-commit can't be handed to the running orbit; stop it or drop --no-commit."
    )
    assert joined.urls == []
    assert joined.connection.sent == []


@dataclass
class Started:
    """The backends ``orbit overview`` ran here: the flags each was asked for, whether it was to
    pick a session, and the hosts built."""

    flags: list[Backend] = field(default_factory=list)
    picks: list[bool] = field(default_factory=list)
    hosts: list[WorkspaceHost] = field(default_factory=list)


UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")
"""The loggers uvicorn configures as the MCP host's server starts."""


def keep_uvicorn_logging(monkeypatch: pytest.MonkeyPatch) -> None:
    """Put uvicorn's loggers back as they were after the test: the MCP host's server, started
    under the CLI runner, points them at the runner's stderr, closed once the command ends, which
    a later test's server would log to."""
    for name in UVICORN_LOGGERS:
        logger = logging.getLogger(name)
        monkeypatch.setattr(logger, "handlers", list(logger.handlers))
        monkeypatch.setattr(logger, "propagate", logger.propagate)
        monkeypatch.setattr(logger, "level", logger.level)


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> Started:
    """The backends ``orbit overview`` runs here, noted as they're built, uvicorn's loggers put
    back after."""
    keep_uvicorn_logging(monkeypatch)
    seen = Started()

    def noted(
        flags: Backend, directories: Directories, *, pick_session: bool, make: _MakeBackend
    ) -> Any:
        seen.flags.append(flags)
        seen.picks.append(pick_session)
        return run_in_process(flags, directories, pick_session=pick_session, make=make)

    def host(*args: Any, **kwargs: Any) -> WorkspaceHost:
        built = WorkspaceHost(*args, **kwargs)
        seen.hosts.append(built)
        return built

    monkeypatch.setattr("orbit.cli.overview.run_in_process", noted)
    monkeypatch.setattr("orbit.cli.backend.WorkspaceHost", host)
    return seen


def test_without_a_running_orbit_it_runs_one_here_in_a_new_session_named_overview(
    started: Started, project: Path
) -> None:
    result = runner.invoke(app, ["overview"])
    [flags] = started.flags
    assert (flags.name, flags.new, flags.review, flags.worktree) == ("overview", True, False, True)
    assert started.picks == [False]
    [host] = started.hosts
    assert host.agents is not None and host.agents.tree is None
    assert result.exit_code == 1, result.output
    assert result.output.splitlines()[-1].startswith("The overview writer failed")
    assert not (project / ".git").exists()


def test_no_commit_without_a_running_orbit_runs_one_here_without_a_worktree(
    started: Started, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeConnection(
        {
            Hello: greeting_at(str(project)),
            FireTrigger: answering(changed("pending")),
            RunTasks: answering(changed("running"), changed("completed")),
        }
    )

    async def through_fake(connection: Connection, run: OverviewRun) -> Outcome:
        return await write_overview(fake, run)

    monkeypatch.setattr("orbit.cli.overview.write_overview", through_fake)
    result = runner.invoke(app, ["overview", "--no-commit"])
    [flags] = started.flags
    assert (flags.name, flags.worktree) == ("overview", False)
    assert result.exit_code == 0, result.output
    assert result.output.splitlines() == [
        "Writing the overview…",
        "Wrote docs/overview.html (not committed).",
    ]


def test_a_project_without_a_bundle_isnt_handed_to_a_running_orbit_and_exits_1(
    joined: Joined, bundleless: Path
) -> None:
    result = runner.invoke(app, ["overview"])
    assert result.exit_code == 1
    assert result.stderr.strip() == (
        "An orbit is running on this project; plan the docs bundle there, or run orbit overview"
        " --no-bundle."
    )
    assert joined.urls == []
    assert joined.connection.sent == []


def test_no_bundle_hands_a_project_without_a_bundle_to_a_running_orbit(
    joined: Joined, bundleless: Path
) -> None:
    result = runner.invoke(app, ["overview", "--no-bundle"])
    assert result.exit_code == 0, result.output
    assert joined.urls == [URL]
    assert not any(isinstance(c, SendMessage) for c in joined.connection.commands)


def test_convert_docs_with_no_bundle_is_a_usage_error() -> None:
    result = runner.invoke(app, ["overview", "--convert-docs", "--no-bundle"])
    assert result.exit_code == 2
    assert result.stderr.strip() == (
        "--convert-docs converts the existing docs into a bundle; drop --no-bundle."
    )


@dataclass
class Asked:
    """The runs ``orbit overview`` wrote the overview with, each ending in ``outcome``."""

    outcome: Outcome = field(default_factory=lambda: Written())
    runs: list[OverviewRun] = field(default_factory=list)

    async def write_overview(self, connection: Connection, run: OverviewRun) -> Outcome:
        self.runs.append(run)
        return self.outcome


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch, started: Started) -> Asked:
    """The runs ``orbit overview`` writes the overview with here, each written in place."""
    seen = Asked()
    monkeypatch.setattr("orbit.cli.overview.write_overview", seen.write_overview)
    return seen


@pytest.mark.parametrize(
    ("flags", "bundling"),
    [([], "beside"), (["--convert-docs"], "convert"), (["--no-bundle"], "none")],
)
def test_run_here_without_a_bundle_it_bootstraps_one_as_the_flags_say(
    asked: Asked, bundleless: Path, flags: list[str], bundling: Bundling
) -> None:
    result = runner.invoke(app, ["overview", *flags])
    assert result.exit_code == 0, result.output
    [run] = asked.runs
    assert run.bundling == bundling


def test_run_here_with_a_bundle_it_bootstraps_none(asked: Asked) -> None:
    result = runner.invoke(app, ["overview", "--convert-docs"])
    assert result.exit_code == 0, result.output
    [run] = asked.runs
    assert run.bundling == "none"


def test_run_here_outside_git_an_index_on_disk_is_a_bundle(asked: Asked, project: Path) -> None:
    result = runner.invoke(app, ["overview"])
    assert result.exit_code == 0, result.output
    assert not (project / ".git").exists()
    [run] = asked.runs
    assert run.bundling == "none"


def test_run_here_in_git_an_untracked_index_isnt_a_bundle_so_it_bootstraps_one(
    asked: Asked, project: Path
) -> None:
    commit_file(init_repo(project), "README.md", "# Project\n", "start")
    result = runner.invoke(app, ["overview", "--no-commit"])
    assert result.exit_code == 0, result.output
    [run] = asked.runs
    assert run.bundling == "beside"


def test_run_here_in_git_a_tracked_index_is_a_bundle(asked: Asked, project: Path) -> None:
    init_repo(project)
    git(project, "add", "docs/index.md")
    git(project, "commit", "-q", "-m", "bundle")
    result = runner.invoke(app, ["overview", "--no-commit"])
    assert result.exit_code == 0, result.output
    [run] = asked.runs
    assert run.bundling == "none"


def test_no_commit_without_a_bundle_bootstraps_one_without_a_worktree(
    asked: Asked, started: Started, bundleless: Path
) -> None:
    result = runner.invoke(app, ["overview", "--no-commit"])
    assert result.exit_code == 0, result.output
    [flags] = started.flags
    [run] = asked.runs
    assert (flags.worktree, run.committing, run.bundling) == (False, "no_commit", "beside")
