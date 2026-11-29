"""The batch view, without the screen showing it: a batch's line, then one row per repository,
following the batches as the server changes them, whose rows open a repository's
``batch: <name>`` session."""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Literal, Protocol

from rich.text import Text

from orbit.protocol import Attach, DeleteBatch, ResumeBatch, StopBatch, WorkspaceEntry
from orbit.protocol.batches import (
    BatchState,
    BatchSummary,
    RepoProgress,
    RepoState,
    StageSpec,
    name_batch_session,
)
from orbit.tui.view.actions import ActionName, action
from orbit.tui.view.common import kept_highlight
from orbit.tui.view.outcomes import Awaited
from orbit.tui.view.typing_list import Label
from orbit.tui.view.workspaces import SEPARATOR, find_batch, word_batch
from orbit.wording import counted, strip_controls

BATCH_TITLE = "Batch"
BATCH_HINT = "j/k move · enter open · s stop · S stop now · r resume · x delete · esc back"
NOT_STARTED = "Not started yet."
STOP_NOW_TITLE = "Stop the batch now"
STOP_NOW_YES = "stop now"
DELETE_TITLE = "Delete the batch"
DELETE_YES = "delete"

type BatchAction = Literal["stop", "stop_now", "resume", "delete"]
"""What the batch view's keys do to its batch: stop it, stop it now, resume it or delete it."""

_ACTIONABLE: Mapping[BatchAction, frozenset[BatchState]] = {
    "stop": frozenset({"running"}),
    "stop_now": frozenset({"running", "stopped"}),
    "resume": frozenset({"stopped", "finished"}),
    "delete": frozenset({"running", "stopped", "finished"}),
}
"""The states of a batch each action applies to; deleting a running batch is sent, for the
server to refuse saying why."""

_REASONED: frozenset[RepoState] = frozenset({"stuck", "failed", "waiting"})
"""The repository states a row gives the reason for."""

Closed = Callable[[Attach | None], Awaitable[None]]
"""Takes what the batch view closed with: attaching to a repository's batch session, or none."""
BatchChange = StopBatch | ResumeBatch | DeleteBatch
"""What the batch view sends about its batch."""
BatchChanged = Callable[[BatchChange, Awaited], Awaitable[object]]
"""Sends a change to a batch to the backend, awaiting its outcome as told; whatever it returns
is ignored."""


def can_act(act: BatchAction, state: BatchState) -> bool:
    """Whether ``act`` applies to a batch in ``state``."""
    return state in _ACTIONABLE[act]


def word_stop_now(batch: BatchSummary) -> str:
    """What stopping ``batch`` now asks: ``Cancel the running work in 3 repositories?``."""
    running = sum(progress.state == "running" for progress in batch.repos)
    return f"Cancel the running work in {counted(running, 'repository', 'repositories')}?"


def word_delete(name: str) -> str:
    """What deleting the batch ``name`` asks."""
    return f"Delete batch {strip_controls(name)}? Its sessions are kept."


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
    session = next((each for each in sessions if each.name == name_batch_session(name)), None)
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
    def is_attached(self) -> bool:
        """Whether the view is still open."""
        ...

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

    async def change(self, command: BatchChange, awaited: Awaited) -> object:
        """Send ``command`` to the backend, awaiting its outcome as told."""
        ...

    def confirm(
        self, title: str, message: str, yes: str, then: Callable[[], Awaitable[object]]
    ) -> None:
        """Ask ``title`` with ``message``, ``yes`` naming what confirms, and await ``then`` only
        if the user confirms."""
        ...


class BatchList:
    """The batch view of the batch ``name`` among ``batches``, over the ``workspaces`` served,
    shown in ``view``: its line, then a row per repository, in its list's order, following
    :meth:`show`; closes with attaching to the repository picked's batch session, or with none
    on going back or once the batch is gone. Picking a repository without that session yet
    says it's not started yet, under the list.

    Stopping, stopping now, resuming and deleting the batch send their commands through the
    view, stopping now and deleting once the user confirms, each only in the states it applies
    to; a refusal shows why under the list, until the next change is sent."""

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

    async def stop(self) -> None:
        """Stop the running batch, letting its running phases finish."""
        if self._can_do("stop"):
            await self._change("stop_batch", StopBatch(name=self.name, mode="finish"))

    def stop_now(self) -> None:
        """Stop the batch, cancelling its running work, once the user confirms."""
        batch = self.batch
        if batch is None or not can_act("stop_now", batch.state):
            return
        stopping = StopBatch(name=self.name, mode="now")
        self._view.confirm(
            STOP_NOW_TITLE,
            word_stop_now(batch),
            STOP_NOW_YES,
            lambda: self._change("stop_batch", stopping),
        )

    async def resume(self) -> None:
        """Resume the stopped or finished batch."""
        if self._can_do("resume"):
            await self._change("resume_batch", ResumeBatch(name=self.name))

    def delete(self) -> None:
        """Delete the batch once the user confirms; a running one's refusal says why."""
        if not self._can_do("delete"):
            return
        deleting = DeleteBatch(name=self.name)
        self._view.confirm(
            DELETE_TITLE,
            word_delete(self.name),
            DELETE_YES,
            lambda: self._change("delete_batch", deleting),
        )

    def _can_do(self, act: BatchAction) -> bool:
        """Whether ``act`` applies to the batch as it stands; nothing does once it's gone."""
        return self.batch is not None and can_act(act, self.batch.state)

    async def _change(self, name: ActionName, command: BatchChange) -> None:
        """Send ``command`` as the user's action ``name``, showing why it's refused under the
        list, in place of any note shown."""
        self._view.show_note(None)
        with action(name):
            await self._view.change(command, Awaited(why=self._refused))

    def _refused(self, why: str) -> None:
        """Show ``why`` a change was refused under the list; nothing once the view is closed."""
        if self._view.is_attached:
            self._view.show_note(why)
