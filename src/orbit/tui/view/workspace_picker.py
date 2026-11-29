"""The picker of the workspaces a control plane serves, without the screen showing it: which rows
it lists, picking, adding and removing workspaces, and the clones under way."""

from collections.abc import Awaitable, Callable, Sequence
from typing import Literal, Protocol

from orbit.protocol import (
    CONTROL_PLANE_STREAM,
    AddWorkspace,
    AgentRef,
    Attach,
    ListDirectory,
    RemoveWorkspace,
    StartBatch,
    Watch,
    WorkspaceCloning,
    WorkspaceEntry,
)
from orbit.protocol.batches import BatchFileError, BatchSpec, BatchSummary
from orbit.tui.view.actions import action
from orbit.tui.view.batches import BatchChange, BatchList, Closed
from orbit.tui.view.confirm import Question
from orbit.tui.view.outcomes import Awaited
from orbit.tui.view.typing_list import Label, TypingList, TypingListView
from orbit.tui.view.workspaces import (
    ADD_PATH,
    BATCH_FILE_HINT,
    BATCH_FILE_PLACEHOLDER,
    CANCEL_INDEX,
    PATH_HINT,
    PATH_PLACEHOLDER,
    REMOVE_MESSAGE,
    START_BATCH,
    WORKSPACES_HINTS,
    WorkspaceRow,
    add_command,
    added_workspace,
    find_batch,
    preselected,
    removal,
    remove_choices,
    remove_title,
    row_key,
    row_label,
    word_file_error,
    workspace_rows,
)

WorkspaceChange = AddWorkspace | RemoveWorkspace | Watch | ListDirectory | StartBatch | BatchChange
"""What the workspace picker and the screens it opens send: adding or removing a workspace, the
streams to watch, listing a directory, starting a batch, or changing one."""
Change = Callable[[WorkspaceChange, Awaited], Awaitable[object]]
"""Sends a :data:`WorkspaceChange` to the backend, awaiting its outcome as told; whatever it
returns is ignored."""
Explored = Callable[[str | AddWorkspace | None], Awaitable[None]]
"""Takes what the explorer closed with: the id of a workspace to open, the ``AddWorkspace``
accepted, or none."""
Answered = Callable[[int | None], Awaitable[None]]
"""Takes the index of the choice picked, or none."""
WorkspacePick = str | Attach | None
"""What the workspace picker closes with: the id of the workspace picked, attaching to a batch
session picked in the batch view, or none."""
BoxUse = Literal["path", "batch_file"]
"""What the picker's text box takes: a path or URL to add, or a batch file's path to start."""


class WorkspacePickerView(TypingListView[WorkspacePick], Protocol):
    """What the workspace picker shows, the screens it opens over itself, and where it sends
    its commands."""

    async def change(self, command: WorkspaceChange, awaited: Awaited) -> object:
        """Send ``command`` to the backend, awaiting its outcome as told."""
        ...

    async def read_batch(self, path: str) -> BatchSpec | BatchFileError:
        """The batch the batch file at ``path`` on this machine describes, with its repository
        list's entries, or why it can't be read or is refused."""
        ...

    def show_box_placeholder(self, placeholder: str) -> None:
        """Show ``placeholder`` in the text box while it's empty."""
        ...

    @property
    def is_active(self) -> bool:
        """Whether no other screen is over the picker."""
        ...

    def explore(self, explored: Explored) -> None:
        """Open the explorer over the server's directories, calling ``explored`` with what it
        closes with."""
        ...

    def ask(self, question: Question, answered: Answered) -> None:
        """Ask ``question``, calling ``answered`` with the index of the choice picked."""
        ...

    def open_batch(
        self,
        name: str,
        batches: Sequence[BatchSummary],
        workspaces: Sequence[WorkspaceEntry],
        closed: Closed,
    ) -> BatchList:
        """Open the batch view of the batch ``name`` among ``batches``, over ``workspaces``,
        calling ``closed`` with what it closes with by itself; returns it."""
        ...


class WorkspacePicker(TypingList[WorkspacePick]):
    """Lists ``workspaces`` but those the :attr:`batches` hold, offering first to add the
    ``repository`` the frontend runs in while none is at it, then the clones :attr:`cloning`,
    then the batches, then to start a batch from a file, then to add a path or URL; closes with
    the id of the workspace picked, or attaching to the batch session picked in a batch's view.

    Picking a batch opens its view over the picker, which follows the batches shown; going
    back from it comes back to the picker. Picking ``Start a batch from a file…`` asks for a
    batch file's path on this machine, then reads it and its repository list: their problems
    show under the list and nothing is sent, else ``StartBatch`` is, and once it's accepted the
    batch's view opens as soon as the batch is listed; a refusal shows why under the list.

    Picking adds the repository, or opens the explorer, which may open a
    workspace, picking it, or add one; either way the workspace added by its path is picked once
    accepted and listed. A refusal, or the clone of a URL typed in the path box failing, shows
    why. Removing asks whether to keep the highlighted workspace's sessions or delete them too,
    then sends ``RemoveWorkspace``, showing why if it's refused. Once started it watches the
    control-plane stream, so each workspace's row can show the :attr:`agents` running in it.
    """

    HINTS = WORKSPACES_HINTS

    def __init__(
        self,
        view: WorkspacePickerView,
        workspaces: Sequence[WorkspaceEntry],
        repository: str | None,
        startup: bool = False,
    ) -> None:
        super().__init__(view, None, startup)
        self._picker_view = view
        self.workspaces = tuple(workspaces)
        self.cloning: tuple[WorkspaceCloning, ...] = ()  # The clones under way, as shown.
        self.agents: tuple[AgentRef, ...] = ()  # The agents running, as shown.
        self.batches: tuple[BatchSummary, ...] = ()  # The batches the server keeps, as shown.
        self._batch: BatchList | None = None  # The batch view opened from here, while open.
        self.repository = repository
        self._adding: str | None = None  # The path added, until its workspace is listed.
        self._cloning: str | None = None  # The URL added, until its clone fails or another is.
        self._box: BoxUse = "path"  # What the text box takes, while it's shown.
        self._starting: str | None = None  # The batch started, until its view opens.

    @property
    def rows(self) -> tuple[WorkspaceRow, ...]:
        """The rows listed, in order."""
        return workspace_rows(self.workspaces, self.repository, self.cloning, self.batches)

    @property
    def keys(self) -> tuple[str | None, ...]:
        """The rows' keys, None for ``Add a path or URL…``."""
        return tuple(map(row_key, self.rows))

    @property
    def labels(self) -> tuple[Label, ...]:
        """What the rows show, in order."""
        return tuple(row_label(row, self.agents) for row in self.rows)

    @property
    def preselected(self) -> int:
        """The row highlighted as the picker opens: the workspace at the repository, else the
        first."""
        return preselected(self.rows, self.repository)

    async def start(self) -> None:
        """Watch the control-plane stream, for the agents running."""
        await self._picker_view.change(Watch(streams=(CONTROL_PLANE_STREAM,)), Awaited())

    def show(
        self,
        workspaces: Sequence[WorkspaceEntry],
        cloning: Sequence[WorkspaceCloning] = (),
        batches: Sequence[BatchSummary] = (),
    ) -> None:
        """List ``workspaces``, the clones ``cloning`` and ``batches`` in place of those listed,
        keeping the highlight on the row it was on, or where it was if that one's gone, and show
        the batches in the batch view, if it's open; picks the workspace being added once
        listed."""
        shown = self.keys
        self.workspaces = tuple(workspaces)
        self.cloning = tuple(cloning)
        self.batches = tuple(batches)
        self._show_batch()
        if self._pick_added():
            return
        if self._view.is_mounted:
            self._relist(shown, self.keys, self.labels)
        self._open_started()

    def _show_batch(self) -> None:
        """Show the batches in the batch view, if it's open, which closes once its batch is
        gone."""
        shown = self._batch
        if shown is None:
            return
        shown.show(self.batches, self.workspaces)
        if shown.batch is None:
            self._batch = None

    def show_agents(self, agents: Sequence[AgentRef]) -> None:
        """Show ``agents`` running in place of those shown, keeping the highlight."""
        self.agents = tuple(agents)
        if self._view.is_mounted:
            self._relist(self.keys, self.keys, self.labels)

    def _pick_added(self) -> bool:
        """Whether the workspace being added is listed, and picked, unless another screen is
        over the picker."""
        adding = self._adding
        if adding is None or not self._picker_view.is_active:
            return False
        entry = added_workspace(self.workspaces, adding)
        if entry is None:
            return False
        self._adding = None
        self._view.dismiss(entry.id)
        return True

    async def choose(self, index: int) -> None:
        """Pick row ``index``: open its workspace, add the repository, open the batch's view, ask
        for a batch file to start or open the explorer."""
        row = self.rows[index]
        if isinstance(row, WorkspaceEntry):
            self._view.dismiss(row.id)
        elif isinstance(row, AddWorkspace):
            await self._add(row)
        elif isinstance(row, BatchSummary):
            self._open_batch(row.name)
        elif row == START_BATCH:
            self.ask_for_batch_file()
        elif row == ADD_PATH:
            self._picker_view.explore(self._explored)

    def _open_batch(self, name: str) -> None:
        """Open the batch ``name``'s view, closing the picker with the batch session picked
        there, if any."""

        async def closed(attach: Attach | None) -> None:
            self._batch = None
            if attach is not None:
                self._view.dismiss(attach)

        self._batch = self._picker_view.open_batch(name, self.batches, self.workspaces, closed)

    async def _explored(self, pick: str | AddWorkspace | None) -> None:
        """Pick the workspace the explorer opened, or the one it added once it's listed."""
        if isinstance(pick, AddWorkspace):
            self._added(pick)
        elif pick is not None:
            self._view.dismiss(pick)

    async def typed(self, text: str) -> None:
        """Add the path or URL typed in the path box, ``text``, if any, or start the batch the
        batch file at it describes, while the box takes a batch file."""
        text = text.strip()
        if not text:
            return
        if self._box == "batch_file":
            await self._start_batch(text)
        else:
            await self._add(add_command(text))

    def ask_for_batch_file(self) -> None:
        """Type the path of a batch file to start in the text box."""
        self._box = "batch_file"
        self._picker_view.show_box_placeholder(BATCH_FILE_PLACEHOLDER)
        self._type(BATCH_FILE_HINT)

    async def _start_batch(self, path: str) -> None:
        """Go back to the list, then read the batch file at ``path`` and send ``StartBatch`` for
        it, opening its view once accepted; its problems show under the list, sending
        nothing."""
        self._type(None)
        self._view.show_note(None)
        spec = await self._picker_view.read_batch(path)
        if isinstance(spec, BatchFileError):
            self._refused(word_file_error(spec))
            return
        awaited = Awaited(accepted=lambda: self._started(spec.name), why=self._refused)
        with action("start_batch"):
            await self._picker_view.change(StartBatch(spec=spec), awaited)

    def _started(self, name: str) -> None:
        """Open the batch ``name``'s view now it's accepted, once it's listed, unless the picker
        is closed."""
        if self._view.is_attached:
            self._starting = name
            self._open_started()

    def _open_started(self) -> None:
        """Open the view of the batch started, once it's listed, unless another screen is over
        the picker."""
        starting = self._starting
        if starting is None or not self._picker_view.is_active:
            return
        if find_batch(self.batches, starting) is not None:
            self._starting = None
            self._open_batch(starting)

    async def _add(self, adding: AddWorkspace) -> None:
        """Send ``adding``, picking the workspace added by its path once it's accepted and
        listed."""
        self._view.show_note(None)
        awaited = Awaited(accepted=lambda: self._added(adding), why=self._refused)
        with action("add_workspace"):
            await self._picker_view.change(adding, awaited)

    def _added(self, adding: AddWorkspace) -> None:
        """Go back to the list now ``adding`` is accepted, unless the picker is closed: pick the
        workspace added by its path once it's listed, or await the clone of its URL, which its
        row shows."""
        if not self._view.is_attached:
            return
        self._type(None)
        if adding.url is not None:
            self._cloning = adding.url
            return
        self._adding = adding.path
        self._pick_added()

    def type_path(self, text: str = "") -> None:
        """Type a path or URL to add in the path box, starting from ``text``."""
        self._box = "path"
        self._picker_view.show_box_placeholder(PATH_PLACEHOLDER)
        self._type(PATH_HINT, text)

    def clone_failed(self, url: str, message: str) -> None:
        """Show ``message``, why the clone of ``url`` failed, in the path box's hint, with the
        URL back in the box to change, if it's the clone this picker asked for."""
        if url != self._cloning:
            return
        self._cloning = None
        self.type_path(url)
        self._view.show_box_note(message)

    def remove(self) -> None:
        """Remove the highlighted workspace, keeping its sessions or deleting them too as the
        user chooses, unless they cancel; other rows remove nothing."""
        row = self.rows[self._view.highlighted or 0]
        if not isinstance(row, WorkspaceEntry):
            return

        async def chosen(index: int | None) -> None:
            removing = None if index is None else removal(row, index)
            if removing is not None:
                self._view.show_note(None)
                with action("remove_workspace"):
                    await self._picker_view.change(removing, Awaited(why=self._refused))

        question = Question(remove_title(row), REMOVE_MESSAGE, remove_choices(row), CANCEL_INDEX)
        self._picker_view.ask(question, chosen)

    def must_pick(self) -> None:
        """Have escape quit orbit, as at startup, now there's nothing to go back to."""
        self.startup = True
        self._view.show_hint(self.hint)
