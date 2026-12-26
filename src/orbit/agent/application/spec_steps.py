import asyncio
from collections.abc import Sequence

from orbit.agent.application.ports import CoderTree, Publish
from orbit.agent.domain.proofs import (
    StoredProof,
    find_marker_path,
    find_spec_folder,
    list_spec_candidates,
)
from orbit.agent.domain.spec_folder import (
    NO_MARKER_STATE,
    BaseMarker,
    MarkerState,
    SpecCommands,
    find_cached_commands,
    list_task_spec_steps,
    take_marker_read,
)
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import Notice


class SpecSteps:
    """The spec steps of Orbit's copy for a task, from the marker of the spec folder ``configured``
    at the base of ``tree``: read once per base commit, whatever moved the base. A marker that
    doesn't read gives no steps, and publishes one notice saying why each time its text changes.
    Without a tree there are none."""

    def __init__(self, tree: CoderTree | None, configured: str | None, publish: Publish) -> None:
        self._tree = tree
        self._configured = configured
        self._publish = publish
        self._marker: MarkerState = NO_MARKER_STATE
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
            cached = find_cached_commands(self._marker, base)
            if cached is not None:
                return cached
            reading = take_marker_read(self._marker, base, await self._read_marker(tree, base))
            self._marker = reading.state
            if reading.notice is not None:
                await self._publish(Notice(message=reading.notice))
            return reading.commands

    async def _read_marker(self, tree: CoderTree, base: str) -> BaseMarker:
        listed = await tree.list_tracked_under(base, list_spec_candidates(self._configured))
        marker = find_marker_path(find_spec_folder(listed, self._configured))
        return BaseMarker(marker, (await tree.read_blobs(base, [marker])).get(marker))
