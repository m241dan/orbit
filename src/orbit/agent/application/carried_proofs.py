from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from functools import partial

from orbit.agent.application.failures import outcome
from orbit.agent.application.keeper import Clock
from orbit.agent.application.ports import Publish, ReadFailed, SessionStore, StoreFailed
from orbit.agent.application.storage_halt import Halting, written
from orbit.agent.domain.fix_chains import list_fixed_chain
from orbit.agent.domain.merge_pass import find_proven_filings
from orbit.agent.domain.proofs import (
    FindingKey,
    OfferedCommand,
    Proof,
    ProofFiling,
    ProofsUnread,
    StoredProof,
    word_carried_proofs_unread,
    word_proofs_unlanded,
)
from orbit.agent.domain.proving import ProofAttachment, find_proof_place
from orbit.agent.domain.reviews import ReviewGroup
from orbit.agent.domain.spec_folder import (
    select_copy_session_commands,
    word_spec_copy_proofs_unread,
)
from orbit.agent.domain.storage_halt import FailedWrite
from orbit.agent.domain.verification import trim_output
from orbit.execution.pending import PendingWrites
from orbit.protocol import STORAGE_FAILED, ErrorOccurred, TaskState
from orbit.tracing import current_span

CarriedProofs = Callable[[str], Awaitable[tuple[StoredProof, ...] | ProofsUnread]]
"""The proofs a task carries, given its id; or why they can't be read."""

KeptPaths = Callable[[], Awaitable[Sequence[str]]]
"""The file paths of the session's confirmed or landed proofs, oldest proof first. Raises
:class:`ReadFailed` when they can't be read."""

PathProofs = Callable[[str], Awaitable[Sequence[StoredProof]]]
"""The session's proofs holding a file at the path given, whatever their state, oldest first.
Raises :class:`ReadFailed` when they can't be read."""

SessionCommands = Callable[[], Awaitable[Sequence[OfferedCommand]]]
"""The folder command each of the session's confirmed or landed proofs offers, oldest first.
Raises :class:`ReadFailed` when they can't be read."""

NewestProofs = Callable[[Collection[FindingKey]], Awaitable[Sequence[StoredProof]]]
"""The newest of the session's proofs of each finding given, by batch and id, that has one,
oldest first. Raises :class:`ReadFailed` when they can't be read."""

ProofsGiven = Callable[[ProofFiling], Awaitable[None]]
"""Hear that the confirmed proofs of the filing given were given its task, as a fix was filed."""

LandProofs = Callable[[Sequence[StoredProof]], Awaitable[None]]
"""Record the proofs given as landed, telling of a failure rather than raising it."""


async def read_session_proofs[T](
    read: Callable[[], Awaitable[Sequence[T]]], word: Callable[[str], str]
) -> Sequence[T] | ProofsUnread:
    """The session's proofs, or what they offer, through ``read``; or why they can't be read,
    worded by ``word`` from the store's error and recorded on the span current."""
    try:
        return await read()
    except ReadFailed as error:
        reason = word(str(error))
        current_span().error(reason, error)
        return ProofsUnread(reason)


async def list_copy_session_commands(
    read: SessionCommands, proofs: Sequence[StoredProof]
) -> Sequence[OfferedCommand]:
    """The commands the session's proofs offer that Orbit's copy for a task carrying ``proofs``
    builds its marker from, through ``read``: none when it carries none, and none when they can't
    be read, recorded on the span current."""
    if not proofs:
        return ()
    return select_copy_session_commands(proofs, await read_copy_session_commands(read))


async def read_copy_session_commands(read: SessionCommands) -> Sequence[OfferedCommand]:
    """The commands the session's proofs offer, through ``read``; none when they can't be read,
    recorded on the span current."""
    session = await read_session_proofs(read, word_spec_copy_proofs_unread)
    return () if isinstance(session, ProofsUnread) else session


async def read_carried_proofs(
    store: SessionStore,
    carries: PendingWrites[str],
    session_id: str,
    find: Callable[[str], TaskState | None],
    task_id: str,
) -> tuple[StoredProof, ...] | ProofsUnread:
    """The proofs task ``task_id`` of the session ``session_id`` carries, its own and those of
    every task it fixes up its chain, once the proofs being given those tasks in ``carries`` are
    written; or why they can't be read, recorded on the span current."""
    carrying = list_fixed_chain(task_id, find)
    await carries.wait_for(carrying)
    carried = await read_session_proofs(
        partial(store.list_task_proofs, session_id, carrying),
        partial(word_carried_proofs_unread, task_id),
    )
    return carried if isinstance(carried, ProofsUnread) else tuple(carried)


async def collect_carried_proofs(read: CarriedProofs, task_id: str) -> tuple[StoredProof, ...]:
    """The proofs task ``task_id`` carries, through ``read``; none when they can't be read."""
    carried = await read(task_id)
    return () if isinstance(carried, ProofsUnread) else carried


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


@dataclass(frozen=True)
class ConfirmedProof:
    attachment: ProofAttachment
    commit: str
    files: Mapping[str, str]
    output: str
    hidden: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ProofStoreSite:
    """Proofs are saved to ``store`` with ``session_id``'s session and ``clock``'s time, a failed
    write halting the session at ``halt``; the tasks whose proofs are being given them are named
    in ``carries``, which :func:`read_carried_proofs` waits on, and each filing whose proofs a
    newly filed fix was given is told to ``given``."""

    store: SessionStore
    halt: Halting
    clock: Clock
    session_id: Callable[[], str]
    carries: PendingWrites[str]
    given: ProofsGiven


class ProofStore:
    def __init__(self, site: ProofStoreSite) -> None:
        self._site = site

    async def keep(self, batch: str, finding: str, confirmed: ConfirmedProof) -> bool:
        """Save ``confirmed``, the proof of ``finding`` in batch ``batch``; returns whether it was
        saved, halting the session when it wasn't; nothing is saved while it's halted."""
        site = self._site
        if site.halt.halted:
            return False
        try:
            await site.store.save_proof(_build_proof(site, batch, finding, confirmed))
        except StoreFailed as error:
            site.halt.fail(FailedWrite.PROOFS, error)
            return False
        return True

    def open_carry(self) -> AbstractContextManager[Callable[[str], None]]:
        """Open a carry of proofs, naming each task it gives proofs as it learns it, so a reader
        of that task's proofs waits until the carry closes."""
        return self._site.carries.open()

    async def give_task(self, batch: str, findings: Collection[str], task_id: str) -> None:
        """Give the confirmed proofs of ``findings``, proven in batch ``batch``, the task
        ``task_id`` filed to fix them, in one write, then tell the filing to the site's ``given``;
        a store failing halts the session, and nothing is written while it's halted."""
        if not findings:
            return
        await written(
            self._site.halt, FailedWrite.PROOFS, lambda: self._give(batch, findings, task_id)
        )

    async def give_filed(self, groups: Mapping[str, ReviewGroup]) -> None:
        """Give the proofs of each proven finding filed in ``groups`` the task it was filed to. A
        failing write halts the session, and nothing is written while it's halted."""
        await written(self._site.halt, FailedWrite.PROOFS, lambda: self.give_proven_filings(groups))

    async def give_proven_filings(self, groups: Mapping[str, ReviewGroup]) -> StoreFailed | None:
        """Give the proofs of each proven finding filed in ``groups`` its task even while the
        session is halted, returning the first write's error and writing nothing after it."""
        session_id = self._site.session_id()
        filings = tuple(
            ProofFiling(session_id, batch, tuple(findings), task_id)
            for batch, group in groups.items()
            for task_id, findings in find_proven_filings(group).items()
        )
        with self.open_carry() as carry:
            for filing in filings:
                carry(filing.task)
            for filing in filings:
                error = await self._write(filing)
                if error is not None:
                    return error
        return None

    async def _give(
        self, batch: str, findings: Collection[str], task_id: str
    ) -> StoreFailed | None:
        filing = ProofFiling(self._site.session_id(), batch, tuple(findings), task_id)
        error = await self._write(filing)
        if error is None:
            await self._site.given(filing)
        return error

    async def _write(self, filing: ProofFiling) -> StoreFailed | None:
        given = await outcome(self._site.store.give_proofs_task(filing))
        return given if isinstance(given, StoreFailed) else None

    def make_retry(self, groups: Callable[[], Mapping[str, ReviewGroup]]) -> ProofRetry:
        return ProofRetry(self, groups)


@dataclass(frozen=True)
class ProofRetry:
    """Resuming a halted session gives the proofs of the findings filed in ``groups``, read as it
    retries, their tasks."""

    proofs: ProofStore
    groups: Callable[[], Mapping[str, ReviewGroup]]

    @property
    def write(self) -> FailedWrite:
        return FailedWrite.PROOFS

    async def retry(self) -> StoreFailed | None:
        return await self.proofs.give_proven_filings(self.groups())


def _build_proof(
    site: ProofStoreSite, batch: str, finding: str, confirmed: ConfirmedProof
) -> Proof:
    attachment = confirmed.attachment
    return Proof(
        session_id=site.session_id(),
        batch=batch,
        finding=finding,
        commit=confirmed.commit,
        kind=attachment.kind,
        files=confirmed.files,
        command=attachment.command,
        place=find_proof_place(attachment),
        note=attachment.note,
        output=trim_output(confirmed.output),
        at=site.clock(),
        folder_command=attachment.folder_command,
        hidden=confirmed.hidden,
    )
