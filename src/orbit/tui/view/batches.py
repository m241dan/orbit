"""The batch view, without the screen showing it: a batch's line, then one row per repository,
following the batches as the server changes them, whose rows open a repository's
``batch: <name>`` session."""

from collections.abc import Awaitable, Callable, Sequence
from typing import Protocol

from rich.text import Text

from orbit.protocol import Attach, WorkspaceEntry
from orbit.protocol.batches import BatchSummary, RepoProgress, RepoState, StageSpec
from orbit.tui.view.common import kept_highlight
from orbit.tui.view.typing_list import Label
from orbit.tui.view.workspaces import SEPARATOR, find_batch, word_batch
from orbit.wording import strip_controls

BATCH_TITLE = "Batch"
BATCH_HINT = "j/k move · enter open · esc back"
NOT_STARTED = "Not started yet."
SESSION_PREFIX = "batch: "

_REASONED: frozenset[RepoState] = frozenset({"stuck", "failed", "waiting"})
"""The repository states a row gives the reason for."""

Closed = Callable[[Attach | None], Awaitable[None]]
"""Takes what the batch view closed with: attaching to a repository's batch session, or none."""


def word_repo(
    progress: RepoProgress, stages: Sequence[StageSpec], workspaces: Sequence[WorkspaceEntry]
) -> Text:
    """The batch view's row for a repository of a batch with ``stages``, as ``progress`` says,
    as plain text: its workspace's label among ``workspaces`` once served, else its entry, its
    stage, its state, with the reason for one waiting, stuck or failed, and its run's phase,
    once it has one, such as ``repoA · stage 2/4 Find bugs · running · phase 3``."""
    entry = _find_entry(workspaces, progress.workspace_id)
    name = progress.repo if entry is None else entry.label
    phase = (f"phase {progress.phase}",) if progress.phase else ()
    parts = (strip_controls(name), _word_stage(progress.stage, stages), _word_state(progress))
    return Text(SEPARATOR.join((*parts, *phase)))


def find_batch_session(
    progress: RepoProgress, name: str, workspaces: Sequence[WorkspaceEntry]
) -> Attach | None:
    """Attaching to the ``batch: <name>`` session of the batch ``name`` in ``progress``'s
    repository, as ``workspaces`` list it; none until it's served and has one."""
    entry = _find_entry(workspaces, progress.workspace_id)
    sessions = () if entry is None else entry.sessions
    session = next((each for each in sessions if each.name == SESSION_PREFIX + name), None)
    if entry is None or session is None:
        return None
    return Attach(workspace=entry.id, session=session.id)


def _find_entry(
    workspaces: Sequence[WorkspaceEntry], workspace: str | None
) -> WorkspaceEntry | None:
    """The workspace among ``workspaces`` with the id ``workspace``, if it's listed."""
    return next((entry for entry in workspaces if entry.id == workspace), None)


def _word_stage(stage: int, stages: Sequence[StageSpec]) -> str:
    """The stage at index ``stage`` of ``stages``, counted from 1 with its title, such as
    ``stage 2/4 Find bugs``; the last for an index past them, as a repository done is."""
    shown = min(stage, len(stages) - 1)
    title = strip_controls(stages[shown].title) if stages else ""
    return f"stage {shown + 1}/{len(stages)} {title}".rstrip()


def _word_state(progress: RepoProgress) -> str:
    """The state ``progress`` gives, with its reason for one waiting, stuck or failed."""
    if progress.state in _REASONED and progress.reason:
        return f"{progress.state}: {strip_controls(progress.reason)}"
    return progress.state


class BatchListView(Protocol):
    """What the batch view shows: the widgets, which keep the highlight as the user moves
    it."""

    @property
    def is_mounted(self) -> bool:
        """Whether the view is on screen yet, its widgets composed."""
        ...

    @property
    def highlighted(self) -> int | None:
        """The row highlighted, if any."""
        ...

    def show_title(self, title: Text) -> None:
        """Show ``title`` above the rows."""
        ...

    def show_rows(
        self, keys: Sequence[str | None], labels: Sequence[Label], highlight: int | None
    ) -> None:
        """List ``labels``, the rows with ``keys``, highlighting row ``highlight``, if any."""
        ...

    def show_note(self, note: str | None) -> None:
        """Show ``note`` under the list, or hide that line for none."""
        ...

    def dismiss(self, result: Attach | None) -> object:
        """Close the view with ``result``."""
        ...


class BatchList:
    """The batch view of the batch ``name`` among ``batches``, over the ``workspaces`` served,
    shown in ``view``: its line, then a row per repository, in its list's order, following
    :meth:`show`; closes with attaching to the repository picked's batch session, or with none
    on going back or once the batch is gone. Picking a repository without that session yet
    says it's not started yet, under the list."""

    hint = BATCH_HINT

    def __init__(
        self,
        view: BatchListView,
        name: str,
        batches: Sequence[BatchSummary],
        workspaces: Sequence[WorkspaceEntry],
    ) -> None:
        self._view = view
        self.name = name
        self.batch = find_batch(batches, name)
        self.workspaces = tuple(workspaces)

    @property
    def repos(self) -> tuple[RepoProgress, ...]:
        """How far the batch has got in each of its repositories, in its list's order."""
        return () if self.batch is None else self.batch.repos

    @property
    def title(self) -> Text:
        """The line above the rows: the batch's own, as the workspace picker's row says it."""
        return Text() if self.batch is None else word_batch(self.batch)

    @property
    def keys(self) -> tuple[str, ...]:
        """The rows' keys: their repositories' entries."""
        return tuple(progress.repo for progress in self.repos)

    @property
    def labels(self) -> tuple[Label, ...]:
        """What the rows show, in order."""
        stages = () if self.batch is None else self.batch.spec.stages
        return tuple(word_repo(progress, stages, self.workspaces) for progress in self.repos)

    def show(self, batches: Sequence[BatchSummary], workspaces: Sequence[WorkspaceEntry]) -> None:
        """Show the batch as ``batches`` have it now, over ``workspaces``, keeping the highlight
        on the repository it was on; go back once the batch is gone."""
        shown = self.keys
        self.batch = find_batch(batches, self.name)
        self.workspaces = tuple(workspaces)
        if self.batch is None:
            self._view.dismiss(None)
        elif self._view.is_mounted:
            self._view.show_title(self.title)
            highlight = kept_highlight(shown, self._view.highlighted, self.keys)
            self._view.show_rows(self.keys, self.labels, highlight)

    def choose(self, index: int) -> None:
        """Pick row ``index``: close with attaching to its repository's batch session, or say
        it's not started yet."""
        attach = find_batch_session(self.repos[index], self.name, self.workspaces)
        if attach is None:
            self._view.show_note(NOT_STARTED)
        else:
            self._view.dismiss(attach)

    def back(self) -> None:
        """Go back to the workspace picker."""
        self._view.dismiss(None)
