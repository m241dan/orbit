from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from orbit.agent.application.outbox import PairsRead
from orbit.agent.application.pair_landings import (
    DEFAULT_LANDING_PARTS,
    LandingParts,
    PairLandings,
    PairLane,
)
from orbit.agent.application.ports import MountContract, PairStore, ReadFailed, StoreFailed
from orbit.agent.application.tasks import IdMaker, Tasks, make_id, read_utc_clock
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.contract_changes import (
    CHANGE_REQUESTED,
    ESCALATED_REASON,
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
from orbit.agent.domain.pair_integration import REOPENED_STATES, word_pairs_not_reopened
from orbit.agent.domain.pair_proposals import (
    HABITAT_UNPROVEN,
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
    find_other_side,
    is_bound,
    is_escalated,
    read_contract,
)
from orbit.agent.domain.peer_mail import (
    Pairing,
    describe_message,
    find_pairing,
    word_mail,
    word_sent,
    write_mail,
)
from orbit.agent.domain.refusals import ArgumentsRefused, Refused
from orbit.agent.domain.roles import Role, disabled_note
from orbit.agent.domain.run_images import check_role_work
from orbit.agent.domain.suggestions import suggested_task, suggestion_refusal
from orbit.execution import ignore_awaited, ignore_change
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
from orbit.protocol.habitats import WorkRefusal
from orbit.protocol.pairs import (
    CONTRACT_INVALID,
    UNKNOWN_PAIR,
    ContractEditRefusal,
    find_contract_edit_refusal_code,
    word_contract_edit_refusal,
)
from orbit.tracing import SpanName, span_block


async def give_up_nothing(pair_id: str, task_id: str, reason: str) -> SideEnd:
    return "idle"


@dataclass(frozen=True)
class PairSide:
    workspace_id: str
    session_id: str
    path: str | None
    habitat: SideHabitat
    tasks: Tasks
    publish: Callable[[Event], Awaitable[None]]
    roles: Mapping[str, Role]
    kick: Callable[[str], None]
    find_refusal: Callable[[str | None], WorkRefusal | None]
    ask_planner: Callable[[str], None] = ignore_change
    give_up_pair: Callable[[str, str, str], Awaitable[SideEnd]] = give_up_nothing
    write_contract: MountContract = ignore_awaited
    lane: PairLane | None = None


@dataclass(frozen=True)
class NoOpenSession:
    workspace_id: str


FindSide = Callable[[str], PairSide | NoOpenSession | None]


class TaskPairs:
    def __init__(
        self,
        store: PairStore,
        find_side: FindSide,
        new_id: IdMaker = make_id,
        now: Callable[[], datetime] = read_utc_clock,
        parts: LandingParts = DEFAULT_LANDING_PARTS,
    ) -> None:
        self._store = store
        self._find_side = find_side
        self._new_id = new_id
        self._now = now
        self._telemetry = parts.telemetry
        self._landings = PairLandings(
            store, self._find_lane, self._tell_latest, self._publish, parts
        )
        self._counting = self._landings.moving

    async def propose(
        self, owner_workspace: str, planner_role: str, arguments: Mapping[str, Any]
    ) -> PairProposed | ArgumentsRefused:
        """Propose the pair a ``propose_paired_task`` call's ``arguments`` ask for, from the planner
        ``planner_role`` of ``owner_workspace``; returns it, or why it's refused. A store that fails
        to keep it leaves neither draft."""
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
        owner = self._find_side(owner_workspace)
        if not isinstance(owner, PairSide):
            return _refuse(NO_OPEN_SESSION, owner_workspace)
        other = self._find_other(owner, other_workspace)
        if isinstance(other, ArgumentsRefused):
            return other
        unproven = _find_unproven((owner, other))
        if unproven is not None:
            return _refuse(HABITAT_UNPROVEN, unproven.workspace_id)
        return owner, other

    def _find_other(self, owner: PairSide, other_workspace: str) -> PairSide | ArgumentsRefused:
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
        """Refuse accepting the draft ``task`` if the other draft of its draft pair, its session
        still open, couldn't be accepted there. The refusal keeps the other side's code and names
        its workspace."""
        found = await self._find_other_draft(task)
        if found is None:
            return
        side, role = found
        try:
            check_role_work(side.roles, role, side.find_refusal)
        except Refused as refused:
            message = word_other_side_refusal(side.workspace_id, refused.message)
            raise Refused(refused.code, message) from refused

    async def _find_other_draft(self, task: TaskRef) -> tuple[PairSide, str] | None:
        pair = await self._store.find_pair_of_task(task)
        if pair is None or accept_pair(pair) is None:
            return None
        other = find_other_side(pair, task)
        side = self._find_open_side(other)
        return None if side is None else _find_draft_role(side, other.task_id)

    async def note_accepted(self, task: TaskRef) -> None:
        """Have the pair whose draft ``task`` was just accepted work, accepting its other draft too
        where that side's session is still open. If that draft can no longer be accepted, it stays a
        draft and ``task``'s side is told why; the pair works all the same."""
        pair = await self._store.find_pair_of_task(task)
        working = None if pair is None else accept_pair(pair)
        if working is None:
            return
        other = find_other_side(working, task)
        side = self._find_open_side(other)
        refused = None if side is None else await _accept_draft(side, other.task_id)
        await self._store.save_pair(working)
        await self._tell(working, await self._find_version(working))
        if side is not None and refused is not None:
            message = word_other_side_refusal(side.workspace_id, refused.message)
            await self._publish_to(task, ErrorOccurred(code=refused.code, message=message))

    async def note_removed(self, task: TaskRef) -> None:
        """Give up the pair whose draft ``task`` was just removed, removing its other draft too
        where that side's session is still open."""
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
        await self._landings.note_parked(task)

    async def reopen(self, workspace_ids: Iterable[str]) -> None:
        """Have each pair with a side in ``workspace_ids`` that a restart left integrating, ready or
        landing work again; the pairs a failing store fails on are left as they are."""
        with span_block(self._telemetry.start(SpanName.PAIR_REOPEN)) as span:
            try:
                found = [
                    await self._store.find_pairs_of_workspace(each, REOPENED_STATES)
                    for each in workspace_ids
                ]
                kept = [pair for pairs in found for pair in pairs]
                await self._landings.reopen({pair.id: pair for pair in kept}.values())
            except StoreFailed as exc:
                span.error(word_pairs_not_reopened(str(exc)), exc)

    async def close(self) -> None:
        """Stop every pair's integration check and landing, and wait for them to end."""
        await self._landings.close()

    def _find_lane(self, task: TaskRef) -> PairLane | None:
        side = self._find_open_side(task)
        return None if side is None else side.lane

    def _find_open_side(self, task: TaskRef) -> PairSide | None:
        side = self._find_side(task.workspace_id)
        if isinstance(side, PairSide) and side.session_id == task.session_id:
            return side
        return None

    async def edit_contract(self, command: EditContract) -> None:
        """Make the contract ``command`` gives the next version of its pair's. Raises
        :class:`Refused` when there's no such pair, it's no longer a draft, or the contract isn't
        valid."""
        pair = await self._store.load_pair(command.pair_id)
        if pair is None:
            raise _refuse_edit(UNKNOWN_PAIR)
        workspaces = (pair.provider.workspace_id, pair.consumer.workspace_id)
        given = command.model_dump(include={"text", "files", "services", "steps"})
        latest = await self._store.load_latest_contract(pair.contract_id)
        assert latest is not None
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
        """The place of ``task`` in the pair it's a side of, with its contract's latest version,
        while the pair works; none otherwise."""
        pair = await self._store.find_pair_of_task(task)
        if pair is None:
            return None
        contract = await self._store.load_latest_contract(pair.contract_id)
        assert contract is not None
        return find_pairing(pair, task, contract)

    async def find_contract(self, task: TaskRef) -> Contract | None:
        """The latest version of the contract of the pair ``task`` is a side of, while its sides
        are bound to it, landing included; none otherwise."""
        pair = await self._store.find_pair_of_task(task)
        if not is_bound(pair):
            return None
        return await self._store.load_latest_contract(pair.contract_id)

    async def find_escalated(self, task: TaskRef) -> TaskPair | None:
        pair = await self._store.find_pair_of_task(task)
        return pair if is_escalated(pair) else None

    async def send_mail(self, pairing: Pairing, text: str) -> str | ArgumentsRefused:
        """Send ``text`` from ``pairing``'s task to its pair's other side, cut to 8 KB; returns the
        reply, or why it's refused once the pair no longer works. A store that fails keeps nothing,
        and nothing is told."""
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
        """Send ``request`` from ``pairing``'s task to the planner that owns its pair, which hears
        it in a turn of its own; returns the reply, or why it's refused once the pair no longer
        works."""
        pair = await self._store.load_pair(pairing.pair.id)
        refusal = check_requestable(pair)
        if refusal is not None:
            return ArgumentsRefused(refusal)
        assert pair is not None
        latest = await self._store.load_latest_contract(pair.contract_id)
        assert latest is not None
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
        """Revise the contract a ``revise_contract`` call's ``arguments`` name as its next version,
        or escalate the pair once its changes run out at ``limit``; returns the reply, or why it's
        refused. A store that fails keeps nothing, and nothing is told."""
        revision = read_revision(arguments)
        if isinstance(revision, ArgumentsRefused):
            return revision
        async with self._counting:
            pair = await self._store.load_pair(revision.pair_id)
            refusal = check_revisable(pair, owner_workspace)
            if refusal is not None:
                return ArgumentsRefused(word_revision_refusal(refusal, revision.pair_id))
            assert pair is not None
            latest = await self._store.load_latest_contract(pair.contract_id)
            assert latest is not None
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
                self._landings.forget(revised.pair.id)
        if isinstance(revised, Escalated):
            ends = await self._end_escalated(revised.pair, latest.version)
            return ArgumentsRefused(word_escalated(revised.pair, ends))
        await self._apply(revised, latest)
        return word_revised(revised.contract)

    async def _apply(self, revised: Revised, latest: Contract) -> None:
        contract, pair = revised.contract, revised.pair
        diff = diff_contracts(latest, contract)
        await self._publish(
            pair, ContractChanged(pair_id=pair.id, version=contract.version, diff=diff)
        )
        await self._tell(pair, contract.version)
        for side in self._find_served(pair):
            await side.write_contract(contract)

    async def _end_escalated(self, pair: TaskPair, contract_version: int) -> EscalationEnds:
        await self._tell(pair, contract_version)
        ends = EscalationEnds(
            await self._give_up_side(pair, pair.provider),
            await self._give_up_side(pair, pair.consumer),
        )
        await self._publish(pair, Notice(message=word_escalation_notice(pair, ends)))
        return ends

    async def _give_up_side(self, pair: TaskPair, task: TaskRef) -> SideEnd:
        side = self._find_side(task.workspace_id)
        if not isinstance(side, PairSide) or side.session_id != task.session_id:
            return "not_served"
        return await side.give_up_pair(pair.id, task.task_id, ESCALATED_REASON)

    def _find_served(self, pair: TaskPair) -> list[PairSide]:
        found = (self._find_side(ref.workspace_id) for ref in (pair.provider, pair.consumer))
        return [side for side in found if isinstance(side, PairSide)]

    async def read_mail(self, pairing: Pairing) -> str:
        """The messages waiting for ``pairing``'s task, oldest first, marking them read."""
        messages = await self._store.list_unread_messages(pairing.task)
        await self._store.mark_messages_read([message.id for message in messages])
        return word_mail(messages, pairing.pair)

    async def count_mail(self, task: TaskRef) -> int:
        return await self._store.count_unread_messages(task)

    async def describe_pairs(self, workspace_id: str) -> PairsRead:
        """The pairs with a side in the workspace ``workspace_id``, in the order they were first
        kept; none if they can't be read, with the error saying why."""
        try:
            kept = await self._store.find_versioned_pairs_of_workspace(workspace_id)
            described = [
                describe_pair(each.pair, _choose_version(each.contract_version))
                for each in kept
                if _has_side_in(each.pair, workspace_id)
            ]
            return PairsRead(tuple(described))
        except ReadFailed as exc:
            return PairsRead(
                error=ErrorOccurred(code=INTERNAL, message=word_unread_pairs(str(exc)))
            )

    async def _find_version(self, pair: TaskPair) -> int:
        latest = await self._store.load_latest_contract(pair.contract_id)
        return _choose_version(None if latest is None else latest.version)

    async def _tell_latest(self, pair: TaskPair) -> None:
        await self._tell(pair, await self._find_version(pair))

    async def _tell(self, pair: TaskPair, contract_version: int) -> None:
        await self._publish(pair, describe_pair(pair, contract_version))

    async def _publish(self, pair: TaskPair, event: Event) -> None:
        for ref in (pair.provider, pair.consumer):
            await self._publish_to(ref, event)

    async def _publish_to(self, ref: TaskRef, event: Event) -> None:
        side = self._find_side(ref.workspace_id)
        if isinstance(side, PairSide):
            await side.publish(event)


def _choose_version(version: int | None) -> int:
    return 1 if version is None else version


def _has_side_in(pair: TaskPair, workspace_id: str) -> bool:
    return workspace_id in (pair.provider.workspace_id, pair.consumer.workspace_id)


def _find_unproven(sides: tuple[PairSide, PairSide]) -> PairSide | None:
    return next((side for side in sides if side.habitat != "proven"), None)


def _refuse(reason: ProposalRefusal, workspace: str) -> ArgumentsRefused:
    return ArgumentsRefused(word_proposal_refusal(reason, workspace))


def _refuse_edit(reason: ContractEditRefusal, detail: str = "") -> Refused:
    return Refused(
        find_contract_edit_refusal_code(reason), word_contract_edit_refusal(reason, detail)
    )


def _read_terms(
    proposal: PairProposal, owner: PairSide, other: PairSide
) -> ContractTerms | ArgumentsRefused:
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
    refusal = suggestion_refusal(side.roles) or (
        None if CODER in side.roles else disabled_note(CODER)
    )
    return None if refusal is None else ArgumentsRefused(refusal)


def _make_side_task(side: PairSide, proposed: ProposedSide) -> TaskSpec:
    return suggested_task(side.roles[CODER], proposed.title, proposed.prompt)


def _find_draft_role(side: PairSide, task_id: str) -> tuple[PairSide, str] | None:
    draft = side.tasks.board.find(task_id)
    if draft is None or draft.status != "draft":
        return None
    return side, draft.task.role


async def _accept_draft(side: PairSide, task_id: str) -> Refused | None:

    def accept(board: TaskBoard) -> str | Refused | None:
        state = board.find(task_id)
        if state is None or state.status != "draft":
            return None
        try:
            check_role_work(side.roles, state.task.role, side.find_refusal)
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

    def remove(board: TaskBoard) -> None:
        state = board.find(task_id)
        if state is not None and state.status == "draft":
            board.remove(task_id)

    await side.tasks.change(remove)
