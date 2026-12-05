"""The batches the TUI's tests show, and the batch view's fake screen: what it shows, as it shows
it, what it sent, what it asked, and what it closed with."""

from collections.abc import Awaitable, Callable, Sequence

from rich.text import Text

from orbit.protocol import Attach
from orbit.protocol.batches import (
    BatchSpec,
    BatchState,
    BatchSummary,
    RepoProgress,
    RepoState,
    StageSpec,
)
from orbit.tui.view.batches import BatchCommand
from orbit.tui.view.outcomes import Awaited
from orbit.tui.view.typing_list import Label

Then = Callable[[], Awaitable[object]]

STAGES = (
    StageSpec(title="Map", goal="Map it.", done="Mapped."),
    StageSpec(title="Find bugs", goal="Find them.", done="Found."),
)


def progress(
    repo: str, state: RepoState, workspace_id: str | None = None, *, stage: int = 0, phase: int = 0
) -> RepoProgress:
    """How far a batch has got in ``repo``, served as ``workspace_id``, at ``stage`` and
    ``phase``, ``state`` for no reason given."""
    return RepoProgress(
        repo=repo, workspace_id=workspace_id, stage=stage, state=state, reason="", phase=phase
    )


def held(repo: str, state: RepoState, reason: str, workspace_id: str | None = None) -> RepoProgress:
    """How far a batch has got in ``repo``, served as ``workspace_id``, at its first stage,
    ``state`` for ``reason``."""
    return progress(repo, state, workspace_id).model_copy(update={"reason": reason})


def batch(
    repos: Sequence[RepoProgress],
    name: str = "bug-sweep",
    state: BatchState = "running",
    hub: str | None = None,
) -> BatchSummary:
    """The batch ``name``, ``state``, over ``repos`` with :data:`STAGES`, handing off to
    ``hub``, if any."""
    spec = BatchSpec(name=name, repos=tuple(each.repo for each in repos), hub=hub, stages=STAGES)
    return BatchSummary(name=name, spec=spec, state=state, repos=tuple(repos))


class BatchView:
    """What the batch view shows, as it shows it: the highlight is set as a test moves it. It
    records the changes sent, with what awaits each, and the confirmations asked, each title,
    message, what confirms and what's done then."""

    def __init__(self, mounted: bool = True) -> None:
        self.is_attached = True
        self.is_mounted = mounted
        self.highlighted: int | None = 0
        self.title = ""
        self.keys: list[str | None] = []
        self.rows: list[str] = []
        self.note: str | None = None
        self.dismissed: list[Attach | None] = []
        self.sent: list[tuple[BatchCommand, Awaited]] = []
        self.confirms: list[tuple[str, str, str, Then]] = []

    def show_title(self, title: Text) -> None:
        self.title = str(title)

    def show_rows(
        self, keys: Sequence[str | None], labels: Sequence[Label], highlight: int | None
    ) -> None:
        self.keys, self.rows = list(keys), [str(label) for label in labels]
        self.highlighted = highlight

    def show_note(self, note: str | None) -> None:
        self.note = note

    def dismiss(self, result: Attach | None) -> None:
        self.dismissed.append(result)

    async def change(self, command: BatchCommand, awaited: Awaited) -> object:
        self.sent.append((command, awaited))
        return None

    def confirm(self, title: str, message: str, yes: str, then: Then) -> None:
        self.confirms.append((title, message, yes, then))
