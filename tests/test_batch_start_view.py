"""Starting a batch from a file in the workspace picker, without Textual: asking for the file,
showing its problems and sending nothing, or sending StartBatch and opening the batch's view once
it's accepted and listed."""

from orbit.protocol import (
    BatchesChanged,
    Catalog,
    CommandAccepted,
    CommandRefused,
    StartBatch,
    WorkspaceEntry,
)
from orbit.protocol.batches import BatchFileError, BatchProblem, BatchSpec
from orbit.tui.view.navigation import Navigation
from orbit.tui.view.opening import Opening
from orbit.tui.view.workspace_picker import WorkspacePicker
from orbit.tui.view.workspaces import BATCH_FILE_PLACEHOLDER, PATH_PLACEHOLDER
from tests.batch_view_fakes import STAGES, batch, progress
from tests.desk_fakes import Backend
from tests.navigation_fakes import Modals, WorkspacePickerView, changes, fed, navigating

W3 = WorkspaceEntry(id="W3", label="three", path="/src/three", sessions=())
SERVED = Catalog(workspaces=(W3,), agents=(), triggers=(), lanes=())
START_ROW = "Start a batch from a file…"
SPEC = BatchSpec(name="bug-sweep", repos=("/src/one",), stages=STAGES)
STARTED = batch((progress("/src/one", "queued"),))
MISSING_DONE = BatchFileError(
    kind="invalid",
    problems=(
        BatchProblem(
            severity="error",
            concerns="Map",
            message="Stage Map has no done; say when its goal is met.",
        ),
    ),
)

type Opened = tuple[Navigation, Modals, Backend, WorkspacePicker, WorkspacePickerView]


async def picker_open() -> Opened:
    """The workspace picker at startup over a link of :data:`SERVED`, with the batch files
    ``/b/good.toml`` and ``/b/bad.toml``."""
    navigation, modals, backend = navigating(Opening(repository="/src/three"), linked=True)
    modals.batch_files = {"/b/good.toml": SPEC, "/b/bad.toml": MISSING_DONE}
    await fed(navigation, modals, backend, SERVED)
    picker, view = modals.workspaces, modals.workspaces_view
    assert picker is not None
    assert isinstance(view, WorkspacePickerView)
    return navigation, modals, backend, picker, view


async def typed(picker: WorkspacePicker, path: str) -> None:
    """Pick ``Start a batch from a file…`` and enter ``path``."""
    await picker.choose(1)
    await picker.typed(path)


def last_id(backend: Backend) -> str:
    return backend.sent[-1].command_id


def accepted(backend: Backend) -> CommandAccepted:
    """Accepting the last command sent."""
    return CommandAccepted(command_id=last_id(backend))


async def test_the_start_row_comes_after_the_batches() -> None:
    _, _, _, _, view = await picker_open()
    assert view.rows == ["three · /src/three", START_ROW, "Add a path or URL…"]


async def test_picking_the_start_row_asks_for_a_batch_file_on_this_machine() -> None:
    _, _, _, picker, view = await picker_open()
    await picker.choose(1)
    assert view.box == ""
    assert view.placeholder == BATCH_FILE_PLACEHOLDER
    assert view.hint == "enter start · esc back"
    picker.back()
    assert view.box is None


async def test_a_valid_file_sends_one_start_batch_and_opens_its_view_once_listed() -> None:
    navigation, modals, backend, picker, view = await picker_open()
    await typed(picker, " /b/good.toml ")
    assert view.box is None
    assert changes(backend) == [StartBatch(spec=SPEC)]
    await fed(navigation, modals, backend, accepted(backend))
    assert modals.batch is None
    await fed(navigation, modals, backend, BatchesChanged(batches=(STARTED,)))
    shown = modals.batch
    assert shown is not None
    assert shown.name == "bug-sweep"
    assert changes(backend) == [StartBatch(spec=SPEC)]


async def test_a_batch_listed_already_opens_once_accepted() -> None:
    navigation, modals, backend, picker, _ = await picker_open()
    await fed(navigation, modals, backend, BatchesChanged(batches=(STARTED,)))
    await typed(picker, "/b/good.toml")
    await fed(navigation, modals, backend, accepted(backend))
    assert modals.batch is not None


async def test_a_batch_started_while_another_screen_is_over_the_picker_opens_once_after() -> None:
    navigation, modals, backend, picker, view = await picker_open()
    await typed(picker, "/b/good.toml")
    view.is_active = False
    await fed(navigation, modals, backend, accepted(backend))
    await fed(navigation, modals, backend, BatchesChanged(batches=(STARTED,)))
    assert modals.batch is None
    view.is_active = True
    picker.show((W3,), (), (STARTED,))
    shown = modals.batch
    assert shown is not None
    assert shown.name == "bug-sweep"
    picker.show((W3,), (), (STARTED,))
    assert modals.batch is shown


async def test_a_file_with_a_stage_missing_done_shows_why_and_sends_nothing() -> None:
    _, _, backend, picker, view = await picker_open()
    await typed(picker, "/b/bad.toml")
    assert view.note == "error: Stage Map has no done; say when its goal is met."
    assert changes(backend) == []


async def test_a_missing_file_says_so_under_the_list() -> None:
    _, _, backend, picker, view = await picker_open()
    await typed(picker, "/b/gone.toml")
    assert view.note == "error: Can't read the batch file /b/gone.toml"
    assert changes(backend) == []


async def test_an_empty_path_does_nothing() -> None:
    _, _, backend, picker, view = await picker_open()
    await typed(picker, "  ")
    assert view.box == ""
    assert changes(backend) == []


async def test_a_refusal_shows_under_the_list_and_opens_nothing() -> None:
    navigation, modals, backend, picker, view = await picker_open()
    await typed(picker, "/b/good.toml")
    refused = CommandRefused(command_id=last_id(backend), code="invalid", message="No serve.")
    await fed(navigation, modals, backend, refused, BatchesChanged(batches=(STARTED,)))
    assert view.note == "No serve."
    assert modals.batch is None


async def test_an_acceptance_after_the_picker_closed_opens_nothing() -> None:
    navigation, modals, backend, picker, view = await picker_open()
    await typed(picker, "/b/good.toml")
    view.is_attached = False
    await fed(navigation, modals, backend, accepted(backend))
    picker.show((W3,), (), (STARTED,))
    assert modals.batch is None


async def test_the_path_box_takes_paths_to_add_again_after_a_batch_file() -> None:
    _, _, _, picker, view = await picker_open()
    await picker.choose(1)
    picker.back()
    picker.type_path()
    assert view.placeholder == PATH_PLACEHOLDER
    assert view.hint == "enter add · esc back"
