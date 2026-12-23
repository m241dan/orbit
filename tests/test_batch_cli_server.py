"""``orbit batch start``, ``status``, ``stop``, ``resume`` and ``delete`` against the orbit serve
running here: sending the batch checked here or the command about one, saying the batches it
keeps, and exiting 1 when there's none running, it refuses, or it keeps no batch of the name
asked."""

import os
import ssl
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner, Result

from orbit.agent.external.run_file import RunFile
from orbit.cli import app
from orbit.cli.batch import FOLLOW_NEEDS_NAME, NEEDS_SERVE
from orbit.headless.batch_progress import CLOSED, DETACHED, Finished
from orbit.headless.batch_status import word_batch
from orbit.protocol import (
    BUSY,
    INCOMPATIBLE,
    UNKNOWN,
    BatchChanged,
    Command,
    CommandAccepted,
    DeleteBatch,
    Event,
    Hello,
    ResumeBatch,
    StartBatch,
    StopBatch,
    Welcome,
)
from orbit.protocol.batches import BatchUpdate
from tests.batch_fakes import progress, summary
from tests.overview_fakes import FakeConnection, catalog, refusing
from tests.server_fakes import URL

runner = CliRunner()

BATCH_FILE = """\
name = "bug-sweep"
repos = "repos.txt"

[[stages]]
title = "Analyse"
goal = "Survey the repository."
done = "A bundle describes it."

[[stages]]
title = "Find bugs"
goal = "Find its bugs."
done = "Each bug has a failing test."
"""
KEPT = (
    summary("bug-sweep", progress("/code/one", "running", stage=1, phase=3), progress("/code/two")),
    summary("nightly", progress("/code/three", "failed", "in batch bug-sweep")),
)


@pytest.fixture
def batch_file(tmp_path: Path) -> Path:
    """A batch file of two stages over ``/code/one`` and ``/code/two``, which aren't there."""
    (tmp_path / "repos.txt").write_text("/code/one\n/code/two\n")
    path = tmp_path / "batch.toml"
    path.write_text(BATCH_FILE)
    return path


def _batch(*args: str) -> Result:
    return runner.invoke(app, ["batch", *args])


def greeting(command_id: str) -> Sequence[Event]:
    """Welcome, then a catalog listing the batches :data:`KEPT`."""
    return (
        Welcome(command_id=command_id, server_version="1.0"),
        catalog().model_copy(update={"batches": KEPT}),
    )


def greeting_without_the_batch(command_id: str) -> Sequence[Event]:
    """Welcome, then a catalog listing only the batch ``nightly`` of :data:`KEPT`."""
    return (
        Welcome(command_id=command_id, server_version="1.0"),
        catalog().model_copy(update={"batches": KEPT[1:]}),
    )


@dataclass
class Joined:
    """The orbit serve found running, answering as ``connection`` does, and the URLs
    ``orbit batch`` joined."""

    connection: FakeConnection
    urls: list[str] = field(default_factory=list)

    async def accepts(
        self, url: str, token: str | None, ssl_context: ssl.SSLContext | None = None
    ) -> bool:
        return True

    def joined_client(self, url: str, joining: Any) -> FakeConnection:
        self.urls.append(url)
        return self.connection


@pytest.fixture
def joined(monkeypatch: pytest.MonkeyPatch, state: Path, token_file: Path) -> Joined:
    """An orbit serve running for this account, keeping :data:`KEPT` and accepting batches."""
    fake = Joined(FakeConnection({Hello: greeting}))
    monkeypatch.setattr("orbit.cli.joining.accepts", fake.accepts)
    monkeypatch.setattr("orbit.cli.batch.joined_client", fake.joined_client)
    RunFile(state).write(URL, os.getpid(), None)
    return fake


def test_start_without_a_running_orbit_serve_exits_1_saying_so(batch_file: Path) -> None:
    result = _batch("start", str(batch_file))
    assert result.exit_code == 1
    assert result.stderr.strip() == NEEDS_SERVE


def test_status_without_a_running_orbit_serve_exits_1_saying_so() -> None:
    result = _batch("status")
    assert result.exit_code == 1
    assert result.stderr.strip() == NEEDS_SERVE


def test_start_sends_the_checked_batch_and_exits_0_once_accepted(
    joined: Joined, batch_file: Path
) -> None:
    joined.connection.answers[Hello] = greeting_without_the_batch
    result = _batch("start", str(batch_file))
    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines()[-1] == "Started batch bug-sweep: 2 repositories."
    sent = joined.connection.commands[-1]
    assert isinstance(sent, StartBatch) and sent.spec.repos == ("/code/one", "/code/two")
    assert joined.urls == [URL]
    assert joined.connection.closed


def test_start_sends_the_batch_without_a_repeated_entry(
    joined: Joined, batch_file: Path, tmp_path: Path
) -> None:
    joined.connection.answers[Hello] = greeting_without_the_batch
    (tmp_path / "repos.txt").write_text("/code/one\n/code/two\n/code/one\n")
    result = _batch("start", str(batch_file))
    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines()[-1] == "Started batch bug-sweep: 2 repositories."
    sent = joined.connection.commands[-1]
    assert isinstance(sent, StartBatch) and sent.spec.repos == ("/code/one", "/code/two")


def test_start_says_the_warnings_its_check_finds(joined: Joined, batch_file: Path) -> None:
    result = _batch("start", str(batch_file))
    assert "warning: /code/one doesn't exist; it will fail and the others run." in result.stdout


def test_start_of_a_batch_kept_says_what_its_update_added_dropped_and_kept(
    joined: Joined, batch_file: Path, tmp_path: Path
) -> None:
    (tmp_path / "repos.txt").write_text("/code/two\n/code/three\n")
    updated = summary(
        "bug-sweep",
        progress("/code/one", "running", stage=1, phase=3),
        progress("/code/two"),
        progress("/code/three"),
    )
    joined.connection.answers[StartBatch] = lambda command_id: (
        BatchChanged(batch=updated),
        CommandAccepted(
            command_id=command_id, batch_update=BatchUpdate(added=1, dropped=0, kept=1)
        ),
    )
    result = _batch("start", str(batch_file))
    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines()[-1] == (
        "Updated batch bug-sweep: 1 added, 0 dropped, 1 kept though removed (already started)."
    )


def test_start_refused_says_why_and_exits_1(joined: Joined, batch_file: Path) -> None:
    joined.connection.answers[StartBatch] = refusing(BUSY, "A batch named bug-sweep exists.")
    result = _batch("start", str(batch_file))
    assert result.exit_code == 1
    assert result.stderr.strip() == "A batch named bug-sweep exists."


def test_start_with_errors_exits_1_contacting_no_server(joined: Joined, batch_file: Path) -> None:
    batch_file.write_text(BATCH_FILE.replace('done = "A bundle describes it."\n', ""))
    result = _batch("start", str(batch_file))
    assert result.exit_code == 1
    assert "error: Stage Analyse has no done; say when its goal is met." in result.stdout
    assert joined.urls == []


def test_status_says_a_line_for_each_batch(joined: Joined) -> None:
    result = _batch("status")
    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [word_batch(batch) for batch in KEPT]
    assert joined.connection.closed


def test_status_of_a_batch_says_its_line_then_each_repository(joined: Joined) -> None:
    result = _batch("status", "bug-sweep")
    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        "bug-sweep · running · 0/2 done · 1 running",
        "/code/one · stage 2/2 Find bugs · running · phase 3",
        "/code/two · stage 1/2 Analyse · queued",
    ]


def test_status_of_an_unknown_batch_exits_1(joined: Joined) -> None:
    result = _batch("status", "nope")
    assert result.exit_code == 1
    assert result.stderr.strip() == "No batch named nope."


def test_status_refused_says_why_and_exits_1(joined: Joined) -> None:
    joined.connection.answers[Hello] = refusing(INCOMPATIBLE, "Speak version 3.")
    result = _batch("status")
    assert result.exit_code == 1
    assert result.stderr.strip() == "Speak version 3."


FINISHED = KEPT[0].model_copy(
    update={
        "state": "finished",
        "repos": (
            progress("/code/one", "done", stage=1),
            progress("/code/two", "stuck", "a phase landed nothing"),
        ),
    }
)


def test_start_following_says_each_change_and_the_summary_then_exits_0(
    joined: Joined, batch_file: Path
) -> None:
    joined.connection.answers[Hello] = greeting_without_the_batch
    joined.connection.answers[StartBatch] = lambda command_id: (
        CommandAccepted(command_id=command_id),
        BatchChanged(batch=FINISHED),
    )
    result = _batch("start", str(batch_file), "--follow")
    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines()[-4:] == [
        "Started batch bug-sweep: 2 repositories.",
        "/code/one · stage 2/2 Find bugs · done",
        "/code/two · stage 1/2 Analyse · stuck: a phase landed nothing",
        "Batch bug-sweep finished: 1 done, 1 stuck, 0 failed.",
    ]
    assert joined.connection.closed


def test_status_following_a_batch_says_it_then_its_changes(joined: Joined) -> None:
    joined.connection.answers[Hello] = lambda command_id: (
        *greeting(command_id),
        BatchChanged(batch=KEPT[1]),
        BatchChanged(batch=FINISHED),
    )
    result = _batch("status", "bug-sweep", "--follow")
    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        "bug-sweep · running · 0/2 done · 1 running",
        "/code/one · stage 2/2 Find bugs · running · phase 3",
        "/code/two · stage 1/2 Analyse · queued",
        "/code/one · stage 2/2 Find bugs · done",
        "/code/two · stage 1/2 Analyse · stuck: a phase landed nothing",
        "Batch bug-sweep finished: 1 done, 1 stuck, 0 failed.",
    ]


def test_following_a_lost_connection_says_why_and_exits_1(joined: Joined) -> None:
    def greet_then_end(command_id: str) -> Sequence[Event]:
        joined.connection.end()
        return greeting(command_id)

    joined.connection.answers[Hello] = greet_then_end
    result = _batch("status", "bug-sweep", "--follow")
    assert result.exit_code == 1
    assert result.stderr.strip() == CLOSED


def test_ctrl_c_while_following_detaches_and_exits_130(
    joined: Joined, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def interrupted(*args: object) -> Finished:
        raise KeyboardInterrupt

    monkeypatch.setattr("orbit.cli.batch.read_and_follow", interrupted)
    result = _batch("status", "bug-sweep", "--follow")
    assert result.exit_code == 130
    assert result.stdout.strip() == DETACHED
    assert joined.connection.closed


def test_following_without_a_name_exits_2_saying_to_name_one() -> None:
    result = _batch("status", "--follow")
    assert result.exit_code == 2
    assert result.stderr.strip() == FOLLOW_NEEDS_NAME


@pytest.mark.parametrize(
    ("args", "sent", "said"),
    [
        (
            ("stop", "bug-sweep"),
            StopBatch(name="bug-sweep"),
            "Stopped batch bug-sweep; running phases finish.",
        ),
        (
            ("stop", "bug-sweep", "--now"),
            StopBatch(name="bug-sweep", mode="now"),
            "Stopped batch bug-sweep; its work was cancelled.",
        ),
        (("resume", "bug-sweep"), ResumeBatch(name="bug-sweep"), "Resumed batch bug-sweep."),
        (
            ("delete", "bug-sweep"),
            DeleteBatch(name="bug-sweep"),
            "Deleted batch bug-sweep; its sessions are kept.",
        ),
    ],
)
def test_stop_resume_and_delete_send_their_command_and_say_it_was_done(
    joined: Joined, args: tuple[str, ...], sent: Command, said: str
) -> None:
    result = _batch(*args)
    assert result.exit_code == 0, result.output
    assert result.stdout.strip() == said
    assert joined.connection.commands[-1] == sent
    assert joined.connection.closed


@pytest.mark.parametrize(
    ("command", "kind"),
    [("stop", StopBatch), ("resume", ResumeBatch), ("delete", DeleteBatch)],
)
def test_stop_resume_and_delete_of_an_unknown_batch_say_so_and_exit_1(
    joined: Joined, command: str, kind: type[Command]
) -> None:
    joined.connection.answers[kind] = refusing(UNKNOWN, "No batch named nope.")
    result = _batch(command, "nope")
    assert result.exit_code == 1
    assert result.stderr.strip() == "No batch named nope."


def test_deleting_a_running_batch_says_to_stop_it_first_and_exits_1(joined: Joined) -> None:
    joined.connection.answers[DeleteBatch] = refusing(BUSY, "Stop the batch first.")
    result = _batch("delete", "bug-sweep")
    assert result.exit_code == 1
    assert result.stderr.strip() == "Stop the batch first."


def test_stop_without_a_running_orbit_serve_exits_1_saying_so() -> None:
    result = _batch("stop", "bug-sweep")
    assert result.exit_code == 1
    assert result.stderr.strip() == NEEDS_SERVE
