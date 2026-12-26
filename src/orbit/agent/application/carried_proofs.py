from collections.abc import Awaitable, Callable

from orbit.agent.application.ports import ReadFailed, SessionStore
from orbit.agent.domain.proofs import StoredProof, find_carrying_tasks
from orbit.execution.pending import PendingWrites
from orbit.protocol import TaskState
from orbit.tracing import SpanEventName, current_span

CarriedProofs = Callable[[str], Awaitable[tuple[StoredProof, ...]]]
"""The proofs a task carries, given its id."""


async def collect_carried_proofs(
    store: SessionStore,
    carries: PendingWrites[str],
    session_id: str,
    find: Callable[[str], TaskState | None],
    task_id: str,
) -> tuple[StoredProof, ...]:
    """The proofs task ``task_id`` of the session ``session_id`` carries, its own and those of
    every task it fixes up its chain, once the proofs being given those tasks in ``carries`` are
    written; none when they can't be read, recorded on the span current."""
    carrying = find_carrying_tasks(task_id, find)
    await carries.wait_for(carrying)
    try:
        return tuple(await store.list_task_proofs(session_id, carrying))
    except ReadFailed as error:
        current_span().event(SpanEventName.PROOFS_UNREAD, {"error": str(error)})
        return ()
