import asyncio
from collections.abc import Callable, Sequence

from orbit.agent.application.ports import CoderTree, Publish
from orbit.agent.application.spec_change import find_copy_start, read_commit_marker
from orbit.agent.domain.proofs import OfferedCommand, StoredProof
from orbit.agent.domain.spec_folder import (
    NO_MARKER_STATE,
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
    at the commit the task's work starts on in ``tree``, as ``work_start`` gives it by the task's
    id, held work beneath it included, or else at the base: read once per commit, whatever moved
    it. A marker that doesn't read gives no steps, and publishes one notice saying why each time
    its text changes. Without a tree there are none."""

    def __init__(
        self,
        tree: CoderTree | None,
        configured: str | None,
        publish: Publish,
        work_start: Callable[[str], str | None],
    ) -> None:
        self._tree = tree
        self._configured = configured
        self._publish = publish
        self._work_start = work_start
        self._marker: MarkerState = NO_MARKER_STATE
        self._reading = asyncio.Lock()

    async def list_steps(
        self, task_id: str, proofs: Sequence[StoredProof], session: Sequence[OfferedCommand]
    ) -> tuple[VerificationStep, ...]:
        """The spec steps of task ``task_id`` carrying ``proofs``, its marker's commands known
        from the commands the ``session``'s proofs offer too. Raises :class:`TreeFailed` when git
        can't read the marker, which is read again next time."""
        if self._tree is None:
            return ()
        return list_task_spec_steps(await self._find_start(self._tree, task_id), proofs, session)

    async def _find_start(self, tree: CoderTree, task_id: str) -> SpecCommands | str:
        async with self._reading:
            start = await find_copy_start(tree, self._work_start(task_id))
            cached = find_cached_commands(self._marker, start)
            if cached is not None:
                return cached
            marker = await read_commit_marker(tree, self._configured, start)
            reading = take_marker_read(self._marker, start, marker)
            self._marker = reading.state
            if reading.notice is not None:
                await self._publish(Notice(message=reading.notice))
            return reading.commands
