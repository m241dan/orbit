"""A workspace's pairs of tasks as its host and desk reach them: each command of its planner,
board and paired agents passed to the pairs the control plane keeps, as a task of the workspace's
open session, or answered as a workspace with no pairs is, when none are given."""

from collections.abc import Callable, Mapping
from typing import Any

from orbit.agent.application.outbox import PairsRead
from orbit.agent.application.task_pairs import TaskPairs
from orbit.agent.domain.contract_changes import REQUEST_GONE, ChangeRequest
from orbit.agent.domain.pair_proposals import PAIRS_UNAVAILABLE, PairProposed
from orbit.agent.domain.pairs import TaskPair, TaskRef
from orbit.agent.domain.peer_mail import PAIR_GONE, Pairing, find_first_fixed, word_mail
from orbit.agent.domain.refusals import ArgumentsRefused


def _find_nothing_fixed(task_id: str) -> str | None:
    """No task that task ``task_id`` fixes: it fixes none."""
    return None


def _find_no_revisions() -> int | None:
    """No limit on a contract's changes: no agents run here to revise one."""
    return None


class WorkspacePairs:
    """The pairs of the workspace ``workspace_id``, in the session ``session_id`` gives as open,
    as the pairs ``pairs`` gives, if any, keep them, a contract's changes limited by what
    ``contract_revisions`` gives, if anything. A task fixing another, as ``find_fixed`` says by
    id, has the place of the first task of its chain of fixes in its pair, so a fix's agent
    reads and sends that task's mail."""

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
        """Task ``task_id`` of the workspace's open session."""
        return TaskRef(self._workspace_id, self._session_id(), task_id)

    async def propose(
        self, role: str, arguments: Mapping[str, Any]
    ) -> PairProposed | ArgumentsRefused:
        """Propose the pair of tasks the planner ``role`` asks for with ``arguments``, from
        this workspace, as :meth:`TaskPairs.propose` does; refused with no pairs."""
        pairs = self._pairs()
        if pairs is None:
            return ArgumentsRefused(PAIRS_UNAVAILABLE)
        return await pairs.propose(self._workspace_id, role, arguments)

    async def revise(self, role: str, arguments: Mapping[str, Any]) -> str | ArgumentsRefused:
        """Revise the contract of the pair the planner ``role`` asks for with ``arguments``,
        as this workspace's planner, as :meth:`TaskPairs.revise` does, its changes limited by
        the project's ``contract_revisions``; refused with no pairs, or no limit."""
        pairs, limit = self._pairs(), self._contract_revisions()
        if pairs is None or limit is None:
            return ArgumentsRefused(PAIRS_UNAVAILABLE)
        return await pairs.revise(self._workspace_id, arguments, limit)

    async def describe(self) -> PairsRead:
        """The pairs of tasks with a side in this workspace, as
        :meth:`TaskPairs.describe_pairs` tells them; none with no pairs."""
        pairs = self._pairs()
        return PairsRead() if pairs is None else await pairs.describe_pairs(self._workspace_id)

    async def check_accept(self, task_id: str) -> None:
        """Refuse accepting the draft ``task_id`` if it's a side of a draft pair whose other
        side couldn't be accepted, as :meth:`TaskPairs.check_accept` says."""
        pairs = self._pairs()
        if pairs is not None:
            await pairs.check_accept(self._make_task_ref(task_id))

    async def note_accepted(self, task_id: str) -> None:
        """Accept the other side of the draft pair whose task ``task_id`` was accepted, if
        it's one."""
        pairs = self._pairs()
        if pairs is not None:
            await pairs.note_accepted(self._make_task_ref(task_id))

    async def note_removed(self, task_id: str) -> None:
        """Remove the other side of the draft pair whose task ``task_id`` was removed, if it's
        one."""
        pairs = self._pairs()
        if pairs is not None:
            await pairs.note_removed(self._make_task_ref(task_id))

    async def find_pairing(self, task_id: str) -> Pairing | None:
        """The place of task ``task_id``, or the task its chain of fixes started from, in the
        pair it's a side of, while that works; none otherwise, or with no pairs."""
        pairs = self._pairs()
        if pairs is None:
            return None
        first = find_first_fixed(task_id, self._find_fixed)
        return await pairs.find_pairing(self._make_task_ref(first))

    async def find_escalated(self, task_id: str) -> TaskPair | None:
        """The pair task ``task_id``, or the task its chain of fixes started from, is a side of,
        while it's escalated, so no fix of it may run; none otherwise, or with no pairs."""
        pairs = self._pairs()
        if pairs is None:
            return None
        first = find_first_fixed(task_id, self._find_fixed)
        return await pairs.find_escalated(self._make_task_ref(first))

    async def send(self, pairing: Pairing, text: str) -> str | ArgumentsRefused:
        """Send ``text`` from ``pairing``'s task to the other side, as
        :meth:`TaskPairs.send_mail` does; refused once there are no pairs."""
        pairs = self._pairs()
        if pairs is None:
            return ArgumentsRefused(PAIR_GONE)
        return await pairs.send_mail(pairing, text)

    async def read(self, pairing: Pairing) -> str:
        """The mail waiting for ``pairing``'s task, read, as :meth:`TaskPairs.read_mail` says;
        none once there are no pairs."""
        pairs = self._pairs()
        return word_mail((), pairing.pair) if pairs is None else await pairs.read_mail(pairing)

    async def count(self, pairing: Pairing) -> int:
        """How many messages wait for ``pairing``'s task; none once there are no pairs."""
        pairs = self._pairs()
        return 0 if pairs is None else await pairs.count_mail(pairing.task)

    async def note_parked(self, pairing: Pairing) -> None:
        """Tell the pairs that ``pairing``'s task's verified work is parked, as
        :meth:`TaskPairs.note_parked` hears it; nothing once there are no pairs."""
        pairs = self._pairs()
        if pairs is not None:
            await pairs.note_parked(pairing.task)

    async def request_change(
        self, pairing: Pairing, request: ChangeRequest
    ) -> str | ArgumentsRefused:
        """Send ``request`` from ``pairing``'s task to the planner that owns its pair, as
        :meth:`TaskPairs.request_change` does; refused once there are no pairs."""
        pairs = self._pairs()
        if pairs is None:
            return ArgumentsRefused(REQUEST_GONE)
        return await pairs.request_change(pairing, request)


NO_WORKSPACE_PAIRS = WorkspacePairs("", lambda: "", lambda: None)
"""The pairs of a workspace with none: every command refused or answered empty."""
