"""``orbit serve``: the control plane on its own, served on loopback until stopped."""

import asyncio
import json
import os
import re
import shutil
import signal
import socket
import ssl
import stat
import subprocess
import sys
import threading
import urllib.request
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass, field, replace
from datetime import timedelta
from pathlib import Path
from types import TracebackType
from typing import Any, cast

import pytest
import typer
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from typer.testing import CliRunner
from websockets.asyncio.client import ClientConnection
from websockets.asyncio.client import connect as open_websocket
from websockets.exceptions import ConnectionClosed, InvalidStatus

from orbit.agent.application.control_plane import ControlPlane
from orbit.agent.application.ports import StoreFailed
from orbit.agent.application.workspace_host import HostParts, WorkspaceHost
from orbit.agent.domain.config_errors import INVALID_CONFIG
from orbit.agent.domain.habitat_settings import word_no_runner
from orbit.agent.domain.ownership import WorkspaceOwner
from orbit.agent.domain.server import ServerSettings, client_fingerprint, is_revoked
from orbit.agent.external.certificates import CertsDir, PrivateKey, issue_client
from orbit.agent.external.claude_cli import ClaudeCliRunner
from orbit.agent.external.repository import in_git_work_tree
from orbit.agent.external.run_file import RunFile, ServeLock
from orbit.agent.external.runner_client import RunnerClient
from orbit.agent.external.served_workspaces import ServedWorkspaces
from orbit.agent.external.sqlite_schema import StoreError
from orbit.agent.external.token_file import TokenFile
from orbit.agent.external.user_config import USER_CONFIG_FILE
from orbit.agent.external.workspace_lock import WorkspaceLock
from orbit.agent.external.workspace_registry import WorkspaceRegistry
from orbit.cli import app, backend, joining, serve
from orbit.protocol import (
    BUILT_IN_ROLE_NAMES,
    PROTOCOL_VERSION,
    AddTask,
    AddWorkspace,
    Attach,
    Catalog,
    Command,
    CommandAccepted,
    CommandEnvelope,
    CommandRefused,
    Event,
    EventEnvelope,
    Hello,
    Notice,
    OwnershipOffered,
    OwnershipTaken,
    RemoveWorkspace,
    Snapshot,
    TakeOwnership,
    Welcome,
    decode_event,
    encode,
)
from tests.agent_fakes import host_for, parts_for
from tests.cli_fakes import AGENT_LAUNCH, StartedTelemetry
from tests.git_repo import bare_repository, commit_file, init_repo
from tests.server_fakes import TASK
from tests.store_views import database, workspace_id_of
from tests.tls_certs import DAY, Ca, ServerFiles, make_ca, make_client, make_server, other_key
from tests.waiting import eventually, eventually_sync

runner = CliRunner()
QUIET = ["--no-usage"]
ATTACHED = [Welcome, Catalog, Snapshot, Notice, Notice, CommandAccepted]
NEVER_CLOSED: tuple[int | None, str | None] = (None, None)
UNREACHED_WORKSPACES = cast(ServedWorkspaces, None)


@pytest.fixture(autouse=True)
def project(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Path]:
    """The workspace served, a git repository, the current directory, put back afterwards."""
    path = init_repo(tmp_path / "project")
    monkeypatch.chdir(path)
    yield path


class TlsOnOneThreadClient:
    """A websocket connection to ``orbit serve``, used from one thread: websockets' asyncio
    client on an event loop of its own, closed on leaving it as a context manager."""

    def __init__(self, loop: asyncio.AbstractEventLoop, connection: ClientConnection) -> None:
        self._loop = loop
        self._connection = connection

    def send(self, message: str) -> None:
        self._loop.run_until_complete(self._connection.send(message))

    def recv(self, timeout: float) -> str | bytes:
        """The next message; raises :class:`TimeoutError` if none comes within ``timeout``
        seconds, and :class:`ConnectionClosed` once the connection is closed."""
        return self._loop.run_until_complete(asyncio.wait_for(self._connection.recv(), timeout))

    @property
    def close_code(self) -> int | None:
        return self._connection.close_code

    @property
    def close_reason(self) -> str | None:
        return self._connection.close_reason

    def __enter__(self) -> TlsOnOneThreadClient:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        try:
            self._loop.run_until_complete(self._connection.close())
        finally:
            self._loop.close()


def connect(
    url: str, additional_headers: dict[str, str] | None = None, ssl: ssl.SSLContext | None = None
) -> TlsOnOneThreadClient:
    """A connection to ``url``, sending ``additional_headers`` and trusting what ``ssl`` does;
    raises as websockets does if the server refuses it."""
    loop = asyncio.new_event_loop()
    try:
        opening = open_websocket(url, additional_headers=additional_headers, ssl=ssl)
        return TlsOnOneThreadClient(loop, loop.run_until_complete(opening))
    except BaseException:
        loop.close()
        raise


@dataclass
class Frontend:
    """A frontend run on a thread of its own against the ``orbit serve`` whose run file is in
    ``state``, showing the token in ``config_dir`` if there is one: it says Hello and attaches
    as ``greet`` does, does ``work`` and stops the server with SIGTERM, noting what it saw. It
    stops the server however its work ends, so a failure on its thread fails the test rather
    than leaving the server running."""

    state: Path
    config_dir: Path
    work: Callable[[TlsOnOneThreadClient], list[Event]] = lambda websocket: []
    greet: Callable[[TlsOnOneThreadClient], list[Event]] = lambda websocket: attached(websocket)
    listening: Callable[[Path], dict[str, object]] = lambda state: _run_file(state)
    run_file: dict[str, object] = field(default_factory=dict)
    events: list[Event] = field(default_factory=list)
    close: tuple[int | None, str | None] = (None, None)
    trust: ssl.SSLContext | None = None
    sent_sigterm: bool = False

    def start(self) -> threading.Thread:
        thread = threading.Thread(target=self._run, daemon=True)
        thread.start()
        return thread

    def _run(self) -> None:
        try:
            self._talk()
        finally:
            self._stop()

    def _stop(self) -> None:
        """Stop the server, once."""
        if not self.sent_sigterm:
            self.sent_sigterm = True
            os.kill(os.getpid(), signal.SIGTERM)

    def _talk(self) -> None:
        self.run_file = self.listening(self.state)
        token = self.config_dir / "token"
        url = reach_by_certificate_name(str(self.run_file["url"]))
        headers = {"Authorization": f"Bearer {token.read_text().strip()}"} if token.exists() else {}
        with connect(url, additional_headers=headers, ssl=self.trust) as ws:
            self.events = self.greet(ws) + self.work(ws)
            self._stop()
            self.close = closed(ws)


def reach_by_certificate_name(url: str) -> str:
    """``url``, with a server listening on every address reached on the name its certificate
    names."""
    return url.replace("//0.0.0.0:", "//localhost:")


def _run_file(state: Path) -> dict[str, object]:
    """The run file in ``state``, once there is one."""
    eventually_sync(lambda: _run_files(state), timeout=30)
    data: dict[str, object] = json.loads(_run_files(state)[0].read_text())
    return data


def _run_files(state: Path) -> list[Path]:
    """The run files in ``state``."""
    return list((state / "run").glob("*.json")) if (state / "run").exists() else []


def say(websocket: TlsOnOneThreadClient, command_id: str, command: Command) -> None:
    websocket.send(encode(CommandEnvelope(command_id=command_id, payload=command)))


def until(websocket: TlsOnOneThreadClient, kind: type[Event]) -> list[Event]:
    events: list[Event] = []
    while not events or not isinstance(events[-1], kind):
        envelope = decode_event(str(websocket.recv(timeout=10)))
        assert envelope is not None
        events.append(envelope.payload)
    return events


def welcomed(websocket: TlsOnOneThreadClient) -> list[Event]:
    """Say Hello on ``websocket``; what it received, up to the Catalog."""
    say(websocket, "hello", Hello(client="orbit-tests", protocol_version=PROTOCOL_VERSION))
    return until(websocket, Catalog)


def attached(websocket: TlsOnOneThreadClient) -> list[Event]:
    """Say Hello on ``websocket``, then attach to the active session of the first workspace its
    catalog lists; what it received, up to the Attach's acceptance."""
    greeting = welcomed(websocket)
    catalog = greeting[-1]
    assert isinstance(catalog, Catalog)
    [workspace, *_] = catalog.workspaces
    [active] = [summary for summary in workspace.sessions if summary.active]
    say(websocket, "attach", Attach(workspace=workspace.id, session=active.id))
    return greeting + until(websocket, CommandAccepted)


def closed(websocket: TlsOnOneThreadClient) -> tuple[int | None, str | None]:
    with pytest.raises(ConnectionClosed):
        while True:
            websocket.recv(timeout=10)
    return websocket.close_code, websocket.close_reason


@pytest.fixture
def accepting_work(monkeypatch: pytest.MonkeyPatch) -> None:
    """Have every host serve accepts work before its repository has a proven habitat, as the
    tests that add a task there, where orbit refuses it, do to have something saved, and run
    none."""
    monkeypatch.setattr(WorkspaceHost, "_find_work_refusal", lambda self, role: None)


def adds_a_task(websocket: TlsOnOneThreadClient) -> list[Event]:
    """Add :data:`TASK`, as a test asking for :func:`accepting_work` can; the events up to its
    acceptance."""
    say(websocket, "add", AddTask(task=TASK))
    return until(websocket, CommandAccepted)


def served(frontend: Frontend, *args: str, added: tuple[str, ...] = (".",)) -> str:
    """What ``orbit serve`` with ``args`` printed, adding the workspaces at the paths ``added``
    (the current directory, by default), serving ``frontend`` until it stops it."""
    thread = frontend.start()
    adding = [flag for path in added for flag in ("--add", path)]
    result = runner.invoke(app, ["serve", *QUIET, *adding, *args])
    thread.join(10)
    assert result.exit_code == 0, result.output
    return result.output


def wrote_default(config_dir: Path) -> str:
    """The line ``orbit serve`` prints once it's written the default user config in
    ``config_dir``."""
    return (
        f"Wrote a default user config to {config_dir / USER_CONFIG_FILE}; every setting is"
        " commented out at its default, uncomment what you change."
    )


def after_default(output: str) -> list[str]:
    """The lines of ``output`` after the first, which says ``orbit serve`` wrote the default
    user config."""
    first, *rest = output.splitlines()
    assert first.startswith("Wrote a default user config to ")
    return rest


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_a_frontend_failing_on_its_thread_still_stops_serve(state: Path, config_dir: Path) -> None:
    def breaks(websocket: TlsOnOneThreadClient) -> list[Event]:
        raise RuntimeError("the frontend broke")

    frontend = Frontend(state, config_dir, breaks)
    served(frontend, "--port", "0")

    assert frontend.sent_sigterm
    assert frontend.close == NEVER_CLOSED


def test_serve_welcomes_a_frontend_with_the_token_until_stopped(
    project: Path, state: Path, config_dir: Path
) -> None:
    frontend = Frontend(state, config_dir)
    output = served(frontend, "--port", "0")

    assert [type(e) for e in frontend.events] == ATTACHED
    url = str(frontend.run_file["url"])
    assert url.startswith("ws://127.0.0.1:") and not url.endswith(":0/")
    assert frontend.run_file["pid"] == os.getpid()
    assert frontend.close == (1001, "orbit serve is shutting down")
    assert [p.name for p in (state / "run").iterdir()] == ["serve.lock"]
    token = config_dir / "token"
    assert stat.S_IMODE(token.stat().st_mode) == 0o600
    lines = output.splitlines()
    assert lines[0] == wrote_default(config_dir)
    assert lines[1] == (
        f"Serving at {url}: {project} as its owner. Frontends show the token in {token}."
    )
    assert lines[2].startswith("orbit-tests connected from 127.0.0.1:")
    assert lines[3].startswith("orbit-tests disconnected from 127.0.0.1:")
    assert lines[4:] == ["orbit serve stopped."]
    assert token.read_text().strip() not in output


def test_serve_names_paths_with_braces_verbatim(
    monkeypatch: pytest.MonkeyPatch, state: Path, tmp_path: Path
) -> None:
    project = init_repo(tmp_path / "proj{1}")
    config = tmp_path / "{x}"
    monkeypatch.setenv("ORBIT_CONFIG_DIR", str(config))
    frontend = Frontend(state, config)
    output = served(frontend, "--port", "0", added=(str(project),))

    assert [type(e) for e in frontend.events] == ATTACHED
    url = frontend.run_file["url"]
    assert after_default(output)[0] == (
        f"Serving at {url}: {project} as its owner. Frontends show the token in {config / 'token'}."
    )


@pytest.mark.parametrize("flag", ["--no-verify", "--verify"])
def test_serve_refuses_the_removed_verify_flags_as_no_such_option(state: Path, flag: str) -> None:
    result = runner.invoke(app, ["serve", *QUIET, flag, "--port", "0"])

    assert result.exit_code == 2
    assert f"No such option: {flag}" in result.stderr
    assert not RunFile(state).path.exists()


def test_serve_stops_if_it_cant_write_its_run_file_naming_it(state: Path) -> None:
    RunFile(state).path.mkdir(parents=True)
    result = runner.invoke(app, ["serve", *QUIET, "--port", "0"])

    assert result.exit_code == 2
    assert f"Can't write the run file {RunFile(state).path}" in result.stderr
    assert "Traceback" not in result.output
    assert not [t for t in threading.enumerate() if t.name.startswith("orbit-sqlite")]


def take_lock_without_making_a_file(state: Path) -> None:
    """Make the serve lock's file in ``state``, so serve takes the lock without making one."""
    ServeLock(state).path.touch()


def forbid_writing_or_removing(directory: Path) -> None:
    """Make ``directory`` one where nothing can be written, or removed."""
    directory.chmod(0o500)


def test_serve_that_cant_replace_a_run_file_naming_its_process_leaves_that_alone(
    state: Path,
) -> None:
    stale = RunFile(state)
    stale.write("ws://127.0.0.1:1/", os.getpid())
    take_lock_without_making_a_file(state)
    run = stale.path.parent
    forbid_writing_or_removing(run)
    try:
        result = runner.invoke(app, ["serve", *QUIET, "--port", "0"])
    finally:
        run.chmod(0o700)

    assert result.exit_code == 2
    assert f"Can't write the run file {stale.path}" in result.stderr
    assert "Traceback" not in result.output
    assert stale.read() is not None


def test_serve_stops_if_it_cant_take_its_lock_naming_it(state: Path) -> None:
    state.mkdir()
    (state / "run").write_text("not a directory\n")
    result = runner.invoke(app, ["serve", *QUIET, "--port", "0"])

    assert result.exit_code == 2
    assert f"Can't take the serve lock {ServeLock(state).path}: " in result.stderr
    assert "Traceback" not in result.output


def test_serve_stops_if_it_cant_name_its_url_in_the_workspace_lock_naming_it(
    project: Path, state: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unwritable(lock: WorkspaceLock, url: str) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(WorkspaceLock, "announce", unwritable)
    result = runner.invoke(app, ["serve", *QUIET, "--add", ".", "--port", "0"])

    lock = project / ".git" / "orbit" / "workspace.lock"
    assert result.exit_code == 2
    assert result.stderr == f"Can't write the workspace lock {lock}: disk full\n"
    assert not list((state / "run").glob("*.json"))
    assert not [t for t in threading.enumerate() if t.name.startswith("orbit-sqlite")]


def test_serve_names_its_url_in_the_workspace_lock_while_it_owns_the_repository(
    project: Path, state: Path, config_dir: Path
) -> None:
    owners: list[WorkspaceOwner] = []

    def reads_the_lock(websocket: TlsOnOneThreadClient) -> list[Event]:
        owners.append(WorkspaceLock(project / ".git" / "orbit").owner())
        return []

    frontend = Frontend(state, config_dir, reads_the_lock)
    served(frontend, "--port", "0")
    assert owners == [WorkspaceOwner(pid=os.getpid(), url=str(frontend.run_file["url"]))]
    after = WorkspaceLock(project / ".git" / "orbit")
    assert after.take() is None
    after.close()


def test_serve_on_a_repository_another_orbit_owns_is_read_only_naming_it(
    monkeypatch: pytest.MonkeyPatch, project: Path, state: Path, config_dir: Path
) -> None:
    owner = WorkspaceLock(project / ".git" / "orbit")
    owner.take()
    try:
        frontend = Frontend(state, config_dir)
        output = served(frontend, "--port", "0")
    finally:
        owner.close()

    [snapshot] = [e for e in frontend.events if isinstance(e, Snapshot)]
    assert snapshot.read_only
    url, token = frontend.run_file["url"], config_dir / "token"
    assert after_default(output)[0] == (
        f"Serving at {url}: {project} read-only, as an orbit-tui chat, pid {os.getpid()} owns it."
        f" Frontends show the token in {token}."
    )


@pytest.fixture
def quick_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    """Have a read-only serve try the repository's lock every 50ms rather than every 5s."""
    defaults = HostParts.__init__.__kwdefaults__
    assert defaults is not None
    monkeypatch.setitem(defaults, "lock_retry", timedelta(milliseconds=50))


@pytest.mark.usefixtures("quick_retries")
@pytest.mark.usefixtures("accepting_work")
def test_a_read_only_workspace_taken_over_names_the_servers_url_in_its_lock(
    project: Path, state: Path, config_dir: Path
) -> None:
    owner = WorkspaceLock(project / ".git" / "orbit")
    owner.take()
    owners: list[WorkspaceOwner] = []

    def takes_over(websocket: TlsOnOneThreadClient) -> list[Event]:
        owner.close()
        events = until(websocket, OwnershipOffered)
        say(websocket, "take", TakeOwnership(take=True))
        events += until(websocket, OwnershipTaken)
        owners.append(WorkspaceLock(project / ".git" / "orbit").owner())
        return events + adds_a_task(websocket)

    frontend = Frontend(state, config_dir, takes_over)
    served(frontend, "--port", "0")

    assert owners == [WorkspaceOwner(pid=os.getpid(), url=str(frontend.run_file["url"]))]
    assert isinstance(frontend.events[-1], CommandAccepted)


@pytest.mark.usefixtures("quick_retries")
def test_a_read_only_workspace_recovers_the_parked_events_only_once_taken_over(
    project: Path, state: Path, config_dir: Path
) -> None:
    workspace_id = asyncio.run(workspace_id_of(state, project))
    parked = project / ".git" / "orbit" / "fallback" / f"{workspace_id}-s1.jsonl"
    parked.parent.mkdir(parents=True)
    notice = EventEnvelope(seq=1, session="s1", payload=Notice(message="parked"))
    parked.write_text(f"{encode(notice)}\n")
    owner = WorkspaceLock(project / ".git" / "orbit")
    owner.take()
    left: list[bool] = []

    def takes_over(websocket: TlsOnOneThreadClient) -> list[Event]:
        left.append(parked.exists())
        owner.close()
        events = until(websocket, OwnershipOffered)
        say(websocket, "take", TakeOwnership(take=True))
        events += until(websocket, CommandAccepted)
        left.append(parked.exists())
        return events

    frontend = Frontend(state, config_dir, takes_over)
    served(frontend, "--port", "0")

    note = f"Recovered 1 event from {parked.relative_to(project)} into the session's log."
    assert Notice(message=note) not in frontend.events[: len(ATTACHED)]
    assert Notice(message=note) in frontend.events
    assert left == [True, False]


def _workspace_dirs(tmp_path: Path, *names: str) -> list[Path]:
    """New git repositories in ``tmp_path`` named ``names``, to serve as workspaces."""
    return [init_repo(tmp_path / name) for name in names]


def _ready(url: object) -> dict[str, object]:
    """What ``/readyz`` answers on the server at the WebSocket ``url``."""
    health = str(url).replace("ws://", "http://") + "readyz"
    with urllib.request.urlopen(health, timeout=10) as response:
        answer: dict[str, object] = json.loads(response.read())
        return answer


def _checking_readiness(
    frontend: Frontend, readiness: list[dict[str, object]]
) -> Callable[[TlsOnOneThreadClient], list[Event]]:
    """What notes in ``readiness`` what ``/readyz`` answers on the server ``frontend`` is
    connected to."""

    def checks(websocket: TlsOnOneThreadClient) -> list[Event]:
        readiness.append(_ready(frontend.run_file["url"]))
        return []

    return checks


def test_serve_with_two_workspaces_added_lists_both_and_is_ready(
    state: Path, config_dir: Path, tmp_path: Path
) -> None:
    first, second = _workspace_dirs(tmp_path, "a", "b")
    readiness: list[dict[str, object]] = []
    frontend = Frontend(state, config_dir)
    frontend.work = _checking_readiness(frontend, readiness)
    output = served(frontend, "--port", "0", added=(str(first), str(second)))

    [catalog] = [e for e in frontend.events if isinstance(e, Catalog)]
    assert [(w.path, w.read_only) for w in catalog.workspaces] == [
        (str(first), False),
        (str(second), False),
    ]
    assert readiness == [{"status": "pass"}]
    assert f": {first} as its owner; {second} as its owner. Frontends" in output


def test_a_workspace_another_orbit_owns_is_read_only_and_serve_warns_it_is(
    state: Path, config_dir: Path, tmp_path: Path
) -> None:
    first, second = _workspace_dirs(tmp_path, "a", "b")
    owner = WorkspaceLock(second / ".git" / "orbit")
    owner.take()
    readiness: list[dict[str, object]] = []
    frontend = Frontend(state, config_dir)
    frontend.work = _checking_readiness(frontend, readiness)
    try:
        served(frontend, "--port", "0", added=(str(first), str(second)))
    finally:
        owner.close()

    [catalog] = [e for e in frontend.events if isinstance(e, Catalog)]
    assert [w.read_only for w in catalog.workspaces] == [False, True]
    assert readiness == [{"status": "warn", "output": "read_only"}]


def test_serve_with_no_workspace_flagged_starts_empty_and_says_so(
    state: Path, config_dir: Path
) -> None:
    frontend = Frontend(state, config_dir, greet=welcomed)
    output = served(frontend, "--port", "0", added=())

    [catalog] = [e for e in frontend.events if isinstance(e, Catalog)]
    assert catalog.workspaces == ()
    url = frontend.run_file["url"]
    assert after_default(output)[0] == (
        f"Serving at {url}: no workspaces yet; add one with orbit serve --add PATH. Frontends"
        f" show the token in {config_dir / 'token'}."
    )


def test_serve_with_an_empty_user_config_leaves_it_and_says_nothing_of_it(
    state: Path, config_dir: Path
) -> None:
    config_dir.mkdir()
    config = config_dir / USER_CONFIG_FILE
    config.write_text("")
    output = served(Frontend(state, config_dir), "--port", "0")

    assert output.startswith("Serving at ")
    assert config.read_text() == ""


def test_serve_with_an_invalid_user_config_exits_and_leaves_it(config_dir: Path) -> None:
    config_dir.mkdir()
    config = config_dir / USER_CONFIG_FILE
    config.write_text("[server\n")
    result = runner.invoke(app, ["serve", *QUIET, "--port", "0"])

    assert result.exit_code == 2
    assert "Wrote a default" not in result.output
    assert config.read_text() == "[server\n"


def test_serve_that_cant_write_the_default_user_config_warns_and_serves(
    state: Path, config_dir: Path, token_file: Path
) -> None:
    token_file.chmod(0o600)
    config_dir.chmod(0o500)
    try:
        frontend = Frontend(state, config_dir)
        thread = frontend.start()
        result = runner.invoke(app, ["serve", *QUIET, "--add", ".", "--port", "0"])
        thread.join(10)
    finally:
        config_dir.chmod(0o700)

    assert result.exit_code == 0, result.output
    assert [type(e) for e in frontend.events] == ATTACHED
    config = config_dir / USER_CONFIG_FILE
    assert result.stderr.startswith(f"Couldn't write a default user config to {config}: ")
    assert result.stdout.startswith("Serving at ")
    assert not config.exists()


def test_serve_with_a_user_config_in_a_read_only_dir_says_nothing_of_it_and_serves(
    state: Path, config_dir: Path, token_file: Path
) -> None:
    token_file.chmod(0o600)
    config = config_dir / USER_CONFIG_FILE
    config.write_text("")
    config_dir.chmod(0o500)
    try:
        frontend = Frontend(state, config_dir)
        thread = frontend.start()
        result = runner.invoke(app, ["serve", *QUIET, "--add", ".", "--port", "0"])
        thread.join(10)
    finally:
        config_dir.chmod(0o700)

    assert result.exit_code == 0, result.output
    assert [type(e) for e in frontend.events] == ATTACHED
    assert "Couldn't write" not in result.stderr
    assert result.stdout.startswith("Serving at ")
    assert config.read_text() == ""


def test_a_second_serve_exits_naming_the_first(state: Path) -> None:
    first = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        RunFile(state).write("ws://127.0.0.1:7433/", first.pid)
        result = runner.invoke(app, ["serve", *QUIET, "--add", ".", "--port", "0"])
    finally:
        first.kill()
        first.wait()

    assert result.exit_code == 2
    assert result.stderr == (
        f"orbit serve is already running at ws://127.0.0.1:7433/ (pid {first.pid}); use"
        " --state-dir for a separate one.\n"
    )


def test_a_second_serve_exits_while_the_first_holds_the_lock_before_its_run_file(
    state: Path, config_dir: Path
) -> None:
    first = ServeLock(state)
    assert first.take()
    try:
        result = runner.invoke(app, ["serve", *QUIET, "--add", ".", "--port", "0"])
    finally:
        first.close()

    assert result.exit_code == 2
    assert result.stderr == (
        f"orbit serve is already running on {state}; use --state-dir for a separate one.\n"
    )
    assert not RunFile(state).path.exists()
    assert not (config_dir / USER_CONFIG_FILE).exists()


def test_a_serve_refused_lets_go_of_the_lock(state: Path) -> None:
    first = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        RunFile(state).write("ws://127.0.0.1:7433/", first.pid)
        result = runner.invoke(app, ["serve", *QUIET, "--add", ".", "--port", "0"])
    finally:
        first.kill()
        first.wait()

    assert result.exit_code == 2
    lock = ServeLock(state)
    assert lock.take()
    lock.close()


def test_a_stale_run_file_is_replaced(state: Path, config_dir: Path) -> None:
    process = subprocess.Popen([sys.executable, "-c", ""])
    process.wait()
    RunFile(state).write("ws://127.0.0.1:1/", process.pid)

    def ours(state: Path) -> dict[str, object]:
        eventually_sync(lambda: _run_file(state)["pid"] == os.getpid(), timeout=30)
        return _run_file(state)

    frontend = Frontend(state, config_dir, listening=ours)
    served(frontend, "--port", "0")
    assert [type(e) for e in frontend.events] == ATTACHED
    assert not RunFile(state).path.exists()


def test_a_run_file_naming_this_process_is_stale_and_replaced(
    state: Path, config_dir: Path
) -> None:
    RunFile(state).write("ws://127.0.0.1:1/", os.getpid())

    def ours(state: Path) -> dict[str, object]:
        eventually_sync(lambda: _run_file(state)["url"] != "ws://127.0.0.1:1/", timeout=30)
        return _run_file(state)

    frontend = Frontend(state, config_dir, listening=ours)
    served(frontend, "--port", "0")
    assert [type(e) for e in frontend.events] == ATTACHED
    assert not RunFile(state).path.exists()


def test_a_workspace_whose_directory_is_gone_is_not_served(
    state: Path, config_dir: Path, tmp_path: Path
) -> None:
    [gone] = _workspace_dirs(tmp_path, "gone")
    served(Frontend(state, config_dir), "--port", "0", added=(str(gone),))
    shutil.rmtree(gone)

    output = served(Frontend(state, config_dir), "--port", "0")
    assert f"Warning: The workspace {gone} is gone, so it isn't served." in output
    assert str(gone) not in output.splitlines()[-4]


def _break_config(root: Path) -> None:
    """Make the project file of the workspace at ``root`` invalid."""
    (root / ".orbit").mkdir(exist_ok=True)
    (root / ".orbit" / "config.toml").write_text("not = [toml\n")


def test_a_workspace_flagged_before_with_an_invalid_config_is_skipped_with_a_warning(
    state: Path, config_dir: Path, tmp_path: Path
) -> None:
    broken, fine = _workspace_dirs(tmp_path, "broken", "fine")
    served(Frontend(state, config_dir), "--port", "0", added=(str(broken), str(fine)))
    _break_config(broken)

    frontend = Frontend(state, config_dir)
    output = served(frontend, "--port", "0", added=())

    assert f"Warning: The workspace {broken} isn't served: Invalid orbit configuration" in output
    [catalog] = [e for e in frontend.events if isinstance(e, Catalog)]
    assert [w.path for w in catalog.workspaces] == [str(fine)]
    assert f": {fine} as its owner. Frontends" in output


def test_a_workspace_flagged_before_that_git_has_no_identity_for_is_skipped_with_a_warning(
    no_identity: Path, state: Path, config_dir: Path, tmp_path: Path
) -> None:
    [fine] = _workspace_dirs(tmp_path, "fine")
    added = (str(no_identity), str(fine))
    email = ["git", "config", "user.email", "t@example.com"]
    subprocess.run(email, cwd=no_identity, check=True)
    served(Frontend(state, config_dir), "--port", "0", added=added)
    subprocess.run(["git", "config", "--unset", "user.email"], cwd=no_identity, check=True)

    frontend = Frontend(state, config_dir)
    output = served(frontend, "--port", "0", added=())

    assert f"Warning: The workspace {no_identity} isn't served: Git has no identity" in output
    [catalog] = [e for e in frontend.events if isinstance(e, Catalog)]
    assert [w.path for w in catalog.workspaces] == [str(fine)]


def test_serve_refuses_a_runtime_it_doesnt_know_naming_those_it_does() -> None:
    result = runner.invoke(app, ["serve", *QUIET, "--runtime", "nope", "--port", "0"])
    assert result.exit_code == 2
    assert result.stderr == (
        "--runtime nope: this version of orbit knows the runtimes claude, kiro.\n"
    )


@pytest.mark.usefixtures("fake_runtime")
def test_serve_runs_every_role_that_doesnt_name_its_own_runtime_on_the_one_given(
    project: Path, state: Path, config_dir: Path
) -> None:
    (project / ".orbit").mkdir()
    (project / ".orbit" / "config.toml").write_text('[roles.coder]\nruntime = "claude"\n')
    frontend = Frontend(state, config_dir)
    served(frontend, "--port", "0", "--runtime", "fake")

    [catalog] = [e for e in frontend.events if isinstance(e, Catalog)]
    runtimes = {agent.name: agent.runtime for agent in catalog.agents}
    assert runtimes == {**dict.fromkeys(BUILT_IN_ROLE_NAMES, "fake"), "coder": "claude"}


def test_adding_a_workspace_with_an_invalid_config_exits_and_leaves_it_unflagged(
    project: Path, state: Path, config_dir: Path
) -> None:
    _break_config(project)
    result = runner.invoke(app, ["serve", *QUIET, "--add", ".", "--port", "0"])
    assert result.exit_code == 2
    assert result.stderr.startswith("Invalid orbit configuration: ")

    frontend = Frontend(state, config_dir, greet=welcomed)
    output = served(frontend, "--port", "0", added=())
    assert "isn't served" not in output
    [catalog] = [e for e in frontend.events if isinstance(e, Catalog)]
    assert catalog.workspaces == ()


def test_serve_adding_a_workspace_keeps_those_flagged_before_flagged(
    state: Path, config_dir: Path, tmp_path: Path
) -> None:
    first, second = _workspace_dirs(tmp_path, "a", "b")
    served(Frontend(state, config_dir), "--port", "0", added=(str(first),))
    served(Frontend(state, config_dir), "--port", "0", added=(str(second),))

    with database(state) as connection:
        rows = connection.execute("SELECT path, served FROM workspaces ORDER BY path").fetchall()
    assert rows == [(str(first), 1), (str(second), 1)]


def test_serve_adding_a_workspace_leaves_it_the_one_added_last(
    state: Path, config_dir: Path, tmp_path: Path
) -> None:
    first, second = _workspace_dirs(tmp_path, "a", "b")
    served(Frontend(state, config_dir), "--port", "0", added=(str(first),))
    served(Frontend(state, config_dir), "--port", "0", added=(str(second),))

    with database(state) as connection:
        rows = connection.execute("SELECT path FROM workspaces ORDER BY added_at").fetchall()
    assert rows == [(str(first),), (str(second),)]


def _store_gone(monkeypatch: pytest.MonkeyPatch) -> None:
    """Have listing the workspaces flagged served fail, as a broken store does."""

    async def gone(self: WorkspaceRegistry) -> list[tuple[str, str]]:
        raise StoreError("The store is gone.")

    monkeypatch.setattr(WorkspaceRegistry, "served", gone)


def test_a_store_failing_as_serve_reads_the_flagged_workspaces_leaves_an_added_one_unflagged(
    monkeypatch: pytest.MonkeyPatch, project: Path, state: Path
) -> None:
    _store_gone(monkeypatch)
    result = runner.invoke(app, ["serve", *QUIET, "--add", str(project), "--port", "0"])
    assert result.exit_code == 2
    assert result.stderr == "The store is gone.\n"

    with database(state) as connection:
        rows = connection.execute("SELECT path, served FROM workspaces").fetchall()
    assert rows == [(str(project), 0)]


def test_a_store_failing_as_serve_reads_the_flagged_workspaces_removes_a_clone_unflagged(
    monkeypatch: pytest.MonkeyPatch, state: Path, tmp_path: Path
) -> None:
    _store_gone(monkeypatch)
    url = bare_repository(tmp_path).as_uri()
    clone = state / "workspaces" / "proj"
    result = runner.invoke(app, ["serve", *QUIET, "--add", url, "--port", "0"])
    assert result.exit_code == 2
    assert not clone.exists()

    with database(state) as connection:
        rows = connection.execute("SELECT path, served FROM workspaces").fetchall()
    assert rows == [(str(clone), 0)]


def test_adding_a_workspace_twice_serves_it_once(
    project: Path, state: Path, config_dir: Path
) -> None:
    frontend = Frontend(state, config_dir)
    served(frontend, "--port", "0", added=(".", str(project)))
    [catalog] = [e for e in frontend.events if isinstance(e, Catalog)]
    assert [w.path for w in catalog.workspaces] == [str(project)]


def test_adding_a_workspace_flagged_before_serves_it_once(
    project: Path, state: Path, config_dir: Path
) -> None:
    served(Frontend(state, config_dir), "--port", "0")
    frontend = Frontend(state, config_dir)
    served(frontend, "--port", "0")
    [catalog] = [e for e in frontend.events if isinstance(e, Catalog)]
    assert [w.path for w in catalog.workspaces] == [str(project)]


def test_adding_a_missing_workspace_exits_naming_it(tmp_path: Path) -> None:
    result = runner.invoke(app, ["serve", *QUIET, "--add", str(tmp_path / "missing")])
    assert result.exit_code == 2
    assert f"Workspace {tmp_path / 'missing'} doesn't exist." in result.stderr


def test_adding_a_url_clones_it_into_the_state_directory_and_serves_it_managed(
    state: Path, config_dir: Path, tmp_path: Path
) -> None:
    url = bare_repository(tmp_path).as_uri()
    clone = state / "workspaces" / "proj"
    frontend = Frontend(state, config_dir)
    output = served(frontend, "--port", "0", added=(url,))

    [catalog] = [e for e in frontend.events if isinstance(e, Catalog)]
    assert [w.path for w in catalog.workspaces] == [str(clone)]
    assert (clone / "a.txt").read_text() == "one\n"
    assert after_default(output)[:2] == [f"Cloning {url}…", f"Cloned {url} into {clone}."]
    with database(state) as connection:
        rows = connection.execute("SELECT path, served, managed FROM workspaces").fetchall()
    assert rows == [(str(clone), 1, 1)]


def test_adding_a_url_clones_it_into_the_clone_directory_the_config_file_sets(
    state: Path, config_dir: Path, tmp_path: Path
) -> None:
    config_dir.mkdir()
    (config_dir / "config.toml").write_text('[server]\nclone_dir = "clones"\n')
    url = bare_repository(tmp_path).as_uri()
    frontend = Frontend(state, config_dir)
    served(frontend, "--port", "0", added=(url,))

    [catalog] = [e for e in frontend.events if isinstance(e, Catalog)]
    assert [w.path for w in catalog.workspaces] == [str(config_dir / "clones" / "proj")]


def test_adding_a_url_that_cant_be_cloned_exits_with_gits_message(
    state: Path, tmp_path: Path
) -> None:
    url = (tmp_path / "nothing.git").as_uri()
    result = runner.invoke(app, ["serve", *QUIET, "--add", url, "--port", "0"])
    assert result.exit_code == 2
    assert result.stderr.startswith(f"Couldn't clone {url}: ")
    assert "does not appear to be a git repository" in result.stderr
    assert list((state / "workspaces").iterdir()) == []


def test_adding_a_url_whose_clone_cant_be_served_exits_and_removes_the_clone(
    state: Path, tmp_path: Path
) -> None:
    source = init_repo(tmp_path / "proj")
    (source / ".orbit").mkdir()
    commit_file(source, ".orbit/config.toml", "not = [toml\n", "break")
    url = source.as_uri()
    result = runner.invoke(app, ["serve", *QUIET, "--add", url, "--port", "0"])
    assert result.exit_code == 2
    assert result.stderr.startswith("Invalid orbit configuration: ")
    assert f"Cloned {url} into {state / 'workspaces' / 'proj'}." in result.stdout
    assert list((state / "workspaces").iterdir()) == []


def test_adding_a_url_then_a_missing_path_exits_and_removes_the_clone(
    state: Path, tmp_path: Path
) -> None:
    url = bare_repository(tmp_path).as_uri()
    missing = str(tmp_path / "missing")
    result = runner.invoke(app, ["serve", *QUIET, "--add", url, "--add", missing, "--port", "0"])
    assert result.exit_code == 2
    assert f"Workspace {missing} doesn't exist." in result.stderr
    assert not (state / "workspaces" / "proj").exists()


def test_adding_a_url_then_a_path_that_cant_be_served_exits_and_removes_the_clone(
    project: Path, state: Path, tmp_path: Path
) -> None:
    _break_config(project)
    url = bare_repository(tmp_path).as_uri()
    result = runner.invoke(app, ["serve", *QUIET, "--add", url, "--add", ".", "--port", "0"])
    assert result.exit_code == 2
    assert result.stderr.startswith("Invalid orbit configuration: ")
    assert list((state / "workspaces").iterdir()) == []


def test_adding_a_path_that_cant_be_served_leaves_it_in_place(project: Path) -> None:
    _break_config(project)
    result = runner.invoke(app, ["serve", *QUIET, "--add", str(project), "--port", "0"])
    assert result.exit_code == 2
    assert (project / ".orbit" / "config.toml").read_text() == "not = [toml\n"


def _changes(websocket: TlsOnOneThreadClient, command_id: str, command: Command) -> list[Event]:
    """Send ``command`` on ``websocket``; what it received, up to the command's outcome."""
    say(websocket, command_id, command)
    events: list[Event] = []
    while not events or not isinstance(events[-1], CommandAccepted | CommandRefused):
        events += until(websocket, CommandAccepted | CommandRefused)  # type: ignore[arg-type]
    return events


def _lock_free(root: Path) -> bool:
    """Whether no orbit holds the workspace lock on the repository at ``root``."""
    lock = WorkspaceLock(root / ".git" / "orbit")
    owner = lock.take()
    lock.close()
    return owner is None


def _catalogs(events: list[Event]) -> list[Catalog]:
    return [event for event in events if isinstance(event, Catalog)]


@pytest.mark.usefixtures("accepting_work")
def test_a_frontend_adds_and_removes_a_workspace_which_keeps_its_sessions(
    state: Path, config_dir: Path, tmp_path: Path
) -> None:
    [other] = _workspace_dirs(tmp_path, "other")
    seen: dict[str, object] = {}

    def adds_and_removes(websocket: TlsOnOneThreadClient) -> list[Event]:
        [added] = _catalogs(_changes(websocket, "add", AddWorkspace(path=str(other))))
        seen["held"] = WorkspaceLock(other / ".git" / "orbit").owner()
        seen["again"] = _changes(websocket, "again", AddWorkspace(path=str(other)))
        entry = added.workspaces[-1]
        [session] = entry.sessions
        say(websocket, "attach", Attach(workspace=entry.id, session=session.id))
        until(websocket, CommandAccepted)
        adds_a_task(websocket)
        [removed] = _catalogs(_changes(websocket, "remove", RemoveWorkspace(workspace=entry.id)))
        seen["free"] = _lock_free(other)
        [readded] = _catalogs(_changes(websocket, "readd", AddWorkspace(path=str(other))))
        seen["catalogs"] = [added, removed, readded]
        return []

    frontend = Frontend(state, config_dir, adds_and_removes, greet=welcomed)
    served(frontend, "--port", "0")

    assert seen["held"] == WorkspaceOwner(pid=os.getpid(), url=str(frontend.run_file["url"]))
    assert seen["again"] == [CommandAccepted(command_id="again")]
    assert seen["free"] is True
    added, removed, readded = cast(list[Catalog], seen["catalogs"])
    project = str(Path.cwd())
    listed = [[w.path for w in catalog.workspaces] for catalog in (added, removed, readded)]
    assert listed == [[project, str(other)], [project], [project, str(other)]]
    first, again = added.workspaces[-1], readded.workspaces[-1]
    assert again.id == first.id
    assert [s.id for s in again.sessions] == [s.id for s in first.sessions]
    assert _lock_free(other)


def test_a_frontend_adding_a_relative_path_is_refused(state: Path, config_dir: Path) -> None:
    def adds(websocket: TlsOnOneThreadClient) -> list[Event]:
        return _changes(websocket, "add", AddWorkspace(path="relative"))

    frontend = Frontend(state, config_dir, adds)
    served(frontend, "--port", "0")

    [refusal] = [e for e in frontend.events if isinstance(e, CommandRefused)]
    assert refusal.code == "invalid"


def _second_connection(frontend: Frontend) -> TlsOnOneThreadClient:
    """Another connection to the server ``frontend`` talks to, with its token."""
    token = frontend.config_dir / "token"
    headers = {"Authorization": f"Bearer {token.read_text().strip()}"}
    return connect(str(frontend.run_file["url"]), additional_headers=headers)


def test_a_frontend_is_served_while_another_adds_a_workspace_whose_git_is_slow(
    state: Path, config_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    [other] = _workspace_dirs(tmp_path, "other")
    entered, gate = threading.Event(), threading.Event()
    seen: dict[str, object] = {}

    def slow(path: str) -> bool:
        if path == str(other):
            entered.set()
            assert gate.wait(30)
        return in_git_work_tree(path)

    monkeypatch.setattr(backend, "in_git_work_tree", slow)

    def adds_while_another_says_hello(websocket: TlsOnOneThreadClient) -> list[Event]:
        say(websocket, "add", AddWorkspace(path=str(other)))
        assert entered.wait(10)
        with _second_connection(frontend) as second:
            seen["catalog"] = welcomed(second)[-1]
        gate.set()
        seen["added"] = until(websocket, CommandAccepted)[-1]
        return []

    frontend = Frontend(state, config_dir, adds_while_another_says_hello, greet=welcomed)
    served(frontend, "--port", "0")

    catalog = seen["catalog"]
    assert isinstance(catalog, Catalog)
    assert [w.path for w in catalog.workspaces] == [str(Path.cwd())]
    assert seen["added"] == CommandAccepted(command_id="add")


def test_serve_takes_its_port_from_the_config_file(state: Path, config_dir: Path) -> None:
    config_dir.mkdir()
    (config_dir / "config.toml").write_text("[server]\nport = 0\n")
    frontend = Frontend(state, config_dir)
    served(frontend)
    assert not str(frontend.run_file["url"]).endswith(":7433/")


@pytest.mark.usefixtures("accepting_work")
def test_serve_with_no_flags_serves_the_workspaces_added_before_resuming_their_sessions(
    project: Path, state: Path, config_dir: Path
) -> None:
    served(Frontend(state, config_dir, adds_a_task), "--port", "0")

    resumed = Frontend(state, config_dir)
    output = served(resumed, "--port", "0", added=())

    [snapshot] = [e for e in resumed.events if isinstance(e, Snapshot)]
    assert [t.task for t in snapshot.tasks] == [TASK]
    assert f": {project} as its owner." in output.splitlines()[0]


def test_a_chat_discovers_the_orbit_serve_running(
    project: Path, state: Path, config_dir: Path
) -> None:
    found: list[joining.Discovered | None] = []

    def discovers(websocket: TlsOnOneThreadClient) -> list[Event]:
        found.append(joining.discover_control_plane(state, joining.ClientFiles(), config_dir))
        return []

    frontend = Frontend(state, config_dir, discovers)
    served(frontend, "--port", "0")
    [discovered] = found
    assert discovered is not None and discovered.url == frontend.run_file["url"]


def test_serve_can_profile_itself(state: Path, config_dir: Path, tmp_path: Path) -> None:
    served(Frontend(state, config_dir), "--port", "0", "--profile", str(tmp_path / "profile"))
    names = sorted(p.name for p in (tmp_path / "profile").iterdir())
    assert names == ["serve-blocked.log", "serve.prof"]


def test_serve_refuses_a_host_beyond_loopback_without_tls() -> None:
    result = runner.invoke(app, ["serve", *QUIET, "--host", "0.0.0.0"])
    assert result.exit_code == 2
    assert result.stderr.startswith("Plaintext is for loopback alone.")
    assert "0.0.0.0" in result.stderr and "--tls tls" in result.stderr


def _tls_flags(files: ServerFiles) -> list[str]:
    return ["--tls", "tls", "--cert", str(files.cert), "--key", str(files.key)]


def test_serve_over_tls_welcomes_a_frontend_trusting_its_ca_beyond_loopback(
    state: Path, config_dir: Path, tmp_path: Path
) -> None:
    ca = make_ca(tmp_path)
    files = make_server(ca, tmp_path)
    frontend = Frontend(state, config_dir, trust=ssl.create_default_context(cafile=ca.path))
    output = served(frontend, *_tls_flags(files), "--host", "0.0.0.0", "--port", "0")

    assert [type(e) for e in frontend.events] == ATTACHED
    assert str(frontend.run_file["url"]).startswith("wss://0.0.0.0:")
    assert "orbit-tests connected from" in output


def _discovering(
    state: Path, config_dir: Path, found: list[joining.Discovered | None]
) -> Callable[[TlsOnOneThreadClient], list[Event]]:
    """What has a chat discover the control plane running, noting what it found in
    ``found``."""

    def discovers(websocket: TlsOnOneThreadClient) -> list[Event]:
        found.append(joining.discover_control_plane(state, joining.ClientFiles(), config_dir))
        return []

    return discovers


def test_a_chat_discovers_a_control_plane_serving_tls_trusting_the_ca_in_its_run_file(
    project: Path, state: Path, config_dir: Path, tmp_path: Path
) -> None:
    ca = make_ca(tmp_path)
    files = make_server(ca, tmp_path)
    config_dir.mkdir()
    (config_dir / "config.toml").write_text(f'[server]\nca = "{ca.path}"\n')
    found: list[joining.Discovered | None] = []
    trust = ssl.create_default_context(cafile=ca.path)
    frontend = Frontend(state, config_dir, _discovering(state, config_dir, found), trust=trust)
    output = served(frontend, *_tls_flags(files), "--host", "0.0.0.0", "--port", "0")

    port = str(frontend.run_file["url"]).rsplit(":", 1)[1]
    assert frontend.run_file["tls"] == {
        "mutual": False,
        "ca": str(ca.path),
        "hostname": "localhost",
    }
    [discovered] = found
    assert discovered is not None
    assert discovered.url == f"wss://localhost:{port}"
    assert discovered.files.ca == ca.path and discovered.files.cert is None
    assert "Warning" not in output


def test_a_tls_serve_without_a_ca_says_local_discovery_wont_work(
    state: Path, config_dir: Path, tmp_path: Path
) -> None:
    ca = make_ca(tmp_path)
    frontend = Frontend(state, config_dir, trust=ssl.create_default_context(cafile=ca.path))
    output = served(frontend, *_tls_flags(make_server(ca, tmp_path)), "--port", "0")

    assert "tls" not in frontend.run_file
    assert "Warning: Local discovery won't work without a CA." in output


def _mtls_config(config_dir: Path, ca: Ca, files: ServerFiles, revoked: str = "") -> None:
    """Have the config file in ``config_dir`` serve mutual TLS with ``files`` and the client CA
    ``ca``, revoking ``revoked`` if given."""
    config_dir.mkdir(exist_ok=True)
    (config_dir / "config.toml").write_text(
        f'[server]\nport = 0\ntls = "mtls"\ncert = "{files.cert}"\nkey = "{files.key}"\n'
        f'client_ca = "{ca.path}"\nrevoked = [{f'"{revoked}"' if revoked else ""}]\n'
    )


def _trusting(ca: Ca, client: ServerFiles) -> ssl.SSLContext:
    context = ssl.create_default_context(cafile=ca.path)
    context.load_cert_chain(client.cert, client.key)
    return context


@pytest.mark.usefixtures("accepting_work")
def test_serve_over_mtls_names_the_client_certificate_and_revokes_it_without_restarting(
    state: Path, config_dir: Path, tmp_path: Path
) -> None:
    ca = make_ca(tmp_path)
    files = make_server(ca, tmp_path)
    client = make_client(ca, tmp_path)
    fingerprint = client_fingerprint(ssl.PEM_cert_to_DER_cert(client.cert.read_text()))
    _mtls_config(config_dir, ca, files)
    statuses: list[int] = []
    frontend = Frontend(state, config_dir, trust=_trusting(ca, client))

    def revokes(websocket: TlsOnOneThreadClient) -> list[Event]:
        _mtls_config(config_dir, ca, files, revoked=fingerprint)
        with pytest.raises(InvalidStatus) as refused:
            connect(str(frontend.run_file["url"]), ssl=frontend.trust)
        statuses.append(refused.value.response.status_code)
        return adds_a_task(websocket)

    frontend.work = revokes
    output = served(frontend)

    assert statuses == [403]
    assert f"as CN=laptop ({fingerprint})." in output
    assert f"Frontends show a client certificate {ca.path} signed." in output


def refuse_a_token_file_in(config_dir: Path) -> None:
    """Open ``config_dir`` to others, so a token file there would be refused."""
    config_dir.chmod(0o777)


def test_serve_over_mtls_neither_needs_nor_makes_a_token_file(
    state: Path, config_dir: Path, tmp_path: Path
) -> None:
    ca = make_ca(tmp_path)
    files = make_server(ca, tmp_path)
    client = make_client(ca, tmp_path)
    _mtls_config(config_dir, ca, files)
    refuse_a_token_file_in(config_dir)
    frontend = Frontend(state, config_dir, trust=_trusting(ca, client))
    served(frontend)

    assert [type(e) for e in frontend.events] == ATTACHED
    assert not (config_dir / "token").exists()


def _issuer(certs: CertsDir) -> tuple[x509.Certificate, PrivateKey]:
    """The CA in ``certs`` and its key."""
    key = load_pem_private_key(certs.ca_key.read_bytes(), password=None)
    assert isinstance(key, ed25519.Ed25519PrivateKey)
    return x509.load_pem_x509_certificate(certs.ca.read_bytes()), key


def test_serve_over_mtls_as_certs_init_says_welcomes_a_client_its_ca_issued(
    state: Path, config_dir: Path
) -> None:
    init = runner.invoke(app, ["certs", "init", "orbit.example.com", "10.0.0.5"])
    assert init.exit_code == 0, init.output
    table = init.stdout[init.stdout.index("[server]\n") :]
    (config_dir / "config.toml").write_text(table[: table.index("\n\n") + 1] + "port = 0\n")
    certs = CertsDir(config_dir)
    client, client_key = issue_client(*_issuer(certs), "laptop")
    certs.write(certs.client("laptop"), client)
    certs.write_key(certs.client_key("laptop"), client_key)
    trust = ssl.create_default_context(cafile=certs.ca)
    trust.load_cert_chain(certs.client("laptop"), certs.client_key("laptop"))
    frontend = Frontend(state, config_dir, trust=trust)
    output = served(frontend)

    assert [type(e) for e in frontend.events] == ATTACHED
    assert "as CN=laptop (" in output


def test_under_mtls_frontends_are_given_no_token_and_the_token_file_is_left_alone(
    config_dir: Path,
) -> None:
    settings = ServerSettings(tls="mtls", cert="c.pem", key="k.pem", client_ca="ca.pem")
    token = serve._frontend_token(TokenFile(config_dir), settings)

    assert token() == ""
    assert not config_dir.exists()


def test_serve_over_tls_still_refuses_a_token_file_it_cant_use(
    config_dir: Path, tmp_path: Path
) -> None:
    files = make_server(make_ca(tmp_path), tmp_path)
    config_dir.mkdir(mode=0o777)
    config_dir.chmod(0o777)
    flags = ["--tls", "tls", "--cert", str(files.cert), "--key", str(files.key), "--port", "0"]
    result = runner.invoke(app, ["serve", *QUIET, *flags])

    assert result.exit_code == 2
    assert f"chmod 700 {config_dir}" in result.output
    assert not (config_dir / "token").exists()


def test_a_chat_discovers_a_control_plane_serving_mtls_showing_the_local_client_certificate(
    project: Path, state: Path, config_dir: Path, tmp_path: Path
) -> None:
    ca = make_ca(tmp_path)
    files = make_server(ca, tmp_path)
    client = make_client(ca, tmp_path)
    _mtls_config(config_dir, ca, files)
    with (config_dir / "config.toml").open("a") as config:
        config.write(f'local_client_cert = "{client.cert}"\nlocal_client_key = "{client.key}"\n')
    found: list[joining.Discovered | None] = []
    discovers = _discovering(state, config_dir, found)
    frontend = Frontend(state, config_dir, discovers, trust=_trusting(ca, client))
    served(frontend)

    assert frontend.run_file["tls"] == {"mutual": True, "ca": str(ca.path), "hostname": "127.0.0.1"}
    [discovered] = found
    assert discovered is not None
    assert discovered.files.token_file is None
    assert (discovered.files.cert, discovered.files.key) == (client.cert, client.key)


def test_while_the_config_is_invalid_the_last_revoked_fingerprints_stay(
    config_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    config_dir.mkdir()
    path = config_dir / "config.toml"
    fingerprint = "AB" * 32
    path.write_text(f'[server]\nrevoked = ["{fingerprint}"]\n')
    revoked = serve._current_revoked(config_dir, ())
    assert revoked() == (fingerprint,)
    path.write_text("[server]\nrevoked = 'all'\n")
    assert revoked() == (fingerprint,)
    assert "server.revoked" in caplog.text


def test_a_revoked_entry_cut_short_while_serving_warns_and_keeps_the_last_fingerprints(
    config_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    config_dir.mkdir()
    path = config_dir / "config.toml"
    fingerprint = "AB" * 32
    path.write_text(f'[server]\nrevoked = ["{fingerprint}"]\n')
    revoked = serve._current_revoked(config_dir, ())
    assert revoked() == (fingerprint,)
    path.write_text(f'[server]\nrevoked = ["{fingerprint}", "3F:A2:9C"]\n')
    assert is_revoked(fingerprint, revoked())
    assert "server.revoked" in caplog.text and "'3F:A2:9C'" in caplog.text


def test_serve_takes_its_tls_settings_from_the_config_file(
    state: Path, config_dir: Path, tmp_path: Path
) -> None:
    ca = make_ca(tmp_path)
    files = make_server(ca, tmp_path, valid_for=10 * DAY)
    config_dir.mkdir()
    (config_dir / "config.toml").write_text(
        f'[server]\nport = 0\ntls = "tls"\ncert = "{files.cert}"\nkey = "{files.key}"\n'
    )
    frontend = Frontend(state, config_dir, trust=ssl.create_default_context(cafile=ca.path))
    thread = frontend.start()
    result = runner.invoke(app, ["serve", *QUIET, "--add", "."])
    thread.join(10)

    assert result.exit_code == 0, result.output
    assert [type(e) for e in frontend.events] == ATTACHED
    assert str(frontend.run_file["url"]).startswith("wss://127.0.0.1:")
    assert result.stderr.startswith("Warning: The server certificate expires soon.")


def test_serve_takes_relative_tls_flags_from_where_it_was_started(
    monkeypatch: pytest.MonkeyPatch, project: Path, state: Path, config_dir: Path, tmp_path: Path
) -> None:
    certs = tmp_path / "certs"
    certs.mkdir()
    ca = make_ca(certs)
    make_server(ca, certs)
    monkeypatch.chdir(certs)
    frontend = Frontend(state, config_dir, trust=ssl.create_default_context(cafile=ca.path))
    flags = ["--tls", "tls", "--cert", "server.pem", "--key", "server-key.pem", "--port", "0"]
    served(frontend, *flags, added=(str(project),))

    assert [type(e) for e in frontend.events] == ATTACHED
    assert str(frontend.run_file["url"]).startswith("wss://127.0.0.1:")


def test_serve_takes_a_relative_client_ca_flag_from_where_it_was_started_and_expands_home(
    monkeypatch: pytest.MonkeyPatch, project: Path, state: Path, config_dir: Path, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    certs = home / "certs"
    certs.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    ca = make_ca(certs)
    make_server(ca, certs)
    client = make_client(ca, certs)
    monkeypatch.chdir(certs)
    frontend = Frontend(state, config_dir, trust=_trusting(ca, client))
    flags = ["--tls", "mtls", "--cert", "~/certs/server.pem", "--key", "server-key.pem"]
    output = served(frontend, *flags, "--client-ca", "ca.pem", "--port", "0", added=(str(project),))

    assert [type(e) for e in frontend.events] == ATTACHED
    assert f"Frontends show a client certificate {certs / 'ca.pem'} signed." in output
    assert frontend.run_file["tls"] == {
        "mutual": True,
        "ca": str(certs / "ca.pem"),
        "hostname": "127.0.0.1",
    }


def test_serve_takes_tls_files_in_the_config_file_from_home_and_the_config_directory(
    monkeypatch: pytest.MonkeyPatch, state: Path, config_dir: Path, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    (config_dir / "tls").mkdir(parents=True)
    home.mkdir()
    ca = make_ca(tmp_path)
    files = make_server(ca, config_dir / "tls")
    files.key.rename(home / "server-key.pem")
    (config_dir / "config.toml").write_text(
        '[server]\nport = 0\ntls = "tls"\ncert = "tls/server.pem"\nkey = "~/server-key.pem"\n'
    )
    frontend = Frontend(state, config_dir, trust=ssl.create_default_context(cafile=ca.path))
    served(frontend)

    assert [type(e) for e in frontend.events] == ATTACHED


def test_serve_over_tls_without_a_key_names_it(tmp_path: Path) -> None:
    files = make_server(make_ca(tmp_path), tmp_path)
    result = runner.invoke(app, ["serve", *QUIET, "--tls", "tls", "--cert", str(files.cert)])
    assert result.exit_code == 2
    assert "needs key" in result.stderr and "--key" in result.stderr


def test_serve_refuses_a_key_others_can_read_with_the_chmod_that_fixes_it(tmp_path: Path) -> None:
    files = make_server(make_ca(tmp_path), tmp_path)
    files.key.chmod(0o644)
    result = runner.invoke(app, ["serve", *QUIET, *_tls_flags(files)])
    assert result.exit_code == 2
    assert f"chmod 600 {files.key}" in result.stderr


def test_serve_refuses_a_key_that_isnt_the_certificates(tmp_path: Path) -> None:
    files = make_server(make_ca(tmp_path), tmp_path)
    mismatched = ServerFiles(files.cert, other_key(tmp_path))
    result = runner.invoke(app, ["serve", *QUIET, *_tls_flags(mismatched)])
    assert result.exit_code == 2
    assert result.stderr.startswith("The certificate and key don't match.")


def test_serve_refuses_an_expired_certificate_naming_its_dates(tmp_path: Path) -> None:
    files = make_server(make_ca(tmp_path), tmp_path, valid_from=-10 * DAY, valid_for=5 * DAY)
    result = runner.invoke(app, ["serve", *QUIET, *_tls_flags(files)])
    assert result.exit_code == 2
    assert result.stderr.startswith("The server certificate has expired.")
    assert re.search(r"valid from \d{4}-\d\d-\d\d .* to \d{4}-", result.stderr)


def test_serve_refuses_a_port_in_use_naming_it(config_dir: Path) -> None:
    with socket.create_server(("127.0.0.1", 0)) as taken:
        port = taken.getsockname()[1]
        result = runner.invoke(app, ["serve", *QUIET, "--port", str(port)])
    assert result.exit_code == 2
    assert f"Can't listen on port {port}" in result.output
    assert "--port" in result.output and str(config_dir / "config.toml") in result.output


@pytest.fixture
def no_identity(no_git_identity: None, project: Path) -> Path:
    """The project, with git configured with a name but no email, so no identity."""
    subprocess.run(["git", "config", "--unset", "user.email"], cwd=project, check=True)
    return project


def test_serve_refuses_a_repository_git_has_no_identity_for(no_identity: Path) -> None:
    result = runner.invoke(app, ["serve", *QUIET, "--add", ".", "--port", "0"])
    assert result.exit_code == 2
    assert result.stderr == (
        f"Git has no identity for commits in {no_identity}: set user.name and user.email"
        ' (git config --global user.name "…"), or mount your ~/.gitconfig into the'
        " container.\n"
    )


def test_adding_a_repository_git_has_no_identity_for_leaves_it_unflagged(
    no_identity: Path, state: Path, config_dir: Path
) -> None:
    result = runner.invoke(app, ["serve", *QUIET, "--add", ".", "--port", "0"])
    assert result.exit_code == 2

    frontend = Frontend(state, config_dir, greet=welcomed)
    output = served(frontend, "--port", "0", added=())
    assert "isn't served" not in output
    [catalog] = [e for e in frontend.events if isinstance(e, Catalog)]
    assert catalog.workspaces == ()


def test_serve_takes_the_identity_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, no_identity: Path, state: Path, config_dir: Path
) -> None:
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "author@example.com")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "committer@example.com")
    output = served(Frontend(state, config_dir), "--port", "0")
    assert f": {no_identity} as its owner." in output


def test_serve_takes_the_identity_from_the_repositorys_config(
    no_identity: Path, state: Path, config_dir: Path
) -> None:
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=no_identity, check=True)
    output = served(Frontend(state, config_dir), "--port", "0")
    assert f": {no_identity} as its owner." in output


@pytest.fixture
def plain(tmp_path: Path) -> Path:
    """A directory outside git, which orbit serves no workspace in."""
    path = tmp_path / "plain"
    path.mkdir()
    return path


def word_plain(path: Path) -> str:
    """Why orbit doesn't serve the directory at ``path``, outside git."""
    return (
        f"{path} isn't a git repository, and Orbit runs agents only in git repositories; run git"
        " init there."
    )


def test_serve_refuses_a_directory_outside_git_leaving_nothing_in_it(
    plain: Path, state: Path
) -> None:
    result = runner.invoke(app, ["serve", *QUIET, "--add", str(plain), "--port", "0"])

    assert result.exit_code == 2
    assert result.stderr == f"{word_plain(plain)}\n"
    assert list(plain.iterdir()) == []
    assert not list((state / "run").glob("*.json"))


def test_a_frontend_adding_a_directory_outside_git_is_refused_and_serves_nothing_there(
    plain: Path, state: Path, config_dir: Path
) -> None:
    def adds(websocket: TlsOnOneThreadClient) -> list[Event]:
        return _changes(websocket, "add", AddWorkspace(path=str(plain)))

    frontend = Frontend(state, config_dir, adds)
    served(frontend, "--port", "0")

    message = f"Can't add {plain}: {word_plain(plain)}"
    assert frontend.events[-1] == CommandRefused(command_id="add", code="invalid", message=message)
    assert _catalogs(frontend.events[len(ATTACHED) :]) == []
    assert list(plain.iterdir()) == []
    with database(state) as connection:
        rows = connection.execute("SELECT path FROM workspaces").fetchall()
    assert rows == [(str(Path.cwd()),)]


def test_a_workspace_flagged_before_thats_outside_git_now_is_skipped_saying_how_to_drop_it(
    state: Path, config_dir: Path, tmp_path: Path
) -> None:
    [was] = _workspace_dirs(tmp_path, "was")
    served(Frontend(state, config_dir), "--port", "0", added=(str(was),))
    shutil.rmtree(was / ".git")

    output = served(Frontend(state, config_dir, greet=welcomed), "--port", "0", added=())

    assert (
        f"Warning: The workspace {was} isn't served: {word_plain(was)} Or run orbit db forget"
        f" {was} to drop its records."
    ) in output


def test_serve_refuses_an_invalid_server_setting(config_dir: Path) -> None:
    config_dir.mkdir()
    path = config_dir / "config.toml"
    path.write_text("[server]\nport = 'high'\n")
    result = runner.invoke(app, ["serve", *QUIET, "--add", "."])
    assert result.exit_code == 2
    assert f"{path}: server.port: " in result.output


def test_serve_exits_1_saying_how_to_start_a_runner_when_none_answers(
    config_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(backend, "RunnerClient", RunnerClient)
    socket = tmp_path / "none.sock"
    config_dir.mkdir()
    (config_dir / "config.toml").write_text(f'[habitats]\nrunner = "unix://{socket}"\n')
    result = runner.invoke(app, ["serve", *QUIET, "--add", "."])
    assert result.exit_code == 1
    assert result.stderr == word_no_runner(str(socket)) + "\n"


def test_serve_refuses_a_revoked_entry_that_isnt_a_sha256_fingerprint(config_dir: Path) -> None:
    config_dir.mkdir()
    path = config_dir / "config.toml"
    path.write_text('[server]\nrevoked = ["3F:A2:9C"]\n')
    result = runner.invoke(app, ["serve", *QUIET, "--add", "."])
    assert result.exit_code == 2
    assert f"{path}: server.revoked" in result.output and "'3F:A2:9C'" in result.output


@pytest.mark.usefixtures("accepting_work")
def test_a_rotated_token_admits_new_frontends_at_once_and_keeps_open_ones(
    state: Path, config_dir: Path
) -> None:
    statuses: list[int] = []
    frontend = Frontend(state, config_dir)

    def rotates(websocket: TlsOnOneThreadClient) -> list[Event]:
        old = (config_dir / "token").read_text().strip()
        TokenFile(config_dir).rotate()
        new = (config_dir / "token").read_text().strip()
        url = str(frontend.run_file["url"])
        with pytest.raises(InvalidStatus) as refused:
            connect(url, additional_headers={"Authorization": f"Bearer {old}"})
        statuses.append(refused.value.response.status_code)
        with connect(url, additional_headers={"Authorization": f"Bearer {new}"}) as other:
            attached(other)
        return adds_a_task(websocket)

    frontend.work = rotates
    served(frontend, "--port", "0")

    assert statuses == [401]
    assert isinstance(frontend.events[-1], CommandAccepted)


def test_serve_refuses_a_token_file_others_can_read(config_dir: Path) -> None:
    config_dir.mkdir()
    token = config_dir / "token"
    token.write_text("secret\n")
    token.chmod(0o644)
    result = runner.invoke(app, ["serve", *QUIET, "--port", "0"])
    assert result.exit_code == 2
    assert f"chmod 600 {token}" in result.output


async def test_the_first_signal_stops_serving_and_a_second_ctrl_c_exits_at_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    exits: list[int] = []
    monkeypatch.setattr(os, "_exit", exits.append)
    stopping = asyncio.Event()
    serve._on_signals(stopping)
    try:
        signal.raise_signal(signal.SIGINT)
        await asyncio.wait_for(stopping.wait(), 5)
        signal.raise_signal(signal.SIGINT)
        await eventually(lambda: exits)
    finally:
        loop = asyncio.get_running_loop()
        for number in (signal.SIGINT, signal.SIGTERM):
            loop.remove_signal_handler(number)
    assert exits == [130]


def test_serve_closes_the_store_when_a_workspace_it_adds_cant_be_served(project: Path) -> None:
    (project / ".orbit").mkdir()
    (project / ".orbit" / "config.toml").write_text("not = [toml\n")
    result = runner.invoke(app, ["serve", *QUIET, "--add", ".", "--port", "0"])

    assert result.exit_code == 2
    assert "Invalid orbit configuration" in result.stderr
    assert not [t for t in threading.enumerate() if t.name.startswith("orbit-sqlite")]


def test_serve_closes_the_store_when_it_cant_listen() -> None:
    with socket.create_server(("127.0.0.1", 0)) as taken:
        port = taken.getsockname()[1]
        result = runner.invoke(app, ["serve", *QUIET, "--port", str(port)])
    assert result.exit_code == 2
    assert not [t for t in threading.enumerate() if t.name.startswith("orbit-sqlite")]


class Unstarted:
    """A server whose start never finishes, noting once it's started and whether it's
    stopped."""

    def __init__(self, *args: object) -> None:
        self.starting = asyncio.Event()
        self.stopped = False
        self.revoked: object = None

    async def start(self) -> str:
        self.starting.set()
        await asyncio.Event().wait()
        raise AssertionError("never")

    async def stop(self, close_session: Callable[[], Awaitable[None]]) -> None:
        self.stopped = True


class StoreGone(WorkspaceHost):
    """A host whose store fails as it opens its latest session."""

    async def open_latest(self) -> None:
        raise StoreFailed("The store is gone.")


def serve_parts(plane: ControlPlane, state: Path) -> serve._ServeParts:
    """What serves ``plane`` on a port the system picks, writing its run file in ``state``."""
    return serve._ServeParts(
        build=lambda: plane,
        settings=ServerSettings(port=0),
        token=lambda: "",
        revoked=lambda: (),
        run_file=RunFile(state),
        local=None,
        banner=lambda url: url,
        served=UNREACHED_WORKSPACES,
    )


async def test_cancelling_serve_as_its_server_starts_stops_the_server_and_closes_the_plane(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    servers: list[Unstarted] = []

    def made(*args: object) -> Unstarted:
        servers.append(Unstarted(*args))
        return servers[-1]

    monkeypatch.setattr(serve, "ControlPlaneServer", made)
    host = host_for(workspace="/src/a", workspace_id="a")
    serving = asyncio.create_task(serve._served(serve_parts(ControlPlane([host]), tmp_path), None))
    await eventually(lambda: servers)
    await asyncio.wait_for(servers[0].starting.wait(), 5)

    serving.cancel()
    await asyncio.gather(serving, return_exceptions=True)

    assert serving.cancelled()
    assert servers[0].stopped
    assert host.closing


async def test_a_store_failing_as_serve_opens_a_latest_session_exits_with_status_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    host = StoreGone(parts_for(workspace="/src/a", workspace_id="a"))

    with pytest.raises(typer.Exit) as exited:
        await serve._served(serve_parts(ControlPlane([host]), tmp_path), None)

    assert exited.value.exit_code == 2
    assert "The store is gone." in capsys.readouterr().err
    assert host.closing


class Capped(ControlPlane):
    """A control plane noting each cap on its coders, and on its check runs, and each gate on
    free memory."""

    def __init__(self, hosts: list[WorkspaceHost]) -> None:
        super().__init__(hosts)
        self.caps: list[int] = []
        self.check_caps: list[int] = []
        self.memory_gates: list[float | None] = []

    def cap_coders(self, limit: int) -> None:
        self.caps.append(limit)
        super().cap_coders(limit)

    def cap_checks(self, limit: int) -> None:
        self.check_caps.append(limit)
        super().cap_checks(limit)

    def gate_memory(self, gigabytes: float | None) -> None:
        self.memory_gates.append(gigabytes)
        super().gate_memory(gigabytes)


async def test_serve_caps_the_coders_running_at_once_as_its_settings_say(tmp_path: Path) -> None:
    plane = Capped([StoreGone(parts_for(workspace="/src/a", workspace_id="a"))])
    parts = replace(serve_parts(plane, tmp_path), settings=ServerSettings(port=0, max_coders=2))

    with pytest.raises(typer.Exit):
        await serve._served(parts, None)

    assert plane.caps == [2]


async def test_serve_caps_the_check_runs_at_once_as_its_settings_say(tmp_path: Path) -> None:
    plane = Capped([StoreGone(parts_for(workspace="/src/a", workspace_id="a"))])
    parts = replace(serve_parts(plane, tmp_path), settings=ServerSettings(port=0, max_checks=1))

    with pytest.raises(typer.Exit):
        await serve._served(parts, None)

    assert plane.check_caps == [1]


@pytest.mark.parametrize("gigabytes", [2.5, None])
async def test_serve_gates_on_free_memory_as_its_settings_say(
    tmp_path: Path, gigabytes: float | None
) -> None:
    plane = Capped([StoreGone(parts_for(workspace="/src/a", workspace_id="a"))])
    settings = ServerSettings(port=0, min_free_memory_gb=gigabytes)
    parts = replace(serve_parts(plane, tmp_path), settings=settings)

    with pytest.raises(typer.Exit):
        await serve._served(parts, None)

    assert plane.memory_gates == [gigabytes]


def test_serve_traces_with_the_telemetry_configured_and_closes_it_before_stopping(
    state: Path,
    config_dir: Path,
    started_telemetry: list[StartedTelemetry],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hosts: list[WorkspaceHost] = []
    planes: list[ControlPlane] = []

    def host(*args: Any, **kwargs: Any) -> WorkspaceHost:
        hosts.append(WorkspaceHost(*args, **kwargs))
        return hosts[-1]

    def plane(*args: Any, **kwargs: Any) -> ControlPlane:
        planes.append(ControlPlane(*args, **kwargs))
        return planes[-1]

    monkeypatch.setattr("orbit.cli.backend.WorkspaceHost", host)
    monkeypatch.setattr("orbit.cli.served.ControlPlane", plane)
    config_dir.mkdir()
    (config_dir / "config.toml").write_text('[telemetry]\nexporter = "console"\n')
    frontend = Frontend(state, config_dir)

    served(frontend, "--port", "0")

    [telemetry] = started_telemetry
    assert telemetry.settings.exporter == "console"
    assert telemetry.run.namespace == "orbit-serve"
    assert (telemetry.run.config_dir, telemetry.run.state_dir) == (config_dir, state)
    assert [served_host.telemetry for served_host in hosts] == [telemetry]
    assert [served_plane.telemetry for served_plane in planes] == [telemetry]
    assert [served_plane.gauges for served_plane in planes] == [telemetry.gauges]
    assert telemetry.closed


@pytest.mark.usefixtures("started_telemetry")
def test_with_the_otlp_exporter_serves_agents_send_their_telemetry_to_its_collector(
    state: Path, config_dir: Path, runners: list[ClaudeCliRunner]
) -> None:
    config_dir.mkdir()
    table = '[telemetry]\nexporter = "otlp"\nendpoint = "http://c:4317"\nprotocol = "grpc"\n'
    (config_dir / "config.toml").write_text(table)

    served(Frontend(state, config_dir), "--port", "0")

    [agents] = runners
    env = agents.env(AGENT_LAUNCH)
    assert env["OTEL_EXPORTER_OTLP_ENDPOINT"] == "http://c:4317"
    assert env["OTEL_EXPORTER_OTLP_PROTOCOL"] == "grpc"


def test_an_invalid_telemetry_setting_stops_serve_naming_the_file_and_the_key(
    config_dir: Path,
) -> None:
    config_dir.mkdir()
    path = config_dir / "config.toml"
    path.write_text('[telemetry]\nexporter = "jaeger"\n')

    result = runner.invoke(app, ["serve", *QUIET, "--port", "0"])

    assert result.exit_code == 2
    assert f"Invalid orbit configuration: {path}: telemetry.exporter: " in result.stderr


def test_a_flag_overrides_the_config_files_setting_and_one_not_given_keeps_it(
    tmp_path: Path,
) -> None:
    (tmp_path / "config.toml").write_text('[server]\nhost = "::1"\nport = 1\n')
    settings = serve._server_settings(tmp_path, {"host": None, "port": 2})
    assert (settings.host, settings.port) == ("::1", 2)


def test_serve_refuses_an_empty_host_naming_the_flag() -> None:
    result = runner.invoke(app, ["serve", *QUIET, "--host", ""])
    assert result.exit_code == 2
    assert result.stderr.startswith(f"{INVALID_CONFIG}--host: ")


def test_serve_refuses_an_invalid_port_naming_the_flag(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(typer.Exit) as exited:
        serve._server_settings(tmp_path, {"port": 70000})
    assert exited.value.exit_code == 2
    assert capsys.readouterr().err.startswith(f"{INVALID_CONFIG}--port: ")
