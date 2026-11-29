"""Starting a batch from a file and stopping, resuming and deleting it, on screen: the picker's
start row and its path box, and the batch view's keys and confirmations."""

from pathlib import Path

from textual.pilot import Pilot
from textual.widgets import Input, OptionList

from orbit.protocol import (
    BUSY,
    BatchesChanged,
    Catalog,
    CommandAccepted,
    CommandRefused,
    DeleteBatch,
    ResumeBatch,
    StartBatch,
    StopBatch,
    WorkspaceEntry,
)
from orbit.protocol.batches import BatchState, BatchSummary
from orbit.tui import Opening, OrbitApp
from orbit.tui.batches import BatchScreen
from orbit.tui.widgets import ConfirmScreen
from orbit.tui.workspaces import WorkspacesScreen
from tests.batch_view_fakes import batch, progress
from tests.tui_fakes import FakeLink, FakeSession, changes, feed_events
from tests.waiting import eventually

W3 = WorkspaceEntry(id="W3", label="three", path="/src/three", sessions=())
BATCH_FILE = """\
name = "bug-sweep"
repos = "repos.txt"

[[stages]]
title = "Map"
goal = "Map it."
done = "Mapped."
"""


def connected() -> tuple[OrbitApp, FakeSession]:
    """An app linked to a control plane, run in ``/src/three``, and its session."""
    session = FakeSession()
    session.attached = True
    return OrbitApp(session, FakeLink(), Opening(repository="/src/three")), session


def served(*batches: BatchSummary) -> Catalog:
    return Catalog(workspaces=(W3,), agents=(), triggers=(), lanes=(), batches=batches)


def rows(screen: WorkspacesScreen) -> list[str]:
    options = screen.query_one(OptionList)
    return [str(options.get_option_at_index(i).prompt) for i in range(options.option_count)]


def last_id(session: FakeSession) -> str:
    return session.envelopes[-1].command_id


async def start_from(app: OrbitApp, session: FakeSession, pilot: Pilot[None], path: str) -> None:
    """Pick ``Start a batch from a file…``, enter ``path`` and let the file be read."""
    await feed_events(session, pilot, served())
    picker = app.screen
    assert isinstance(picker, WorkspacesScreen)
    assert rows(picker) == [
        "three · /src/three",
        "Start a batch from a file…",
        "Add a path or URL…",
    ]
    await pilot.press("j", "enter")
    box = picker.query_one(Input)
    assert box.display
    box.value = path
    await pilot.press("enter")
    await eventually(lambda: changes(session) or picker.note)


async def test_a_valid_file_sends_start_batch_and_opens_its_view_once_accepted(
    tmp_path: Path,
) -> None:
    (tmp_path / "repos.txt").write_text("one\n")
    (tmp_path / "batch.toml").write_text(BATCH_FILE)
    app, session = connected()
    async with app.run_test() as pilot:
        await start_from(app, session, pilot, str(tmp_path / "batch.toml"))
        [start] = changes(session)
        assert isinstance(start, StartBatch)
        assert start.spec.repos == (str(tmp_path / "one"),)
        started = batch((progress(str(tmp_path / "one"), "queued"),))
        await feed_events(
            session,
            pilot,
            CommandAccepted(command_id=last_id(session)),
            BatchesChanged(batches=(started,)),
        )
        assert isinstance(app.screen, BatchScreen)


async def test_a_missing_file_says_so_under_the_list(tmp_path: Path) -> None:
    app, session = connected()
    async with app.run_test() as pilot:
        await start_from(app, session, pilot, str(tmp_path / "gone.toml"))
        picker = app.screen
        assert isinstance(picker, WorkspacesScreen)
        assert (picker.note or "").startswith("error: Can't read the batch file ")
        assert changes(session) == []


async def test_a_file_problem_shows_its_stage_title_with_brackets_as_written(
    tmp_path: Path,
) -> None:
    (tmp_path / "repos.txt").write_text("one\n")
    (tmp_path / "batch.toml").write_text(
        BATCH_FILE.replace('"Map"', '"[WIP] Map"').replace('done = "Mapped."\n', "")
    )
    app, session = connected()
    async with app.run_test() as pilot:
        await start_from(app, session, pilot, str(tmp_path / "batch.toml"))
        picker = app.screen
        assert isinstance(picker, WorkspacesScreen)
        assert (picker.note or "").startswith("error: Stage [WIP] Map has no done")
        assert changes(session) == []


async def batch_view(session: FakeSession, pilot: Pilot[None], state: BatchState) -> None:
    """Open the batch view of a batch ``state`` with a repository running."""
    sweep = batch((progress("/src/one", "running"),), state=state)
    await feed_events(session, pilot, served(sweep))
    await pilot.press("j", "enter")


async def test_the_batch_view_lists_its_keys() -> None:
    app, session = connected()
    async with app.run_test() as pilot:
        await batch_view(session, pilot, "running")
        assert isinstance(app.screen, BatchScreen)
        assert str(app.screen.query_one("Vertical").border_subtitle) == (
            "j/k move · enter open · s stop · S stop now · r resume · x delete · esc back"
        )


async def test_s_stops_the_batch_letting_its_phases_finish() -> None:
    app, session = connected()
    async with app.run_test() as pilot:
        await batch_view(session, pilot, "running")
        await pilot.press("s", "r")
        assert changes(session) == [StopBatch(name="bug-sweep", mode="finish")]


async def test_shift_s_then_y_stops_it_now_and_n_sends_nothing() -> None:
    app, session = connected()
    async with app.run_test() as pilot:
        await batch_view(session, pilot, "running")
        await pilot.press("S")
        assert isinstance(app.screen, ConfirmScreen)
        assert app.screen.message == "Cancel the running work in 1 repository?"
        await pilot.press("n")
        assert changes(session) == []
        await pilot.press("S", "y")
        assert changes(session) == [StopBatch(name="bug-sweep", mode="now")]


async def test_r_resumes_a_stopped_batch() -> None:
    app, session = connected()
    async with app.run_test() as pilot:
        await batch_view(session, pilot, "stopped")
        await pilot.press("r")
        assert changes(session) == [ResumeBatch(name="bug-sweep")]


async def test_x_then_y_deletes_and_a_refusal_shows_under_the_list() -> None:
    app, session = connected()
    async with app.run_test() as pilot:
        await batch_view(session, pilot, "running")
        await pilot.press("x", "y")
        assert changes(session) == [DeleteBatch(name="bug-sweep")]
        refused = CommandRefused(
            command_id=last_id(session), code=BUSY, message="Stop the batch first."
        )
        await feed_events(session, pilot, refused)
        screen = app.screen
        assert isinstance(screen, BatchScreen)
        assert screen.note == "Stop the batch first."
