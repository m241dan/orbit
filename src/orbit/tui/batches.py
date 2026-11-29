"""The batch view: a batch's line, then one row per repository, opened from the workspace
picker."""

from collections.abc import Sequence
from typing import ClassVar

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.widgets import OptionList, Static

from orbit.protocol import Attach, WorkspaceEntry
from orbit.protocol.batches import BatchSummary
from orbit.tui.view.batches import BATCH_TITLE, BatchList
from orbit.tui.widgets import ListScreen


class BatchScreen(ListScreen[Attach | None]):
    """Shows the :class:`BatchList` of the batch ``name`` among ``batches``, over the
    ``workspaces`` served, dismissing with attaching to the batch session picked, or none.

    ``j``/``k`` (and the arrows) move, enter picks the highlighted repository, and escape goes
    back to the workspace picker.
    """

    AUTO_FOCUS = "OptionList"
    DEFAULT_CSS = """
    BatchScreen { align: center middle; }
    BatchScreen > Vertical {
        width: 90;
        max-width: 90%;
        height: auto;
        max-height: 80%;
        border: round $accent;
        padding: 0 1;
    }
    BatchScreen OptionList { height: auto; max-height: 30; border: none; }
    """
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "back", show=False),
    ]

    def __init__(
        self, name: str, batches: Sequence[BatchSummary], workspaces: Sequence[WorkspaceEntry]
    ) -> None:
        super().__init__()
        self.batch_list = BatchList(self, name, batches, workspaces)

    def compose(self) -> ComposeResult:
        with Vertical() as box:
            box.border_title = BATCH_TITLE
            box.border_subtitle = self.batch_list.hint
            yield Static(self.batch_list.title, id="batch-title")
            yield OptionList(*self._options(self.batch_list.keys, self.batch_list.labels))
            yield self._note_line()

    def show_title(self, title: Text) -> None:
        self.query_one("#batch-title", Static).update(title)

    def show_note(self, note: str | None) -> None:
        self._show_note(note)

    def action_back(self) -> None:
        self.batch_list.back()

    @on(OptionList.OptionSelected)
    def _choose(self, event: OptionList.OptionSelected) -> None:
        index = self._picked_row(event, self.batch_list.keys)
        if index is not None:
            self.batch_list.choose(index)
