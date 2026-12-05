"""Batches in the workspace picker, without Textual: a row per batch hiding its workspaces, the
batch view it opens following the batches, and moving to a repository's batch session from it."""

from orbit.protocol import (
    ActivateSession,
    Attach,
    BatchChanged,
    BatchDeleted,
    Catalog,
    CommandRefused,
    RunTasks,
    SessionRef,
    SessionSummary,
    WorkspaceEntry,
)
from orbit.tui.view.batches import BatchList
from orbit.tui.view.navigation import Navigation
from orbit.tui.view.opening import Opening
from orbit.tui.view.workspace_picker import WorkspacePicker
from tests.batch_view_fakes import batch, held, progress
from tests.desk_fakes import Backend
from tests.navigation_fakes import ModalBatchView, Modals, changes, fed, navigating
from tests.tui_fakes import opened

TODAY_1 = SessionSummary(id="t1", name="today", active=True)
SWEEP_1 = SessionSummary(id="s1", name="batch: bug-sweep")
TODAY_3 = SessionSummary(id="t3", name="mine", active=True)
W1 = WorkspaceEntry(id="W1", label="one", path="/src/one", sessions=(TODAY_1, SWEEP_1))
W2 = WorkspaceEntry(id="W2", label="two", path="/src/two", sessions=())
W3 = WorkspaceEntry(id="W3", label="three", path="/src/three", sessions=(TODAY_3,))
W3_ROW = "three · /src/three · mine, idle"
SWEEP = batch(
    (
        progress("/src/one", "running", "W1", stage=1, phase=3),
        progress("/src/two", "queued", "W2"),
    )
)
SWEEP_ROW = "Batch bug-sweep · running · 0/2 done · 1 running"
START_ROW = "Start a batch from a file…"
ADD_ROW = "Add a path or URL…"
ONE_ROW = "one · stage 2/2 Find bugs · running · phase 3"
TWO_ROW = "two · stage 1/2 Map · queued"
SERVED = Catalog(workspaces=(W1, W2, W3), agents=(), triggers=(), lanes=(), batches=(SWEEP,))


async def picker_open(repository: str = "/src/three") -> tuple[Modals, Backend, WorkspacePicker]:
    """The workspace picker at startup over a link, run in ``repository``, of :data:`SERVED`."""
    navigation, modals, backend = navigating(Opening(repository=repository), linked=True)
    await fed(navigation, modals, backend, SERVED)
    picker = modals.workspaces
    assert picker is not None
    return modals, backend, picker


def rows(modals: Modals) -> list[str]:
    assert modals.workspaces_view is not None
    return modals.workspaces_view.rows


async def batch_open(modals: Modals, picker: WorkspacePicker) -> BatchList:
    """Open the batch view from its row, as enter does."""
    await picker.choose(1)
    await modals.settle()
    shown = modals.batch
    assert shown is not None
    return shown


def batch_view(shown: BatchList) -> ModalBatchView:
    view = shown._view
    assert isinstance(view, ModalBatchView)
    return view


async def test_the_picker_lists_a_row_per_batch_hiding_its_workspaces() -> None:
    modals, _, _ = await picker_open()
    assert rows(modals) == [W3_ROW, SWEEP_ROW, START_ROW, ADD_ROW]


async def test_deleting_the_batch_brings_its_workspaces_back() -> None:
    navigation, modals, backend = navigating(Opening(repository="/src/three"), linked=True)
    await fed(navigation, modals, backend, SERVED, BatchDeleted(name="bug-sweep"))
    assert rows(modals)[:3] == [
        "one · /src/one · today, idle",
        "two · /src/two",
        W3_ROW,
    ]
    assert rows(modals)[3:] == [START_ROW, ADD_ROW]


async def test_removing_on_a_batch_row_asks_nothing() -> None:
    modals, backend, picker = await picker_open()
    assert modals.workspaces_view is not None
    modals.workspaces_view.highlighted = 1
    picker.remove()
    assert modals.questions == []
    assert changes(backend) == []


async def test_enter_on_a_batch_opens_its_view_of_every_repository() -> None:
    modals, _, picker = await picker_open()
    shown = await batch_open(modals, picker)
    assert str(shown.title) == SWEEP_ROW
    assert [str(label) for label in shown.labels] == [ONE_ROW, TWO_ROW]
    assert modals.workspaces is picker


async def test_the_batch_view_follows_the_batches_changing() -> None:
    navigation, modals, backend = navigating(Opening(repository="/src/three"), linked=True)
    await fed(navigation, modals, backend, SERVED)
    picker = modals.workspaces
    assert picker is not None
    shown = await batch_open(modals, picker)
    stuck = held("/src/two", "stuck", "the planner planned nothing more", "W2")
    changed = batch((SWEEP.repos[0], stuck))
    await fed(navigation, modals, backend, BatchChanged(batch=changed))
    assert batch_view(shown).rows == [
        ONE_ROW,
        "two · stage 1/2 Map · stuck: the planner planned nothing more",
    ]
    assert rows(modals)[1] == "Batch bug-sweep · running · 0/2 done · 1 running · 1 stuck"


async def test_the_batch_view_goes_back_once_the_batch_is_deleted() -> None:
    navigation, modals, backend = navigating(Opening(repository="/src/three"), linked=True)
    await fed(navigation, modals, backend, SERVED)
    picker = modals.workspaces
    assert picker is not None
    await batch_open(modals, picker)
    await fed(navigation, modals, backend, BatchDeleted(name="bug-sweep"))
    await fed(navigation, modals, backend, BatchDeleted(name="bug-sweep"))
    assert modals.batch is None
    assert modals.workspaces is picker


async def test_escape_in_the_batch_view_goes_back_to_the_picker() -> None:
    modals, backend, picker = await picker_open()
    shown = await batch_open(modals, picker)
    shown.back()
    await modals.settle()
    assert modals.batch is None
    assert modals.workspaces is picker
    assert changes(backend) == []


async def test_enter_on_a_running_repository_attaches_to_its_batch_session() -> None:
    modals, backend, picker = await picker_open()
    shown = await batch_open(modals, picker)
    shown.choose(0)
    await modals.settle()
    assert modals.workspaces is None
    assert changes(backend) == [Attach(workspace="W1", session="s1")]


async def test_enter_on_a_queued_repository_says_not_started_and_sends_nothing() -> None:
    modals, backend, picker = await picker_open()
    shown = await batch_open(modals, picker)
    shown.choose(1)
    await modals.settle()
    assert batch_view(shown).note == "Not started yet."
    assert modals.batch is shown
    assert changes(backend) == []


async def test_the_batch_view_attaches_to_a_batch_session_served_while_it_is_open() -> None:
    navigation, modals, backend = navigating(Opening(repository="/src/three"), linked=True)
    await fed(navigation, modals, backend, SERVED)
    picker = modals.workspaces
    assert picker is not None
    shown = await batch_open(modals, picker)
    shown.choose(1)
    await modals.settle()
    assert batch_view(shown).note == "Not started yet."
    w2 = W2.model_copy(update={"sessions": (SessionSummary(id="s2", name="batch: bug-sweep"),)})
    await fed(navigation, modals, backend, SERVED.model_copy(update={"workspaces": (W1, w2, W3)}))
    shown.choose(1)
    await modals.settle()
    assert changes(backend) == [Attach(workspace="W2", session="s2")]


async def test_the_batch_session_viewed_read_only_offers_to_activate_it() -> None:
    navigation, modals, backend = navigating(Opening(repository="/src/three"), linked=True)
    await fed(navigation, modals, backend, SERVED)
    picker = modals.workspaces
    assert picker is not None
    (await batch_open(modals, picker)).choose(0)
    await modals.settle()
    read_only = {"active": False, "open_session": SessionRef(id="t1", name="today")}
    snapshot = opened(SWEEP_1).model_copy(update=read_only)
    await fed(navigation, modals, backend, snapshot)
    assert navigation.place.workspace == "W1"
    assert navigation.place.attached == "s1"
    assert len(modals.offers) == 1
    await modals.answer_offer(0)
    assert changes(backend)[-1] == ActivateSession(session="s1")


async def test_a_refused_attach_opens_the_workspaces_session_picker_saying_why() -> None:
    navigation, modals, backend = navigating(Opening(repository="/src/three"), linked=True)
    await fed(navigation, modals, backend, SERVED)
    picker = modals.workspaces
    assert picker is not None
    (await batch_open(modals, picker)).choose(0)
    await modals.settle()
    command_id = backend.sent[-1].command_id
    refusal = CommandRefused(command_id=command_id, code="busy", message="Busy")
    await fed(navigation, modals, backend, refusal)
    assert modals.sessions is not None
    assert modals.sessions.workspace == "W1"
    assert modals.sessions_view is not None
    assert modals.sessions_view.note == "Busy"


async def test_picking_the_batch_session_already_viewed_sends_nothing() -> None:
    navigation, modals, backend = navigating(Opening(repository="/src/three"), linked=True)
    await fed(navigation, modals, backend, SERVED)
    navigation.place.workspace, navigation.place.attached = "W1", "s1"
    await navigation.place.attach_session(Attach(workspace="W1", session="s1"))
    assert changes(backend) == []


async def test_picking_a_batch_session_in_the_workspace_viewed_stays_there() -> None:
    navigation, modals, backend = navigating(Opening(repository="/src/three"), linked=True)
    await fed(navigation, modals, backend, SERVED)
    navigation.place.workspace, navigation.place.attached = "W1", "t1"
    moves = modals.moves
    await navigation.place.attach_session(Attach(workspace="W1", session="s1"))
    assert changes(backend) == [Attach(workspace="W1", session="s1")]
    assert modals.moves == moves


async def test_a_batch_session_picked_at_startup_sends_the_opening_command_once() -> None:
    opening = Opening(command=RunTasks(), repository="/src/three")
    navigation, modals, backend = navigating(opening, linked=True)
    await fed(navigation, modals, backend, SERVED)
    picker = modals.workspaces
    assert picker is not None
    (await batch_open(modals, picker)).choose(0)
    await modals.settle()
    assert changes(backend) == [Attach(workspace="W1", session="s1"), RunTasks()]
    navigation.workspaces.lost()
    await modals.settle()
    again = modals.workspaces
    assert again is not None
    await again.choose(0)
    await modals.settle()
    assert changes(backend)[2:] == [Attach(workspace="W3", session="t3")]


async def picked_plain_at_startup(navigation: Navigation, modals: Modals) -> None:
    """Pick the workspace run in from the workspace picker opened again as at startup."""
    navigation.workspaces.lost()
    await modals.settle()
    again = modals.workspaces
    assert again is not None
    await again.choose(0)
    await modals.settle()


async def test_a_batch_attach_at_startup_failing_to_send_holds_the_opening_command() -> None:
    opening = Opening(command=RunTasks(), repository="/src/three")
    navigation, modals, backend = navigating(opening, linked=True)
    await fed(navigation, modals, backend, SERVED)
    picker = modals.workspaces
    assert picker is not None
    backend.send_error = RuntimeError("the backend is gone")
    (await batch_open(modals, picker)).choose(0)
    await modals.settle()
    assert changes(backend) == [Attach(workspace="W1", session="s1")]
    backend.send_error = None
    await picked_plain_at_startup(navigation, modals)
    assert changes(backend)[1:] == [Attach(workspace="W3", session="t3"), RunTasks()]


async def test_the_batch_session_viewed_picked_at_startup_holds_the_opening_command() -> None:
    opening = Opening(command=RunTasks(), repository="/src/three")
    navigation, modals, backend = navigating(opening, linked=True)
    await fed(navigation, modals, backend, SERVED)
    picker = modals.workspaces
    assert picker is not None
    navigation.place.workspace, navigation.place.attached = "W1", "s1"
    (await batch_open(modals, picker)).choose(0)
    await modals.settle()
    assert changes(backend) == []
    await picked_plain_at_startup(navigation, modals)
    assert changes(backend) == [Attach(workspace="W3", session="t3"), RunTasks()]


async def test_a_refused_batch_attach_at_startup_reopens_the_session_picker_at_startup() -> None:
    opening = Opening(command=RunTasks(), repository="/src/three")
    navigation, modals, backend = navigating(opening, linked=True)
    await fed(navigation, modals, backend, SERVED)
    picker = modals.workspaces
    assert picker is not None
    (await batch_open(modals, picker)).choose(0)
    await modals.settle()
    command_id = backend.sent[-2].command_id
    refusal = CommandRefused(command_id=command_id, code="busy", message="Busy")
    await fed(navigation, modals, backend, refusal)
    assert modals.sessions is not None
    assert modals.sessions.startup
    assert modals.sessions.resume


async def test_a_batch_session_picked_later_sends_no_opening_command() -> None:
    opening = Opening(command=RunTasks(), repository="/src/three")
    navigation, modals, backend = navigating(opening, linked=True)
    await fed(navigation, modals, backend, SERVED)
    first = modals.workspaces
    assert first is not None
    await first.choose(0)
    await modals.settle()
    navigation.workspaces.open()
    await modals.settle()
    picker = modals.workspaces
    assert picker is not None
    (await batch_open(modals, picker)).choose(0)
    await modals.settle()
    assert changes(backend)[2:] == [Attach(workspace="W1", session="s1")]
    command_id = backend.sent[-1].command_id
    refusal = CommandRefused(command_id=command_id, code="busy", message="Busy")
    await fed(navigation, modals, backend, refusal)
    assert modals.sessions is not None
    assert not modals.sessions.startup
