import logging
import os
import shutil
import signal
import ssl
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from orbit import __version__
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.external.run_file import RunFile
from orbit.cli import app
from orbit.cli.backend import Backend, Directories, _InProcess, _MakeBackend, run_in_process
from orbit.client import TokenRejected, messages
from orbit.headless.bundle_progress import Bundling
from orbit.headless.exchange import Channel, Greeting
from orbit.headless.overview_progress import CLOSED, HELLO_ID, Outcome, Written
from orbit.headless.overview_run import OverviewRun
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
from orbit.protocol.habitats import HABITAT_NOT_READY, word_work_refusal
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
    path = init_repo(tmp_path / "project")
    (path / "docs").mkdir()
    (path / "docs" / "index.md").write_text("# Project\n")
    git(path, "add", "docs/index.md")
    monkeypatch.chdir(path)
    yield path.resolve()


@pytest.fixture
def bundleless(project: Path) -> Path:
    git(project, "rm", "-q", "-f", "docs/index.md")
    return project


@dataclass
class Joined:
    connection: FakeConnection
    answer: bool | None = True
    urls: list[str] = field(default_factory=list)

    async def accepts(
        self, url: str, token: str | None, ssl_context: ssl.SSLContext | None = None
    ) -> bool:
        if self.answer is None:
            raise TokenRejected()
        return self.answer

    def open_session(self, url: str, joining: Any) -> FakeConnection:
        self.urls.append(url)
        return self.connection


def no_backend(*args: Any, **kwargs: Any) -> _InProcess:
    raise AssertionError("orbit overview ran a backend in-process")


@pytest.fixture
def joined(monkeypatch: pytest.MonkeyPatch, project: Path, state: Path, token_file: Path) -> Joined:
    run = answering(changed("running"), merged(), changed("completed"))
    fired = answering(changed("pending"))
    connection = FakeConnection(
        {
            Hello: greeting_at(str(project)),
            FireTrigger: lambda command_id: (*fired(command_id), *run("")[:-1]),
        }
    )
    fake = Joined(connection)
    monkeypatch.setattr("orbit.cli.finding.accepts", fake.accepts)
    monkeypatch.setattr("orbit.cli.joined.open_session", fake.open_session)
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


class WriterBroke(Exception):
    pass


def test_a_writer_that_raises_still_closes_the_connection_and_removes_the_handler(
    joined: Joined, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def break_writer(channel: Channel, run: OverviewRun) -> Outcome:
        raise WriterBroke

    monkeypatch.setattr("orbit.cli.overview.write_overview", break_writer)
    handler = signal.getsignal(signal.SIGINT)
    result = runner.invoke(app, ["overview"])
    assert isinstance(result.exception, WriterBroke)
    assert joined.connection.closed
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


@dataclass
class Started:
    flags: list[Backend] = field(default_factory=list)
    picks: list[bool] = field(default_factory=list)
    hosts: list[WorkspaceHost] = field(default_factory=list)


UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")


def keep_uvicorn_logging(monkeypatch: pytest.MonkeyPatch) -> None:
    """Put uvicorn's loggers back after the test: the MCP host's server points them at the CLI
    runner's stderr, which closes once the command ends."""
    for name in UVICORN_LOGGERS:
        logger = logging.getLogger(name)
        monkeypatch.setattr(logger, "handlers", list(logger.handlers))
        monkeypatch.setattr(logger, "propagate", logger.propagate)
        monkeypatch.setattr(logger, "level", logger.level)


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> Started:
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
    started: Started,
) -> None:
    result = runner.invoke(app, ["overview"])
    [flags] = started.flags
    assert (flags.name, flags.new, flags.review) == ("overview", True, False)
    assert started.picks == [False]
    [host] = started.hosts
    assert host.agents is not None and host.agents.tree is not None
    assert result.exit_code == 1, result.output
    assert result.output.splitlines()[0] == word_work_refusal(HABITAT_NOT_READY)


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
    outcome: Outcome = field(default_factory=lambda: Written())
    runs: list[OverviewRun] = field(default_factory=list)
    greetings: list[Greeting] = field(default_factory=list)

    async def write_overview(self, channel: Channel, run: OverviewRun) -> Outcome:
        self.runs.append(run)
        self.greetings.append(channel.greeting)
        return self.outcome


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch, started: Started) -> Asked:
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


def test_run_here_greets_as_orbit_overview_saying_the_overview_wasnt_written_on_close(
    asked: Asked,
) -> None:
    result = runner.invoke(app, ["overview"])
    assert result.exit_code == 0, result.output
    assert asked.greetings == [Greeting(f"orbit-overview {__version__}", HELLO_ID, CLOSED)]


def test_run_here_outside_git_it_is_refused_with_status_2_and_nothing_left_there(
    asked: Asked, started: Started, project: Path
) -> None:
    shutil.rmtree(project / ".git")
    result = runner.invoke(app, ["overview"])
    assert result.exit_code == 2, result.output
    assert result.stderr == (
        f"{project} isn't a git repository, and Orbit runs agents only in git repositories; run"
        " git init there.\n"
    )
    assert asked.runs == [] and started.hosts == []
    assert sorted(entry.name for entry in project.iterdir()) == ["docs"]


def test_handed_to_a_running_orbit_outside_git_an_index_on_disk_is_a_bundle(
    joined: Joined, project: Path
) -> None:
    shutil.rmtree(project / ".git")
    result = runner.invoke(app, ["overview"])
    assert result.exit_code == 0, result.output
    assert joined.urls == [URL]


def test_run_here_in_git_an_untracked_index_isnt_a_bundle_so_it_bootstraps_one(
    asked: Asked, project: Path
) -> None:
    git(project, "rm", "-q", "--cached", "docs/index.md")
    commit_file(project, "README.md", "# Project\n", "start")
    result = runner.invoke(app, ["overview"])
    assert result.exit_code == 0, result.output
    [run] = asked.runs
    assert run.bundling == "beside"


def test_run_here_in_git_a_tracked_index_is_a_bundle(asked: Asked, project: Path) -> None:
    git(project, "commit", "-q", "-m", "bundle")
    result = runner.invoke(app, ["overview"])
    assert result.exit_code == 0, result.output
    [run] = asked.runs
    assert run.bundling == "none"
