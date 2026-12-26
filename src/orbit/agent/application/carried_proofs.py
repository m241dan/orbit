from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from orbit.agent.application.ports import Publish, ReadFailed, SessionStore, StoreFailed
from orbit.agent.domain.proofs import StoredProof, find_carrying_tasks, word_proofs_unlanded
from orbit.agent.domain.spec_folder import word_spec_copy_proofs_unread
from orbit.execution.pending import PendingWrites
from orbit.protocol import STORAGE_FAILED, ErrorOccurred, TaskState
from orbit.tracing import SpanEventName, current_span

CarriedProofs = Callable[[str], Awaitable[tuple[StoredProof, ...]]]
"""The proofs a task carries, given its id."""

SessionProofs = Callable[[], Awaitable[Sequence[StoredProof]]]
"""The session's proofs, oldest first. Raises :class:`ReadFailed` when they can't be read."""

LandProofs = Callable[[Sequence[StoredProof]], Awaitable[None]]
"""Record the proofs given as landed, telling of a failure rather than raising it."""


@dataclass(frozen=True)
class ProofsUnread:
    reason: str


async def read_session_proofs(
    read: SessionProofs, word: Callable[[str], str]
) -> Sequence[StoredProof] | ProofsUnread:
    """The session's proofs, through ``read``; or why they can't be read, worded by ``word`` from
    the store's error and recorded on the span current."""
    try:
        return await read()
    except ReadFailed as error:
        reason = word(str(error))
        current_span().error(reason, error)
        return ProofsUnread(reason)


async def list_copy_session_proofs(
    read: SessionProofs, proofs: Sequence[StoredProof]
) -> Sequence[StoredProof]:
    """The session's proofs Orbit's copy for a task carrying ``proofs`` builds its marker from,
    through ``read``: none when it carries none, and none when they can't be read, recorded on the
    span current."""
    if not proofs:
        return ()
    session = await read_session_proofs(read, word_spec_copy_proofs_unread)
    return () if isinstance(session, ProofsUnread) else session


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


async def land_proofs(store: SessionStore, publish: Publish, proofs: Sequence[StoredProof]) -> None:
    """Set each of ``proofs`` landed in ``store``, stopping at the first write that fails, which is
    published and recorded on the span current; the proofs not written stay confirmed."""
    for stored in proofs:
        try:
            await store.set_proof_state(stored.id, "landed")
        except StoreFailed as error:
            message = word_proofs_unlanded(str(error))
            current_span().error(message, error)
            await publish(ErrorOccurred(code=STORAGE_FAILED, message=message))
            return
