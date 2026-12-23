from typing import Protocol

from orbit.agent.application.ports import Cloner
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.batch_file import PathFacts
from orbit.agent.domain.purging import Purged, PurgeLosses
from orbit.agent.domain.workspaces import PathKind, word_not_repository
from orbit.protocol import INVALID


class WorkspaceUnavailable(Exception):
    """Raised when a workspace can't be served; ``code`` is ``INVALID`` for the workspace as
    given, such as an invalid configuration, or ``INTERNAL`` when orbit failed, perhaps partway
    through opening it."""

    def __init__(self, message: str, code: str = INVALID) -> None:
        super().__init__(message)
        self.code = code


class NotARepository(WorkspaceUnavailable):
    def __init__(self, path: str) -> None:
        super().__init__(word_not_repository(path))


class WorkspaceSource(Cloner, Protocol):
    async def kind(self, path: str) -> PathKind: ...

    async def top_level(self, path: str) -> str:
        """The top level of the repository the directory at ``path`` is in, else ``path`` itself,
        resolved."""
        ...

    async def read_path_facts(self, path: str) -> PathFacts: ...

    async def open(self, root: str, *, managed: bool = False) -> WorkspaceHost:
        """The host of the workspace at ``root``, flagged served and, if ``managed``, as a clone
        orbit made; it's read-only unless its lock could be taken. Raises
        :class:`WorkspaceUnavailable` if it can't be served."""
        ...

    async def set_served(self, workspace_id: str, served: bool) -> None:
        """Flag the workspace ``workspace_id`` as ``served``, or not, for a server starting
        later. Raises :class:`WorkspaceUnavailable` if that fails."""
        ...

    async def restore_served(self, workspace_id: str) -> None:
        """Flag the workspace ``workspace_id`` served again, keeping when it was added. Raises
        :class:`WorkspaceUnavailable` if that fails."""
        ...

    async def latest_added(self) -> str | None:
        """The path of the workspace flagged served last, if any. Raises
        :class:`WorkspaceUnavailable` if that can't be found out."""
        ...

    async def close(self, workspace_id: str) -> None:
        """Let go of the lock on the workspace ``workspace_id``, its host closed and no longer
        flagged served, keeping its records."""
        ...

    async def losses(self, workspace_id: str) -> PurgeLosses:
        """What purging the workspace ``workspace_id`` would lose: what a clone orbit made holds
        that its remote doesn't, and what the coder's checkout holds that hasn't landed. Raises
        :class:`WorkspaceUnavailable` if that can't be found out."""
        ...

    async def purge(self, workspace_id: str) -> Purged:
        """Delete the records of the workspace ``workspace_id``, its host closed and no longer
        flagged served but still locked, with the directory of a clone orbit made once nothing
        would be lost, and its images, as :func:`erase` orders it. Raises
        :class:`WorkspaceUnavailable` if they can't be, as ``invalid`` if it isn't registered."""
        ...
