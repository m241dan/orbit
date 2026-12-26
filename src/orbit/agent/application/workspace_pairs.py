from collections.abc import Callable, Mapping
from typing import Any

from orbit.agent.application.outbox import PairsRead
from orbit.agent.application.task_pairs import TaskPairs
from orbit.agent.domain.contract_changes import REQUEST_GONE, ChangeRequest
from orbit.agent.domain.pair_proposals import PAIRS_UNAVAILABLE, PairProposed
from orbit.agent.domain.pairs import Contract, TaskPair, TaskRef
from orbit.agent.domain.peer_mail import PAIR_GONE, Pairing, find_first_fixed, word_mail
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.execution import ignore_change


def _find_nothing_fixed(task_id: str) -> str | None:
    return None


def _find_no_revisions() -> int | None:
    return None


class WorkspacePairs:
    def __init__(
        self,
        workspace_id: str,
        session_id: Callable[[], str],
        pairs: Callable[[], TaskPairs | None],
        find_fixed: Callable[[str], str | None] = _find_nothing_fixed,
        contract_revisions: Callable[[], int | None] = _find_no_revisions,
    ) -> None:
        self._workspace_id = workspace_id
        self._session_id = session_id
        self._pairs = pairs
        self._find_fixed = find_fixed
        self._contract_revisions = contract_revisions

    def _make_task_ref(self, task_id: str) -> TaskRef:
        return TaskRef(self._workspace_id, self._session_id(), task_id)

    async def propose(
        self, role: str, arguments: Mapping[str, Any]
    ) -> PairProposed | ArgumentsRefused:
        pairs = self._pairs()
        if pairs is None:
            return ArgumentsRefused(PAIRS_UNAVAILABLE)
        return await pairs.propose(self._workspace_id, role, arguments)

    async def revise(self, role: str, arguments: Mapping[str, Any]) -> str | ArgumentsRefused:
        pairs, limit = self._pairs(), self._contract_revisions()
        if pairs is None or limit is None:
            return ArgumentsRefused(PAIRS_UNAVAILABLE)
        return await pairs.revise(self._workspace_id, arguments, limit)

    async def describe(self) -> PairsRead:
        pairs = self._pairs()
        return PairsRead() if pairs is None else await pairs.describe_pairs(self._workspace_id)

    async def check_accept(self, task_id: str) -> None:
        """Refuse accepting the draft ``task_id`` if it's a side of a draft pair whose other side
        couldn't be accepted, as :meth:`TaskPairs.check_accept` says."""
        pairs = self._pairs()
        if pairs is not None:
            await pairs.check_accept(self._make_task_ref(task_id))

    async def note_accepted(self, task_id: str) -> None:
        pairs = self._pairs()
        if pairs is not None:
            await pairs.note_accepted(self._make_task_ref(task_id))

    async def note_removed(self, task_id: str) -> None:
        pairs = self._pairs()
        if pairs is not None:
            await pairs.note_removed(self._make_task_ref(task_id))

    async def find_pairing(self, task_id: str) -> Pairing | None:
        pairs = self._pairs()
        if pairs is None:
            return None
        first = find_first_fixed(task_id, self._find_fixed)
        return await pairs.find_pairing(self._make_task_ref(first))

    async def find_contract(self, task_id: str) -> Contract | None:
        pairs = self._pairs()
        if pairs is None:
            return None
        first = find_first_fixed(task_id, self._find_fixed)
        return await pairs.find_contract(self._make_task_ref(first))

    async def find_escalated(self, task_id: str) -> TaskPair | None:
        pairs = self._pairs()
        if pairs is None:
            return None
        first = find_first_fixed(task_id, self._find_fixed)
        return await pairs.find_escalated(self._make_task_ref(first))

    async def send(self, pairing: Pairing, text: str) -> str | ArgumentsRefused:
        pairs = self._pairs()
        if pairs is None:
            return ArgumentsRefused(PAIR_GONE)
        return await pairs.send_mail(pairing, text)

    async def read(self, pairing: Pairing) -> str:
        pairs = self._pairs()
        return word_mail((), pairing.pair) if pairs is None else await pairs.read_mail(pairing)

    async def count(self, pairing: Pairing) -> int:
        pairs = self._pairs()
        return 0 if pairs is None else await pairs.count_mail(pairing.task)

    async def note_parked(self, pairing: Pairing) -> None:
        pairs = self._pairs()
        if pairs is not None:
            await pairs.note_parked(pairing.task)

    async def request_change(
        self, pairing: Pairing, request: ChangeRequest
    ) -> str | ArgumentsRefused:
        pairs = self._pairs()
        if pairs is None:
            return ArgumentsRefused(REQUEST_GONE)
        return await pairs.request_change(pairing, request)


NO_WORKSPACE_PAIRS = WorkspacePairs("", lambda: "", ignore_change)
