import asyncio
from collections.abc import Sequence
from dataclasses import dataclass

from orbit.agent.application.ports import CoderTree, Publish
from orbit.agent.domain.proofs import (
    StoredProof,
    find_marker_path,
    find_spec_candidates,
    find_spec_folder,
)
from orbit.agent.domain.spec_folder import (
    SpecCommands,
    list_task_spec_steps,
    read_base_marker,
    word_marker_unread,
)
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import Notice


@dataclass(frozen=True)
class MarkerUnread:
    pass


@dataclass(frozen=True)
class MarkerRead:
    """The base's marker's ``commands``, or why it can't be read."""

    commands: SpecCommands | str


type MarkerState = MarkerUnread | MarkerRead

MARKER_UNREAD = MarkerUnread()


class SpecSteps:
    """The spec steps of Orbit's copy for a task, from the marker of the spec folder ``configured``
    at the base of ``tree``: read when first asked for, and again once :meth:`forget` says a
    landing changed the folder. A marker that doesn't read gives no steps, and each read of it
    publishes one notice saying why. Without a tree there are none."""

    def __init__(self, tree: CoderTree | None, configured: str | None, publish: Publish) -> None:
        self._tree = tree
        self._configured = configured
        self._publish = publish
        self._marker: MarkerState = MARKER_UNREAD
        self._forgotten = 0
        self._reading = asyncio.Lock()

    def forget(self) -> None:
        self._marker = MARKER_UNREAD
        self._forgotten += 1

    async def list_steps(self, proofs: Sequence[StoredProof]) -> tuple[VerificationStep, ...]:
        """The spec steps of a task carrying ``proofs``. Raises :class:`TreeFailed` when git
        can't read the base's marker, which is read again next time."""
        if self._tree is None:
            return ()
        return list_task_spec_steps(await self._find_base(self._tree), proofs)

    async def _find_base(self, tree: CoderTree) -> SpecCommands | str:
        async with self._reading:
            if isinstance(self._marker, MarkerRead):
                return self._marker.commands
            forgotten = self._forgotten
            marker, commands = await self._read_marker(tree)
            if forgotten == self._forgotten:
                await self._keep(marker, commands)
            return commands

    async def _keep(self, marker: str, commands: SpecCommands | str) -> None:
        self._marker = MarkerRead(commands)
        if isinstance(commands, str):
            await self._publish(Notice(message=word_marker_unread(marker, commands)))

    async def _read_marker(self, tree: CoderTree) -> tuple[str, SpecCommands | str]:
        commit = await tree.base_commit()
        listed = await tree.list_tracked_under(commit, find_spec_candidates(self._configured))
        marker = find_marker_path(find_spec_folder(listed, self._configured))
        text = (await tree.read_blobs(commit, [marker])).get(marker)
        return marker, read_base_marker(text)
