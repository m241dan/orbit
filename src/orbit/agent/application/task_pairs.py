"""Pairs of tasks across two workspaces a control plane serves: proposed by one workspace's
planner as a draft on each side's board, accepted or removed together, and their contract
changed while they're drafts."""

import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

from orbit.agent.application.outbox import PairsRead
from orbit.agent.application.ports import PairStore, ReadFailed, StoreFailed
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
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
from orbit.agent.domain.refusals import ArgumentsRefused, Refused
from orbit.agent.domain.roles import Role, disabled_note
from orbit.agent.domain.run_images import check_role_work
from orbit.agent.domain.suggestions import suggested_task, suggestion_refusal
from orbit.protocol import (
    CODER,
    INTERNAL,
    PAIRED_ORIGIN,
    ContractChanged,
    EditContract,
    ErrorOccurred,
    Event,
    TaskSpec,
)
from orbit.protocol.pairs import (
    CONTRACT_INVALID,
    UNKNOWN_PAIR,
    ContractEditRefusal,
    find_contract_edit_refusal_code,
    word_contract_edit_refusal,
)


@dataclass(frozen=True)
class PairSide:
    """A workspace served, as a pair's side: its ``workspace_id``, the ``session_id`` of its
    open session, its ``path``, if it's given one, where its ``habitat`` stands, the ``tasks``
    of that session, which its drafts go on, what ``publish``\\es into it, its agents'
    ``roles``, what has the lane of a role, by name, ``kick`` off the tasks waiting in it, and
    what says whether its habitat is ``ready`` for work of a role, or of every role but those
    exempt when none is named."""

    workspace_id: str
    session_id: str
    path: str | None
    habitat: SideHabitat
    tasks: Tasks
    publish: Callable[[Event], Awaitable[None]]
    roles: Mapping[str, Role]
    kick: Callable[[str], None]
    ready: Callable[[str | None], bool]


@dataclass(frozen=True)
class NoOpenSession:
    """A workspace served, ``workspace_id``, that has no open session to add a draft to, as it's
    closing."""

    workspace_id: str


FindSide = Callable[[str], PairSide | NoOpenSession | None]
"""The workspace served of an id or a path, as a pair's side; none if none is served so."""


def _make_id() -> str:
    """A fresh id for a pair or a contract."""
    return uuid.uuid4().hex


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
    (:meth:`edit_contract`)."""

    def __init__(
        self, store: PairStore, find_side: FindSide, new_id: Callable[[], str] = _make_id
    ) -> None:
        self._store = store
        self._find_side = find_side
        self._new_id = new_id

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
