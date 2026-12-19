"""Pairs of tasks across two workspaces a control plane serves: proposed by one workspace's
planner as a draft on each side's board, accepted or removed together, their contract changed
while they're drafts, the mail their sides' coders send each other while they work, the changes
to their contract those coders ask the owning planner for, and the revisions it makes, which
escalate the pair once they run out."""

import uuid
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from orbit.agent.application.outbox import PairsRead
from orbit.agent.application.pair_landings import PairLandings, PairLane
from orbit.agent.application.ports import PairStore, ReadFailed, StoreFailed
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.contract_changes import (
    CHANGE_REQUESTED,
    ESCALATED_REASON,
    REQUEST_GONE,
    ChangeRequest,
    Escalated,
    EscalationEnds,
    Revised,
    SideEnd,
    check_requestable,
    check_revisable,
    name_revision_workspaces,
    read_revision,
    revise_working_contract,
    word_escalated,
    word_escalation_notice,
    word_revised,
    word_revision_refusal,
    write_change_request,
)
from orbit.agent.domain.pair_integration import word_pairs_not_reopened
from orbit.agent.domain.pair_proposals import (
    HABITAT_UNPROVEN,
    HABITATS_OFF,
    NO_OPEN_SESSION,
    NOT_SERVED,
    SAME_WORKSPACE,
    PairProposal,
    PairProposed,
    ProposalRefusal,
    ProposedSide,
    SideAddress,
    SideHabitat,
    accept_pair,
    alias_sides,
    describe_pair,
    find_other_side,
    give_up_pair,
    name_contract_workspaces,
    read_pair_proposal,
    revise_contract,
    start_pair,
    word_other_side_refusal,
    word_proposal_refusal,
    word_unread_pairs,
    write_first_contract,
)
from orbit.agent.domain.pairs import (
    Contract,
    ContractRefused,
    ContractTerms,
    TaskPair,
    TaskRef,
    diff_contracts,
    read_contract,
)
from orbit.agent.domain.peer_mail import (
    PAIR_GONE,
    Pairing,
    describe_message,
    find_first_fixed,
    find_pairing,
    is_escalated,
    word_mail,
    word_sent,
    write_mail,
)
from orbit.agent.domain.refusals import ArgumentsRefused, Refused
from orbit.agent.domain.roles import Role, disabled_note
from orbit.agent.domain.run_images import check_role_work
from orbit.agent.domain.suggestions import suggested_task, suggestion_refusal
from orbit.execution.sleeping import Sleep, sleep_for
from orbit.protocol import (
    CODER,
    INTERNAL,
    PAIRED_ORIGIN,
    ContractChanged,
    EditContract,
    ErrorOccurred,
    Event,
    Notice,
    TaskSpec,
)
from orbit.protocol.pairs import (
    CONTRACT_INVALID,
    UNKNOWN_PAIR,
    ContractEditRefusal,
    find_contract_edit_refusal_code,
    word_contract_edit_refusal,
)
from orbit.tracing import current_span


def _ask_no_planner(text: str) -> None:
    """Have no planner hear ``text``: the side has none."""


async def give_up_nothing(pair_id: str, task_id: str, reason: str) -> SideEnd:
    """Give up no task of the pair ``pair_id``, task ``task_id`` or a fix of it, for
    ``reason``: none runs or waits here."""
    return "idle"


async def _write_no_contract(contract: Contract) -> None:
    """Write none of ``contract``'s files: no run here mounts them."""


@dataclass(frozen=True)
class PairSide:
    """A workspace served, as a pair's side: its ``workspace_id``, the ``session_id`` of its
    open session, its ``path``, if it's given one, where its ``habitat`` stands, the ``tasks``
    of that session, which its drafts go on, what ``publish``\\es into it, its agents'
    ``roles``, what has the lane of a role, by name, ``kick`` off the tasks waiting in it, what
    says whether its habitat is ``ready`` for work of a role, or of every role but those
    exempt when none is named, what has its planner hear a text from orbit in a turn of its
    own (``ask_planner``), what gives up its side's task of a pair, by the pair's id and the
    task's, running or waiting to run, and the fixes of it, for a reason, saying how that
    ended (``give_up_pair``), what writes the files of a
    contract's version for its runs to mount (``write_contract``), and its work ``lane``, where
    its paired tasks' work parks until their pairs pass their integration checks, if it runs
    one."""

    workspace_id: str
    session_id: str
    path: str | None
    habitat: SideHabitat
    tasks: Tasks
    publish: Callable[[Event], Awaitable[None]]
    roles: Mapping[str, Role]
    kick: Callable[[str], None]
    ready: Callable[[str | None], bool]
    ask_planner: Callable[[str], None] = _ask_no_planner
    give_up_pair: Callable[[str, str, str], Awaitable[SideEnd]] = give_up_nothing
    write_contract: Callable[[Contract], Awaitable[None]] = _write_no_contract
    lane: PairLane | None = None


@dataclass(frozen=True)
class NoOpenSession:
    """A workspace served, ``workspace_id``, that has no open session to add a draft to, as it's
    closing."""

    workspace_id: str


FindSide = Callable[[str], PairSide | NoOpenSession | None]
"""The workspace served of an id or a path, as a pair's side; none if none is served so."""


def _make_id() -> str:
    """A fresh id for a pair, a contract or a peer message."""
    return uuid.uuid4().hex


def _read_clock() -> datetime:
    """The time now, in UTC."""
    return datetime.now(UTC)


class TaskPairs:
    """The pairs of tasks across the workspaces a control plane serves, kept in ``store``, each
    workspace found as a side by ``find_side`` and each id made by ``new_id``.

    A planner proposes a pair with :meth:`propose`: a draft on each side's board, its own from
    the planner and the other's ``paired``, the pair a draft, its contract at version 1, and
    ``PairChanged`` published into both sides' open sessions. Accepting either draft accepts the
    other and has the pair work (:meth:`note_accepted`), once the other is found able to be
    accepted (:meth:`check_accept`), and checked again as it's accepted; removing either
    removes the other and gives the pair up (:meth:`note_removed`); the other is left alone
    once its workspace has opened another session than the one its draft was added in. While a
    pair is a draft, ``EditContract`` makes a new version of its contract
    (:meth:`edit_contract`). While it works, its sides' coders send each other mail
    (:meth:`send_mail`), each sent at the time ``now`` reads, read what waits for their
    task (:meth:`read_mail`), and ask the owning planner to change the contract
    (:meth:`request_change`), which it revises (:meth:`revise`) until the pair's changes run
    out and it's escalated. Once both sides of a working pair have their verified work parked
    (:meth:`note_parked`), its integration check runs and its sides land, as
    :class:`PairLandings` says, each pod's services waited on with ``sleep``."""

    def __init__(
        self,
        store: PairStore,
        find_side: FindSide,
        new_id: Callable[[], str] = _make_id,
        now: Callable[[], datetime] = _read_clock,
        sleep: Sleep = sleep_for,
    ) -> None:
        self._store = store
        self._find_side = find_side
        self._new_id = new_id
        self._now = now
        self._landings = PairLandings(
            store, self._find_lane, self._tell_latest, self._publish, sleep
        )
        # One message or revision counted, or one move of a pair, at a time, so two sides
        # sending at once both count and a move doesn't lose a revision's count, nor it the move.
        self._counting = self._landings.moving

    async def propose(
        self, owner_workspace: str, planner_role: str, arguments: Mapping[str, Any]
    ) -> PairProposed | ArgumentsRefused:
        """Propose the pair a ``propose_paired_task`` call's ``arguments`` ask for, from the
        planner ``planner_role`` of the workspace ``owner_workspace``; returns it, or why it's
        refused: arguments or a contract that aren't valid, habitats off, the other workspace
        not served, the owner's own or with no open session, either side's habitat not proven,
        or either side's coder disabled. A store that fails to keep it leaves neither draft."""
        proposal = read_pair_proposal(arguments)
        if isinstance(proposal, ArgumentsRefused):
            return proposal
        sides = self._find_sides(owner_workspace, proposal.other_workspace)
        if isinstance(sides, ArgumentsRefused):
            return sides
        owner, other = sides
        terms = _read_terms(proposal, owner, other)
        if isinstance(terms, ArgumentsRefused):
            return terms
        refusal = _refuse_coder(owner) or _refuse_coder(other)
        if refusal is not None:
            return refusal
        return await self._add(proposal, (owner, other), terms, planner_role)

    def _find_sides(
        self, owner_workspace: str, other_workspace: str
    ) -> tuple[PairSide, PairSide] | ArgumentsRefused:
        """The owner's side and the other, ``other_workspace``; or why the pair is refused for
        them."""
        owner = self._find_side(owner_workspace)
        if not isinstance(owner, PairSide):
            return _refuse(NO_OPEN_SESSION, owner_workspace)
        if owner.habitat == "off":
            return _refuse(HABITATS_OFF, owner_workspace)
        other = self._find_other(owner, other_workspace)
        if isinstance(other, ArgumentsRefused):
            return other
        unproven = _find_unproven((owner, other))
        if unproven is not None:
            return _refuse(HABITAT_UNPROVEN, unproven.workspace_id)
        return owner, other

    def _find_other(self, owner: PairSide, other_workspace: str) -> PairSide | ArgumentsRefused:
        """The side ``other_workspace`` names, for a pair with ``owner``; or why the pair is
        refused for it: it isn't served, has no open session or is ``owner``'s own."""
        other = self._find_side(other_workspace)
        if other is None:
            return _refuse(NOT_SERVED, other_workspace)
        if isinstance(other, NoOpenSession):
            return _refuse(NO_OPEN_SESSION, other.workspace_id)
        if other.workspace_id == owner.workspace_id:
            return _refuse(SAME_WORKSPACE, other_workspace)
        return other

    async def _add(
        self,
        proposal: PairProposal,
        sides: tuple[PairSide, PairSide],
        terms: ContractTerms,
        planner_role: str,
    ) -> PairProposed | ArgumentsRefused:
        """Add the drafts of ``proposal`` to both ``sides``, the owner's first, keep the pair
        and its contract's first version, ``terms``, and tell both sides; returns the pair, or,
        when the store fails, why, with both drafts removed again."""
        owner, other = sides
        this_task = _make_side_task(owner, proposal.this_task)
        other_task = _make_side_task(other, proposal.other_task)
        this_id = await owner.tasks.change(lambda board: board.add_draft(this_task, planner_role))
        other_id = await other.tasks.change(
            lambda board: board.add_draft(other_task, None, origin=PAIRED_ORIGIN)
        )
        pair = start_pair(
            (self._new_id(), self._new_id()),
            TaskRef(owner.workspace_id, owner.session_id, this_id),
            TaskRef(other.workspace_id, other.session_id, other_id),
            proposal.provider,
        )
        try:
            await self._store.save_contract(write_first_contract(pair, terms))
            await self._store.save_pair(pair)
        except StoreFailed as exc:
            await _remove_draft(owner, this_id)
            await _remove_draft(other, other_id)
            return ArgumentsRefused(f"Couldn't keep the pair: {exc}")
        await self._tell(pair, 1)
        return PairProposed(pair.id, this_id, other.workspace_id, other_id)

    async def check_accept(self, task: TaskRef) -> None:
        """Refuse accepting the draft ``task`` if it's a side of a draft pair whose other side's
        draft, its session still open, couldn't be accepted there: its role is disabled or its
        habitat isn't ready for it. The refusal keeps the other side's code and names its
        workspace."""
        found = await self._find_other_draft(task)
        if found is None:
            return
        side, role = found
        try:
            check_role_work(side.roles, role, side.ready)
        except Refused as refused:
            message = word_other_side_refusal(side.workspace_id, refused.message)
            raise Refused(refused.code, message) from refused

    async def _find_other_draft(self, task: TaskRef) -> tuple[PairSide, str] | None:
        """The open side and the role of the other draft of the draft pair ``task`` is a side
        of; none unless there's one still a draft in its open session."""
        pair = await self._store.find_pair_of_task(task)
        if pair is None or accept_pair(pair) is None:
            return None
        other = find_other_side(pair, task)
        side = self._find_open_side(other)
        return None if side is None else _find_draft_role(side, other.task_id)

    async def note_accepted(self, task: TaskRef) -> None:
        """Have the pair whose draft ``task`` was just accepted work, accepting its other side's
        draft too if that side's session is still open, and tell both sides; nothing unless
        ``task`` is a side of a draft pair. If the other side's draft can no longer be accepted
        there, as its gates changed since :meth:`check_accept`, it stays a draft, its lane isn't
        kicked, and ``task``'s side is also told why with ``ErrorOccurred``; the pair works
        all the same, as ``task``'s side already does."""
        pair = await self._store.find_pair_of_task(task)
        working = None if pair is None else accept_pair(pair)
        if working is None:
            return
        other = find_other_side(working, task)
        # The other side is found afresh after the last await, and its draft accepted with no
        # await between, so its gates are those it has as it's accepted.
        side = self._find_open_side(other)
        refused = None if side is None else await _accept_draft(side, other.task_id)
        await self._store.save_pair(working)
        await self._tell(working, await self._find_version(working))
        if side is not None and refused is not None:
            message = word_other_side_refusal(side.workspace_id, refused.message)
            await self._publish_to(task, ErrorOccurred(code=refused.code, message=message))

    async def note_removed(self, task: TaskRef) -> None:
        """Give up the pair whose draft ``task`` was just removed, removing its other side's
        draft too if that side's session is still open, and tell both sides; nothing unless
        ``task`` is a side of a draft pair."""
        pair = await self._store.find_pair_of_task(task)
        given_up = None if pair is None else give_up_pair(pair)
        if given_up is None:
            return
        await self._store.save_pair(given_up)
        other = find_other_side(given_up, task)
        side = self._find_open_side(other)
        if side is not None:
            await _remove_draft(side, other.task_id)
        await self._tell(given_up, await self._find_version(given_up))

    async def note_parked(self, task: TaskRef) -> None:
        """Run the integration check of the pair ``task`` is a side of, once both its sides'
        work is parked, as :meth:`PairLandings.note_parked` says."""
        await self._landings.note_parked(task)

    async def reopen(self, workspace_ids: Iterable[str]) -> None:
        """Have each pair with a side in the workspaces ``workspace_ids`` that a restart left
        integrating, ready or landing work again, as :meth:`PairLandings.reopen` says; a store
        that fails meanwhile is recorded on the span, and the pairs it failed on are left as
        they are."""
        try:
            found = [await self._store.find_pairs_of_workspace(each) for each in workspace_ids]
            kept = [pair for pairs in found for pair in pairs]
            await self._landings.reopen({pair.id: pair for pair in kept}.values())
        except StoreFailed as exc:
            current_span().error(word_pairs_not_reopened(str(exc)), exc)

    async def close(self) -> None:
        """Stop every pair's integration check and landing, and wait for them to end."""
        await self._landings.close()

    def _find_lane(self, task: TaskRef) -> PairLane | None:
        """The work lane of the side ``task`` is in, served with its session open; none if it
        isn't, or runs none."""
        side = self._find_open_side(task)
        return None if side is None else side.lane

    def _find_open_side(self, task: TaskRef) -> PairSide | None:
        """The side ``task`` is in, if its workspace is served with ``task``'s session open."""
        side = self._find_side(task.workspace_id)
        if isinstance(side, PairSide) and side.session_id == task.session_id:
            return side
        return None

    async def edit_contract(self, command: EditContract) -> None:
        """Make the contract ``command`` gives the next version of its pair's, telling both
        sides with ``ContractChanged`` and ``PairChanged``; refused for a pair there's none of,
        one no longer a draft, or a contract that isn't valid."""
        pair = await self._store.load_pair(command.pair_id)
        if pair is None:
            raise _refuse_edit(UNKNOWN_PAIR)
        workspaces = (pair.provider.workspace_id, pair.consumer.workspace_id)
        given = command.model_dump(include={"text", "files", "services", "steps"})
        latest = await self._store.load_latest_contract(pair.contract_id)
        assert latest is not None  # A pair is kept after its contract's first version.
        edited = revise_contract(pair, latest, read_contract(given, workspaces))
        if isinstance(edited, ContractRefused):
            raise _refuse_edit(CONTRACT_INVALID, edited.reason)
        if not isinstance(edited, Contract):
            raise _refuse_edit(edited)
        await self._store.save_contract(edited)
        changed = ContractChanged(
            pair_id=pair.id, version=edited.version, diff=diff_contracts(latest, edited)
        )
        await self._publish(pair, changed)
        await self._tell(pair, edited.version)

    async def find_pairing(self, task: TaskRef) -> Pairing | None:
        """``task``'s place in the pair it's a side of, with its contract's latest version,
        while the pair works; none otherwise."""
        pair = await self._store.find_pair_of_task(task)
        if pair is None:
            return None
        contract = await self._store.load_latest_contract(pair.contract_id)
        assert contract is not None  # A pair is kept after its contract's first version.
        return find_pairing(pair, task, contract)

    async def find_escalated(self, task: TaskRef) -> TaskPair | None:
        """The pair ``task`` is a side of, while it's escalated; none otherwise."""
        pair = await self._store.find_pair_of_task(task)
        return pair if is_escalated(pair) else None

    async def send_mail(self, pairing: Pairing, text: str) -> str | ArgumentsRefused:
        """Send ``text`` from ``pairing``'s task to its pair's other side, cut to 8 KB, kept with
        its count on the pair in one write and then told to both sides with ``PeerMessageSent``
        and ``PairChanged``; returns the reply saying so, or why it's refused: the pair no
        longer works. A store that fails keeps neither, and nothing is told."""
        async with self._counting:
            pair = await self._store.load_pair(pairing.pair.id)
            written = write_mail(pairing, pair, text, self._new_id(), self._now())
            if isinstance(written, ArgumentsRefused):
                return written
            message, counted = written
            await self._store.add_counted_message(message, counted)
        await self._publish(counted, describe_message(message))
        await self._tell(counted, await self._find_version(counted))
        return word_sent(message, text)

    async def request_change(
        self, pairing: Pairing, request: ChangeRequest
    ) -> str | ArgumentsRefused:
        """Send ``request`` from ``pairing``'s task to the planner that owns its pair: kept as a
        ``contract_request`` to no task, told to both sides with ``PeerMessageSent``, shown to
        the owner as a ``Notice`` and heard by its planner in a turn of its own; returns the
        reply saying so, or why it's refused: the pair no longer works."""
        pair = await self._store.load_pair(pairing.pair.id)
        refusal = check_requestable(pair)
        if refusal is not None:
            return ArgumentsRefused(refusal)
        assert pair is not None  # check_requestable refuses a missing pair.
        latest = await self._store.load_latest_contract(pair.contract_id)
        assert latest is not None  # A pair is kept after its contract's first version.
        asked = replace(pairing, pair=pair, contract=latest)
        message = write_change_request(asked, request, self._new_id(), self._now())
        await self._store.add_peer_message(message)
        await self._publish(pair, describe_message(message))
        owner = self._find_side(pair.owner_workspace_id)
        if isinstance(owner, PairSide):
            await owner.publish(Notice(message=message.text))
            owner.ask_planner(message.text)
        return CHANGE_REQUESTED

    async def revise(
        self, owner_workspace: str, arguments: Mapping[str, Any], limit: int
    ) -> str | ArgumentsRefused:
        """Revise the contract a ``revise_contract`` call's ``arguments`` name, from the planner
        of ``owner_workspace``, as its next version, telling both sides with
        ``ContractChanged`` and ``PairChanged`` and writing its files for their runs; returns
        the reply saying so. Once the pair's changes run out at ``limit``, the pair is
        escalated instead (:meth:`_end_escalated`). Refused for a pair the planner doesn't own, one
        escalated or not worked on or integrated, or a contract that isn't valid. The version is
        kept with its count on the pair in one write: a store that fails keeps neither, and
        nothing is told."""
        revision = read_revision(arguments)
        if isinstance(revision, ArgumentsRefused):
            return revision
        async with self._counting:
            pair = await self._store.load_pair(revision.pair_id)
            refusal = check_revisable(pair, owner_workspace)
            if refusal is not None:
                return ArgumentsRefused(word_revision_refusal(refusal, revision.pair_id))
            assert pair is not None  # check_revisable refuses a pair there's none of.
            latest = await self._store.load_latest_contract(pair.contract_id)
            assert latest is not None  # A pair is kept after its contract's first version.
            workspaces = (pair.provider.workspace_id, pair.consumer.workspace_id)
            terms = read_contract(name_revision_workspaces(revision, pair), workspaces)
            revised = revise_working_contract(pair, latest, terms, limit)
            if isinstance(revised, ContractRefused):
                reason = revised.reason
                return ArgumentsRefused(word_contract_edit_refusal(CONTRACT_INVALID, reason))
            if isinstance(revised, Revised):
                await self._store.save_counted_contract(revised.contract, revised.pair)
            else:
                await self._store.save_pair(revised.pair)
        if isinstance(revised, Escalated):
            ends = await self._end_escalated(revised.pair, latest.version)
            return ArgumentsRefused(word_escalated(revised.pair, ends))
        await self._apply(revised, latest)
        return word_revised(revised.contract)

    async def _apply(self, revised: Revised, latest: Contract) -> None:
        """Tell both sides of ``revised``'s pair its contract changed from ``latest``, and write
        the new version's files on each side served."""
        contract, pair = revised.contract, revised.pair
        diff = diff_contracts(latest, contract)
        await self._publish(
            pair, ContractChanged(pair_id=pair.id, version=contract.version, diff=diff)
        )
        await self._tell(pair, contract.version)
        for side in self._find_served(pair):
            await side.write_contract(contract)

    async def _end_escalated(self, pair: TaskPair, contract_version: int) -> EscalationEnds:
        """Tell both sides of ``pair``, kept escalated, its contract at ``contract_version``,
        give up each side's task, its running agents stopped, their work kept as a given-up
        task's is, and it and its fixes waiting to run never started, and ask the owner, in a
        notice in both workspaces naming how each side's task ended, to decide how to go on;
        returns how they ended."""
        await self._tell(pair, contract_version)
        ends = EscalationEnds(
            await self._give_up_side(pair, pair.provider),
            await self._give_up_side(pair, pair.consumer),
        )
        await self._publish(pair, Notice(message=word_escalation_notice(pair, ends)))
        return ends

    async def _give_up_side(self, pair: TaskPair, task: TaskRef) -> SideEnd:
        """Give up ``task``, a side of ``pair``, and its fixes, where its workspace is served
        with its session open, for :data:`ESCALATED_REASON`; returns how that ended,
        ``not_served`` where it isn't."""
        side = self._find_side(task.workspace_id)
        if not isinstance(side, PairSide) or side.session_id != task.session_id:
            return "not_served"
        return await side.give_up_pair(pair.id, task.task_id, ESCALATED_REASON)

    def _find_served(self, pair: TaskPair) -> list[PairSide]:
        """The sides of ``pair`` whose workspaces are served with an open session."""
        found = (self._find_side(ref.workspace_id) for ref in (pair.provider, pair.consumer))
        return [side for side in found if isinstance(side, PairSide)]

    async def read_mail(self, pairing: Pairing) -> str:
        """The messages waiting for ``pairing``'s task, oldest first, each with when and from
        which side it was sent, marked read; "No peer messages." for none."""
        messages = await self._store.list_unread_messages(pairing.task)
        await self._store.mark_messages_read([message.id for message in messages])
        return word_mail(messages, pairing.pair)

    async def count_mail(self, task: TaskRef) -> int:
        """How many messages wait for ``task``."""
        return await self._store.count_unread_messages(task)

    async def describe_pairs(self, workspace_id: str) -> PairsRead:
        """The pairs with a side in the workspace ``workspace_id``, each as it now stands, its
        contract at its latest version, in the order they were first kept; none if they can't
        be read, with the error saying why."""
        try:
            kept = await self._store.find_pairs_of_workspace(workspace_id)
            sided = [pair for pair in kept if _has_side_in(pair, workspace_id)]
            described = [describe_pair(pair, await self._find_version(pair)) for pair in sided]
            return PairsRead(tuple(described))
        except ReadFailed as exc:
            return PairsRead(
                error=ErrorOccurred(code=INTERNAL, message=word_unread_pairs(str(exc)))
            )

    async def _find_version(self, pair: TaskPair) -> int:
        """The latest version of ``pair``'s contract, 1 if none is kept."""
        latest = await self._store.load_latest_contract(pair.contract_id)
        return 1 if latest is None else latest.version

    async def _tell_latest(self, pair: TaskPair) -> None:
        """Tell both sides of ``pair`` how it stands, its contract at its latest version."""
        await self._tell(pair, await self._find_version(pair))

    async def _tell(self, pair: TaskPair, contract_version: int) -> None:
        """Tell both sides of ``pair`` how it stands, its contract at ``contract_version``."""
        await self._publish(pair, describe_pair(pair, contract_version))

    async def _publish(self, pair: TaskPair, event: Event) -> None:
        """Publish ``event`` into the open session of each side of ``pair`` still served."""
        for ref in (pair.provider, pair.consumer):
            await self._publish_to(ref, event)

    async def _publish_to(self, ref: TaskRef, event: Event) -> None:
        """Publish ``event`` into the open session of ``ref``'s workspace, if it's served."""
        side = self._find_side(ref.workspace_id)
        if isinstance(side, PairSide):
            await side.publish(event)


def _has_side_in(pair: TaskPair, workspace_id: str) -> bool:
    """Whether ``pair`` has a side in the workspace ``workspace_id``."""
    return workspace_id in (pair.provider.workspace_id, pair.consumer.workspace_id)


def _find_unproven(sides: tuple[PairSide, PairSide]) -> PairSide | None:
    """The first of ``sides`` whose habitat isn't proven, if one isn't."""
    return next((side for side in sides if side.habitat != "proven"), None)


def _refuse(reason: ProposalRefusal, workspace: str) -> ArgumentsRefused:
    """The refusal of a pair proposed for ``reason``, naming ``workspace``."""
    return ArgumentsRefused(word_proposal_refusal(reason, workspace))


def _refuse_edit(reason: ContractEditRefusal, detail: str = "") -> Refused:
    """The refusal of ``EditContract`` for ``reason``, with ``detail``, if given."""
    return Refused(
        find_contract_edit_refusal_code(reason), word_contract_edit_refusal(reason, detail)
    )


def _read_terms(
    proposal: PairProposal, owner: PairSide, other: PairSide
) -> ContractTerms | ArgumentsRefused:
    """The terms of ``proposal``'s contract between ``owner`` and ``other``, its services and
    steps naming either by id, by path or as ``this`` or ``other``; or why it's refused."""
    aliases = alias_sides(
        SideAddress(owner.workspace_id, owner.path),
        SideAddress(other.workspace_id, other.path),
        proposal.other_workspace,
    )
    named = name_contract_workspaces(proposal.contract, aliases)
    terms = read_contract(named, (owner.workspace_id, other.workspace_id))
    if isinstance(terms, ContractRefused):
        return ArgumentsRefused(word_contract_edit_refusal(CONTRACT_INVALID, terms.reason))
    return terms


def _refuse_coder(side: PairSide) -> ArgumentsRefused | None:
    """Why a pair is refused for ``side``'s coder: it's disabled, or there's none; none if it
    can take the task."""
    refusal = suggestion_refusal(side.roles) or (
        None if CODER in side.roles else disabled_note(CODER)
    )
    return None if refusal is None else ArgumentsRefused(refusal)


def _make_side_task(side: PairSide, proposed: ProposedSide) -> TaskSpec:
    """The coder's task ``proposed`` becomes on ``side``'s board."""
    return suggested_task(side.roles[CODER], proposed.title, proposed.prompt)


def _find_draft_role(side: PairSide, task_id: str) -> tuple[PairSide, str] | None:
    """``side`` and the role of its task ``task_id``, if it's still a draft; none if not."""
    draft = side.tasks.board.find(task_id)
    if draft is None or draft.status != "draft":
        return None
    return side, draft.task.role


async def _accept_draft(side: PairSide, task_id: str) -> Refused | None:
    """Accept ``side``'s task ``task_id`` if it's still a draft, kicking off its role's lane;
    returns why it's refused, leaving it a draft, if its role is disabled or its habitat isn't
    ready for it, as ``check_role_work`` says."""

    def accept(board: TaskBoard) -> str | Refused | None:
        state = board.find(task_id)
        if state is None or state.status != "draft":
            return None
        try:
            check_role_work(side.roles, state.task.role, side.ready)
        except Refused as refused:
            return refused
        board.accept(task_id)
        return state.task.role

    accepted = await side.tasks.change(accept)
    if isinstance(accepted, str):
        side.kick(accepted)
        return None
    return accepted


async def _remove_draft(side: PairSide, task_id: str) -> None:
    """Take ``side``'s task ``task_id`` off its board if it's still a draft."""

    def remove(board: TaskBoard) -> None:
        state = board.find(task_id)
        if state is not None and state.status == "draft":
            board.remove(task_id)

    await side.tasks.change(remove)


class PairDrafts:
    """The drafts on the board of the workspace ``workspace_id``, in the session ``session_id``
    gives as open, as its commands tell the pairs ``pairs`` gives, if any, of each accepted or
    removed."""

    def __init__(
        self,
        workspace_id: str,
        session_id: Callable[[], str],
        pairs: Callable[[], TaskPairs | None],
    ) -> None:
        self._workspace_id = workspace_id
        self._session_id = session_id
        self._pairs = pairs

    async def check_accept(self, task_id: str) -> None:
        """Refuse accepting the draft ``task_id`` if it's a side of a draft pair whose other
        side couldn't be accepted, as :meth:`TaskPairs.check_accept` says."""
        pairs = self._pairs()
        if pairs is not None:
            await pairs.check_accept(TaskRef(self._workspace_id, self._session_id(), task_id))

    async def note_accepted(self, task_id: str) -> None:
        """Accept the other side of the draft pair whose task ``task_id`` was accepted, if
        it's one."""
        pairs = self._pairs()
        if pairs is not None:
            await pairs.note_accepted(TaskRef(self._workspace_id, self._session_id(), task_id))

    async def note_removed(self, task_id: str) -> None:
        """Remove the other side of the draft pair whose task ``task_id`` was removed, if it's
        one."""
        pairs = self._pairs()
        if pairs is not None:
            await pairs.note_removed(TaskRef(self._workspace_id, self._session_id(), task_id))


NO_PAIR_DRAFTS = PairDrafts("", lambda: "", lambda: None)
"""The drafts of a workspace with no pairs."""


def _find_nothing_fixed(task_id: str) -> str | None:
    """No task that task ``task_id`` fixes: it fixes none."""
    return None


class PeerMail:
    """The mail of the paired tasks of the workspace ``workspace_id``, in the session
    ``session_id`` gives as open, as the pairs ``pairs`` gives, if any, keep it. A task fixing
    another, as ``find_fixed`` says by id, has the place of the first task of its chain of
    fixes in its pair, so a fix's agent reads and sends that task's mail."""

    def __init__(
        self,
        workspace_id: str,
        session_id: Callable[[], str],
        pairs: Callable[[], TaskPairs | None],
        find_fixed: Callable[[str], str | None] = _find_nothing_fixed,
    ) -> None:
        self._workspace_id = workspace_id
        self._session_id = session_id
        self._pairs = pairs
        self._find_fixed = find_fixed

    async def find_pairing(self, task_id: str) -> Pairing | None:
        """The place of task ``task_id``, or the task its chain of fixes started from, in the
        pair it's a side of, while that works; none otherwise, or with no pairs."""
        pairs = self._pairs()
        if pairs is None:
            return None
        first = find_first_fixed(task_id, self._find_fixed)
        return await pairs.find_pairing(TaskRef(self._workspace_id, self._session_id(), first))

    async def find_escalated(self, task_id: str) -> TaskPair | None:
        """The pair task ``task_id``, or the task its chain of fixes started from, is a side of,
        while it's escalated, so no fix of it may run; none otherwise, or with no pairs."""
        pairs = self._pairs()
        if pairs is None:
            return None
        first = find_first_fixed(task_id, self._find_fixed)
        return await pairs.find_escalated(TaskRef(self._workspace_id, self._session_id(), first))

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


NO_PEER_MAIL = PeerMail("", lambda: "", lambda: None)
"""The mail of a workspace with no pairs."""
