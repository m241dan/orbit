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
    """The ``commands`` of the marker at the ``base`` commit, or why it can't be read."""

    base: str
    commands: SpecCommands | str


type MarkerState = MarkerUnread | MarkerRead


@dataclass(frozen=True)
class BaseMarker:
    path: str
    text: str | None


MARKER_UNREAD = MarkerUnread()


class SpecSteps:
    """The spec steps of Orbit's copy for a task, from the marker of the spec folder ``configured``
    at the base of ``tree``: read once per base commit, whatever moved the base. A marker that
    doesn't read gives no steps, and publishes one notice saying why each time its text changes.
    Without a tree there are none."""

    def __init__(self, tree: CoderTree | None, configured: str | None, publish: Publish) -> None:
        self._tree = tree
        self._configured = configured
        self._publish = publish
        self._marker: MarkerState = MARKER_UNREAD
        self._noticed: BaseMarker | None = None
        self._reading = asyncio.Lock()

    async def list_steps(
        self, proofs: Sequence[StoredProof], session: Sequence[StoredProof]
    ) -> tuple[VerificationStep, ...]:
        """The spec steps of a task carrying ``proofs``, its marker's commands known from the
        ``session``'s proofs too. Raises :class:`TreeFailed` when git can't read the base's marker,
        which is read again next time."""
        if self._tree is None:
            return ()
        return list_task_spec_steps(await self._find_base(self._tree), proofs, session)

    async def _find_base(self, tree: CoderTree) -> SpecCommands | str:
        async with self._reading:
            base = await tree.base_commit()
            if isinstance(self._marker, MarkerRead) and self._marker.base == base:
                return self._marker.commands
            marker = await self._read_marker(tree, base)
            commands = read_base_marker(marker.text)
            self._marker = MarkerRead(base, commands)
            await self._publish_unread(marker, commands)
            return commands

    async def _publish_unread(self, marker: BaseMarker, commands: SpecCommands | str) -> None:
        if not isinstance(commands, str):
            self._noticed = None
            return
        if marker == self._noticed:
            return
        self._noticed = marker
        await self._publish(Notice(message=word_marker_unread(marker.path, commands)))

    async def _read_marker(self, tree: CoderTree, base: str) -> BaseMarker:
        listed = await tree.list_tracked_under(base, find_spec_candidates(self._configured))
        marker = find_marker_path(find_spec_folder(listed, self._configured))
        return BaseMarker(marker, (await tree.read_blobs(base, [marker])).get(marker))
