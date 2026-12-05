"""The latest catalog's workspaces and sessions, which every picker reads, each workspace's
agents, whose roles the task editor offers, and mapped skills, which the task list shows, and the
batches the server keeps, which the workspace picker lists."""

from orbit.protocol import (
    AgentEntry,
    BatchChanged,
    BatchDeleted,
    Catalog,
    SessionStateChanged,
    SessionSummary,
    WorkspaceEntry,
)
from orbit.protocol.batches import BatchSummary, drop_batch, put_batch
from orbit.tui.view.sessions import workspace_sessions
from orbit.tui.view.workspaces import with_states


class CatalogState:
    """Keeps the workspaces the latest ``Catalog`` lists, as ``SessionStateChanged`` changes
    their sessions, with each one's agents, and the batches it keeps, as ``BatchChanged`` and
    ``BatchDeleted`` change them: the one copy the hosts read, so every picker shows the same
    states."""

    def __init__(self) -> None:
        self.workspaces: tuple[WorkspaceEntry, ...] = ()
        self.batches: tuple[BatchSummary, ...] = ()

    def follow(self, catalog: Catalog) -> None:
        """Keep the workspaces and the batches ``catalog`` lists."""
        self.workspaces = catalog.workspaces
        self.batches = catalog.batches

    def follow_batches(self, changed: BatchChanged | BatchDeleted) -> None:
        """Keep the batches as ``changed`` changes them, as :func:`change_batches` says."""
        self.batches = change_batches(self.batches, changed)

    def follow_state(self, changed: SessionStateChanged) -> None:
        """Note ``changed``'s session's state, in whichever workspace lists it."""
        self.workspaces = with_states(self.workspaces, changed)

    def sessions(self, workspace: str | None) -> tuple[SessionSummary, ...]:
        """The sessions of the workspace ``workspace``; none if it isn't listed."""
        return workspace_sessions(self.workspaces, workspace)

    def agents(self, workspace: str | None) -> tuple[AgentEntry, ...]:
        """The agents of the workspace ``workspace``; none if it isn't listed."""
        entry = self._entry(workspace)
        return entry.agents if entry else ()

    def mapped_skills(self, workspace: str | None) -> tuple[str, ...]:
        """The skills the ``[[skills]]`` entries of the workspace ``workspace`` map; none if it
        isn't listed."""
        entry = self._entry(workspace)
        return entry.mapped_skills if entry else ()

    def _entry(self, workspace: str | None) -> WorkspaceEntry | None:
        """The entry of the workspace ``workspace``, if it's listed."""
        return next((entry for entry in self.workspaces if entry.id == workspace), None)


def change_batches(
    batches: tuple[BatchSummary, ...], changed: BatchChanged | BatchDeleted
) -> tuple[BatchSummary, ...]:
    """The ``batches`` once ``changed`` is applied: its batch in place of the one of its name,
    or after them all if there's none, or the batch it deleted gone, the others in their
    order."""
    if isinstance(changed, BatchDeleted):
        return drop_batch(batches, changed.name)
    return put_batch(batches, changed.batch)
