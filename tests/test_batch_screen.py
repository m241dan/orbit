"""The batch view on screen: opened from a batch's row in the workspace picker, following the
batches, going back, and moving to a repository's batch session."""

from textual.widgets import OptionList, Static

from orbit.protocol import (
    Attach,
    BatchesChanged,
    Catalog,
    SessionSummary,
    WorkspaceEntry,
)
from orbit.tui import Opening, OrbitApp
from orbit.tui.batches import BatchScreen
from orbit.tui.workspaces import WorkspacesScreen
from tests.batch_view_fakes import batch, held, progress
from tests.tui_fakes import FakeLink, FakeSession, changes, feed_events

TODAY_1 = SessionSummary(id="t1", name="today", active=True)
SWEEP_1 = SessionSummary(id="s1", name="batch: [b]sweep")
W1 = WorkspaceEntry(id="W1", label="one", path="/src/one", sessions=(TODAY_1, SWEEP_1))
W3 = WorkspaceEntry(id="W3", label="three", path="/src/three", sessions=())
RUNNING = progress("/src/one", "running", "W1", stage=1, phase=3)
QUEUED = progress("/src/two", "queued")
SWEEP = batch((RUNNING, QUEUED), name="[b]sweep")
SWEEP_ROW = "Batch [b]sweep · running · 0/2 done · 1 running"
START_ROW = "Start a batch from a file…"
SERVED = Catalog(workspaces=(W1, W3), agents=(), triggers=(), lanes=(), batches=(SWEEP,))


def connected() -> tuple[OrbitApp, FakeSession]:
    """An app linked to a control plane, run in ``/src/three``, and its session."""
    session = FakeSession()
    session.attached = True
    return OrbitApp(session, FakeLink(), Opening(repository="/src/three")), session


def rows(screen: WorkspacesScreen | BatchScreen) -> list[str]:
    options = screen.query_one(OptionList)
    return [str(options.get_option_at_index(i).prompt) for i in range(options.option_count)]


def batch_screen(app: OrbitApp) -> BatchScreen:
    screen = app.screen
    assert isinstance(screen, BatchScreen)
    return screen


def title(screen: BatchScreen) -> str:
    return str(screen.query_one("#batch-title", Static).content)


async def test_enter_on_a_batch_row_opens_its_view_as_plain_text() -> None:
    app, session = connected()
    async with app.run_test() as pilot:
        await feed_events(session, pilot, SERVED)
        picker = app.screen
        assert isinstance(picker, WorkspacesScreen)
        assert rows(picker) == ["three · /src/three", SWEEP_ROW, START_ROW, "Add a path or URL…"]
        await pilot.press("j", "enter")
        screen = batch_screen(app)
        assert title(screen) == SWEEP_ROW
        assert rows(screen) == [
            "one · stage 2/2 Find bugs · running · phase 3",
            "/src/two · stage 1/2 Map · queued",
        ]
        assert str(screen.query_one("Vertical").border_subtitle) == (
            "j/k move · enter open · s stop · S stop now · r resume · x delete · esc back"
        )


async def test_the_view_follows_the_batches_and_escape_goes_back() -> None:
    app, session = connected()
    async with app.run_test() as pilot:
        await feed_events(session, pilot, SERVED)
        await pilot.press("j", "enter")
        failed = held("/src/two", "failed", "not a git repository")
        await feed_events(
            session, pilot, BatchesChanged(batches=(batch((RUNNING, failed), name="[b]sweep"),))
        )
        screen = batch_screen(app)
        assert rows(screen)[1] == "/src/two · stage 1/2 Map · failed: not a git repository"
        assert title(screen) == f"{SWEEP_ROW} · 1 failed"
        await pilot.press("escape")
        assert isinstance(app.screen, WorkspacesScreen)


async def test_enter_on_a_queued_repository_says_not_started_yet() -> None:
    app, session = connected()
    async with app.run_test() as pilot:
        await feed_events(session, pilot, SERVED)
        await pilot.press("j", "enter", "j", "enter")
        screen = batch_screen(app)
        assert screen.note == "Not started yet."
        assert changes(session) == []


async def test_enter_on_a_running_repository_attaches_to_its_batch_session() -> None:
    app, session = connected()
    async with app.run_test() as pilot:
        await feed_events(session, pilot, SERVED)
        await pilot.press("j", "enter", "enter")
        await pilot.pause()
        assert not isinstance(app.screen, BatchScreen | WorkspacesScreen)
        assert changes(session) == [Attach(workspace="W1", session="s1")]


async def test_a_pick_of_a_repository_gone_since_does_nothing() -> None:
    app, session = connected()
    async with app.run_test() as pilot:
        await feed_events(session, pilot, SERVED)
        await pilot.press("j", "enter")
        options = batch_screen(app).query_one(OptionList)
        gone = options.get_option_at_index(1)
        await feed_events(
            session, pilot, BatchesChanged(batches=(batch((RUNNING,), name="[b]sweep"),))
        )
        options.post_message(OptionList.OptionSelected(options, gone, 1))
        await pilot.pause()
        assert batch_screen(app).note is None
        assert changes(session) == []
