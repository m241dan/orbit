"""A working pair's contract changes: a paired coder's request to change it, which goes to the
planner that owns the pair, the planner's ``revise_contract`` call read, the next version it
makes or the escalation it meets once the pair's changes run out, and what the sides, the
planner and the owner are told of each."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Final, Literal

from orbit.agent.domain.pair_proposals import (
    OTHER_SIDE,
    SideAddress,
    alias_sides,
    name_contract_workspaces,
)
from orbit.agent.domain.pairs import (
    Contract,
    ContractRefused,
    ContractTerms,
    PeerMessage,
    TaskPair,
    TaskRef,
    cut_message,
    diff_contracts,
    find_other_side,
    is_spent,
    is_working,
)
from orbit.agent.domain.peer_mail import Pairing
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.tool_arguments import read_text, read_words
from orbit.protocol import TaskState

CHANGE_REQUESTED = "Sent to the planner; carry on with what you can."
"""The reply to a ``request_contract_change`` call that reached the planner."""

NO_CHANGE = "request_contract_change needs the change you ask for and the reason for it."
"""The refusal of a ``request_contract_change`` call with no change or no reason."""

REQUEST_GONE = "Your task's pair no longer works, so the request wasn't sent."
"""The refusal of a contract change asked for once the asker's pair stopped working."""

NO_PAIR_ID = "revise_contract needs the id of the pair whose contract it changes."
"""The refusal of a ``revise_contract`` call with no pair id."""

ESCALATED_REASON = "The pair's contract changed too often; the owner decides how to go on."
"""Why both sides' tasks of an escalated pair are given up."""

SideEnd = Literal["given_up", "verifying", "idle", "not_served"]
"""How escalating a pair ended a side's task: given up, running or waiting to run, its work
kept; left to finish as orbit verifies its work; with nothing running or waiting to run to give
up; or not reached, as its workspace isn't served with the pair's session open."""

SideStop = Literal["stopped", "nothing_stopped"]
"""What giving up a side's task of an escalated pair stopped: a run or a waiting task, given
up; or nothing."""


@dataclass(frozen=True)
class EscalationEnds:
    """How escalating a pair ended each side's task: the ``provider``'s and the
    ``consumer``'s."""

    provider: SideEnd
    consumer: SideEnd


RevisionRefusal = Literal["unknown_pair", "pair_not_live", "pair_escalated"]
"""Why a ``revise_contract`` call is refused: the planner owns no such pair, the pair isn't
worked on or integrated, or it's escalated."""

UNKNOWN_PAIR: Final = "unknown_pair"
PAIR_NOT_LIVE: Final = "pair_not_live"
PAIR_ESCALATED: Final = "pair_escalated"
"""The reasons a ``revise_contract`` call is refused."""

_REVISION_WORDS: dict[RevisionRefusal, str] = {
    UNKNOWN_PAIR: "You own no pair {pair_id!r}.",
    PAIR_ESCALATED: (
        "Pair {pair_id} is escalated, so its contract can't be revised; the owner decides how to"
        " go on."
    ),
    PAIR_NOT_LIVE: (
        "Pair {pair_id} isn't being worked on or integrated, so its contract can't be revised."
    ),
}

_LIVE = frozenset({"working", "integrating"})
"""The states a pair's contract may be revised in."""

_CONTRACT_PARTS = ("text", "files", "services", "steps")
"""The arguments of a ``revise_contract`` call that make its contract."""


@dataclass(frozen=True)
class ChangeRequest:
    """A paired coder's request to change its pair's contract: the ``change`` it asks for, and
    the ``reason`` for it."""

    change: str
    reason: str


@dataclass(frozen=True)
class Revision:
    """What a ``revise_contract`` call asks for: the pair ``pair_id``'s contract to say
    ``contract``, its text, files, services and steps as the call gives them."""

    pair_id: str
    contract: Mapping[str, Any]


@dataclass(frozen=True)
class Revised:
    """A contract revised: its new version, ``contract``, and its ``pair`` counting the
    change."""

    contract: Contract
    pair: TaskPair


@dataclass(frozen=True)
class Escalated:
    """A revision that met the pair's limit, which escalates ``pair`` rather than being
    applied."""

    pair: TaskPair


def read_change_request(arguments: Mapping[str, Any]) -> ChangeRequest | ArgumentsRefused:
    """The request a ``request_contract_change`` call's ``arguments`` make; or its refusal, when
    its change or reason is blank."""
    change = read_text(arguments, "change").strip()
    reason = read_text(arguments, "reason").strip()
    if not change or not reason:
        return ArgumentsRefused(NO_CHANGE)
    return ChangeRequest(change, reason)


def check_requestable(pair: TaskPair | None) -> str | None:
    """Why a change to ``pair``'s contract, the asker's pair as just loaded, can't be asked
    for: :data:`REQUEST_GONE` when there's no pair or it no longer works; none if it can."""
    return None if is_working(pair) else REQUEST_GONE


def word_change_request(pairing: Pairing, request: ChangeRequest) -> str:
    """What the planner that owns ``pairing``'s pair, and its owner, hear of ``request`` from
    ``pairing``'s task."""
    task = pairing.task
    return (
        f"The {pairing.side} side (task {task.task_id} in workspace {task.workspace_id!r}) asks"
        f" to change the contract of pair {pairing.pair.id} (version"
        f" {pairing.contract.version}): {request.change} Because: {request.reason.rstrip('.')}."
        " Answer with revise_contract, or tell the owner."
    )


def write_change_request(
    pairing: Pairing, request: ChangeRequest, message_id: str, sent_at: datetime
) -> PeerMessage:
    """The ``contract_request`` ``message_id`` sent at ``sent_at`` from ``pairing``'s task to
    the planner that owns its pair, to no task, saying what :func:`word_change_request` says,
    cut as :func:`cut_message` cuts it."""
    pair = pairing.pair
    planner = TaskRef(pair.owner_workspace_id, "", "")
    text = cut_message(word_change_request(pairing, request))
    return PeerMessage(
        message_id, pair.id, pairing.task, planner, "contract_request", text, sent_at
    )


def read_revision(arguments: Mapping[str, Any]) -> Revision | ArgumentsRefused:
    """The revision a ``revise_contract`` call's ``arguments`` ask for; or its refusal, when it
    names no pair."""
    pair_id = read_words(arguments, "pair_id")
    if not pair_id:
        return ArgumentsRefused(NO_PAIR_ID)
    contract = {part: arguments[part] for part in _CONTRACT_PARTS if part in arguments}
    return Revision(pair_id, contract)


def name_revision_workspaces(revision: Revision, pair: TaskPair) -> dict[str, Any]:
    """``revision``'s contract with each service's and step's ``workspace`` given as ``this``,
    the owner's, or ``other``, the other side's, replaced by ``pair``'s workspace id it
    names."""
    owner = (
        pair.provider if pair.provider.workspace_id == pair.owner_workspace_id else pair.consumer
    )
    other = find_other_side(pair, owner)
    aliases = alias_sides(
        SideAddress(owner.workspace_id, None), SideAddress(other.workspace_id, None), OTHER_SIDE
    )
    return name_contract_workspaces(revision.contract, aliases)


def check_revisable(pair: TaskPair | None, owner_workspace: str) -> RevisionRefusal | None:
    """Why ``pair``'s contract can't be revised by the planner of ``owner_workspace``: there's
    no pair, or it's another's; it's escalated; or it isn't worked on or integrated; none if
    it can be."""
    if pair is None or pair.owner_workspace_id != owner_workspace:
        return UNKNOWN_PAIR
    if pair.state == "escalated":
        return PAIR_ESCALATED
    return None if pair.state in _LIVE else PAIR_NOT_LIVE


def revise_working_contract(
    pair: TaskPair, latest: Contract, terms: ContractTerms | ContractRefused, limit: int
) -> Revised | Escalated | ContractRefused:
    """``pair``'s contract revised after ``latest`` to say ``terms``, the pair counting the
    change; ``pair`` escalated instead, the change not applied, once its changes run out at
    ``limit``, as :func:`is_spent` says; or why ``terms`` were refused."""
    if is_spent(pair, limit):
        return Escalated(replace(pair, state="escalated"))
    if isinstance(terms, ContractRefused):
        return terms
    contract = Contract(
        id=latest.id,
        pair_id=pair.id,
        version=latest.version + 1,
        text=terms.text,
        files=terms.files,
        services=terms.services,
        steps=terms.steps,
    )
    return Revised(contract, replace(pair, revisions_used=pair.revisions_used + 1))


def word_revision_refusal(reason: RevisionRefusal, pair_id: str) -> str:
    """What tells the planner its ``revise_contract`` of the pair ``pair_id`` was refused for
    ``reason``."""
    return _REVISION_WORDS[reason].format(pair_id=pair_id)


def word_revised(contract: Contract) -> str:
    """What tells the planner its ``revise_contract`` made ``contract``."""
    return (
        f"Revised the contract of pair {contract.pair_id} to version {contract.version}; each"
        " side is told the change on its next call to orbit."
    )


def find_side_end(chain: Sequence[TaskState], stop: SideStop) -> SideEnd:
    """How escalating a pair ended a served side's task, whose ``chain`` is it and each fix of
    it, as its giving up went: ``verifying`` if orbit still verifies the work of a task in
    ``chain``, whatever ``stop`` says, else ``given_up`` if a run or a waiting task was
    ``stopped``, else ``idle``."""
    if any(state.status == "verifying" for state in chain):
        return "verifying"
    return "given_up" if stop == "stopped" else "idle"


def word_fix_withheld(task_id: str, pair: TaskPair) -> str:
    """What tells a workspace that task ``task_id``, a side of the escalated ``pair`` or a fix
    of one, failed its verification and gets no fix, as one would run unpaired."""
    return (
        f"Task {task_id} failed its verification, but no fix of it is queued: pair {pair.id} is"
        " escalated, so a fix would run without its contract. Decide how to go on."
    )


def word_escalated(pair: TaskPair, ends: EscalationEnds) -> str:
    """What tells the planner its ``revise_contract`` escalated ``pair`` instead of applying,
    and how each side's task ended, as ``ends`` says."""
    start = (
        f"Pair {pair.id} is escalated: its contract changed too often, so this change wasn't"
        " applied."
    )
    if _is_both_given_up(ends):
        return (
            f"{start} Both sides' tasks are given up with their work kept, and the owner decides"
            " how to go on."
        )
    sides = "; ".join(
        f"{_name_side(name, ref)} {_SIDE_IS[end]}" for name, ref, end in _list_ends(pair, ends)
    )
    return f"{start} {sides[0].upper()}{sides[1:]}. The owner decides how to go on."


def word_escalation_notice(pair: TaskPair, ends: EscalationEnds) -> str:
    """What tells each workspace of ``pair`` that it's escalated, and how each side's task
    ended, as ``ends`` says, asking the owner to decide."""
    start = f"Pair {pair.id}'s contract changed too often, so the pair is escalated:"
    if _is_both_given_up(ends):
        provider, consumer = (_name_side(name, ref) for name, ref, _ in _list_ends(pair, ends))
        return (
            f"{start} {provider} and {consumer} were given up with their work kept. Decide how"
            " to go on."
        )
    sides = ", and ".join(
        f"{_name_side(name, ref)} {_SIDE_WAS[end]}" for name, ref, end in _list_ends(pair, ends)
    )
    return f"{start} {sides}. Decide how to go on."


def _is_both_given_up(ends: EscalationEnds) -> bool:
    """Whether ``ends`` has each side's task given up."""
    return ends.provider == ends.consumer == "given_up"


def _list_ends(pair: TaskPair, ends: EscalationEnds) -> tuple[tuple[str, TaskRef, SideEnd], ...]:
    """Each side of ``pair``, the provider first: its name, its task and how ``ends`` says it
    ended."""
    return (
        ("provider", pair.provider, ends.provider),
        ("consumer", pair.consumer, ends.consumer),
    )


def _name_side(name: str, ref: TaskRef) -> str:
    """The words naming the side ``name``'s task, ``ref``."""
    return f"the {name}'s task {ref.task_id} in workspace {ref.workspace_id!r}"


_WHY_NOT: dict[SideEnd, str] = {
    "given_up": "",
    "verifying": "orbit is verifying its work",
    "idle": "it had nothing running or waiting to run",
    "not_served": "its workspace isn't served with the pair's session open",
}
"""Why a side's task wasn't given up, by how it ended."""

_SIDE_IS: dict[SideEnd, str] = {
    end: "is given up with its work kept" if end == "given_up" else f"isn't given up, as {why}"
    for end, why in _WHY_NOT.items()
}
"""What the planner is told of a side's task, by how it ended."""

_SIDE_WAS: dict[SideEnd, str] = {
    end: "was given up with its work kept" if end == "given_up" else f"wasn't given up, as {why}"
    for end, why in _WHY_NOT.items()
}
"""What each workspace is told of a side's task, by how it ended."""


def word_contract_change(seen: Contract, latest: Contract) -> str | None:
    """The line telling a paired agent that knows its contract as ``seen`` that it's now
    ``latest``, with the diff between them; none unless ``latest`` is a later version."""
    if latest.version <= seen.version:
        return None
    return f"The contract changed to version {latest.version}:\n{diff_contracts(seen, latest)}"


def add_contract_change(text: str, change: str | None) -> str:
    """``text``, a tool's reply, ending with ``change``, the line :func:`word_contract_change`
    gives, after a blank line; as it is without one."""
    return text if change is None else f"{text}\n\n{change.rstrip()}"
