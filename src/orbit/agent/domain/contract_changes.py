from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Final, Literal

from orbit.agent.domain.pair_proposals import (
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
    find_owner_side,
    is_escalated,
    is_spent,
    is_working,
    write_contract_version,
)
from orbit.agent.domain.peer_mail import Pairing
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.tool_arguments import read_text, read_words
from orbit.protocol import TaskState

CHANGE_REQUESTED = "Sent to the planner; carry on with what you can."

NO_CHANGE = "request_contract_change needs the change you ask for and the reason for it."

REQUEST_GONE = "Your task's pair no longer works, so the request wasn't sent."

NO_PAIR_ID = "revise_contract needs the id of the pair whose contract it changes."

ESCALATED_REASON = "The pair's contract changed too often; the owner decides how to go on."

SideEnd = Literal["given_up", "verifying", "idle", "not_served"]

SideStop = Literal["stopped", "nothing_stopped"]


@dataclass(frozen=True)
class EscalationEnds:
    provider: SideEnd
    consumer: SideEnd


RevisionRefusal = Literal["unknown_pair", "pair_not_live", "pair_escalated"]

UNKNOWN_PAIR: Final = "unknown_pair"
PAIR_NOT_LIVE: Final = "pair_not_live"
PAIR_ESCALATED: Final = "pair_escalated"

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

_CONTRACT_PARTS = ("text", "files", "services", "steps")


@dataclass(frozen=True)
class ChangeRequest:
    change: str
    reason: str


@dataclass(frozen=True)
class Revision:
    pair_id: str
    contract: Mapping[str, Any]


@dataclass(frozen=True)
class Revised:
    contract: Contract
    pair: TaskPair


@dataclass(frozen=True)
class Escalated:
    pair: TaskPair


def read_change_request(arguments: Mapping[str, Any]) -> ChangeRequest | ArgumentsRefused:
    change = read_text(arguments, "change").strip()
    reason = read_text(arguments, "reason").strip()
    if not change or not reason:
        return ArgumentsRefused(NO_CHANGE)
    return ChangeRequest(change, reason)


def check_requestable(pair: TaskPair | None) -> str | None:
    return None if is_working(pair) else REQUEST_GONE


def word_change_request(pairing: Pairing, request: ChangeRequest) -> str:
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
    pair = pairing.pair
    planner = TaskRef(pair.owner_workspace_id, "", "")
    text = cut_message(word_change_request(pairing, request))
    return PeerMessage(
        message_id, pair.id, pairing.task, planner, "contract_request", text, sent_at
    )


def read_revision(arguments: Mapping[str, Any]) -> Revision | ArgumentsRefused:
    pair_id = read_words(arguments, "pair_id")
    if not pair_id:
        return ArgumentsRefused(NO_PAIR_ID)
    contract = {part: arguments[part] for part in _CONTRACT_PARTS if part in arguments}
    return Revision(pair_id, contract)


def name_revision_workspaces(revision: Revision, pair: TaskPair) -> dict[str, Any]:
    owner = find_owner_side(pair)
    other = find_other_side(pair, owner)
    aliases = alias_sides(
        SideAddress(owner.workspace_id, None), SideAddress(other.workspace_id, None)
    )
    return name_contract_workspaces(revision.contract, aliases)


def check_revisable(pair: TaskPair | None, owner_workspace: str) -> RevisionRefusal | None:
    if pair is None or pair.owner_workspace_id != owner_workspace:
        return UNKNOWN_PAIR
    if is_escalated(pair):
        return PAIR_ESCALATED
    return None if pair.state in _LIVE else PAIR_NOT_LIVE


def revise_working_contract(
    pair: TaskPair, latest: Contract, terms: ContractTerms | ContractRefused, limit: int
) -> Revised | Escalated | ContractRefused:
    if is_spent(pair, limit):
        return Escalated(replace(pair, state="escalated"))
    if isinstance(terms, ContractRefused):
        return terms
    contract = write_contract_version(pair, latest.version + 1, terms)
    return Revised(contract, replace(pair, revisions_used=pair.revisions_used + 1))


def word_revision_refusal(reason: RevisionRefusal, pair_id: str) -> str:
    return _REVISION_WORDS[reason].format(pair_id=pair_id)


def word_revised(contract: Contract) -> str:
    return (
        f"Revised the contract of pair {contract.pair_id} to version {contract.version}; each"
        " side is told the change on its next call to orbit."
    )


def find_side_end(chain: Sequence[TaskState], stop: SideStop) -> SideEnd:
    if any(state.status == "verifying" for state in chain):
        return "verifying"
    return "given_up" if stop == "stopped" else "idle"


def word_fix_withheld(task_id: str, pair: TaskPair) -> str:
    return (
        f"Task {task_id} failed its verification, but no fix of it is queued: pair {pair.id} is"
        " escalated, so a fix would run without its contract. Decide how to go on."
    )


def word_escalated(pair: TaskPair, ends: EscalationEnds) -> str:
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
    return ends.provider == ends.consumer == "given_up"


def _list_ends(pair: TaskPair, ends: EscalationEnds) -> tuple[tuple[str, TaskRef, SideEnd], ...]:
    return (
        ("provider", pair.provider, ends.provider),
        ("consumer", pair.consumer, ends.consumer),
    )


def _name_side(name: str, ref: TaskRef) -> str:
    return f"the {name}'s task {ref.task_id} in workspace {ref.workspace_id!r}"


_WHY_NOT: dict[SideEnd, str] = {
    "given_up": "",
    "verifying": "orbit is verifying its work",
    "idle": "it had nothing running or waiting to run",
    "not_served": "its workspace isn't served with the pair's session open",
}

_SIDE_IS: dict[SideEnd, str] = {
    end: "is given up with its work kept" if end == "given_up" else f"isn't given up, as {why}"
    for end, why in _WHY_NOT.items()
}

_SIDE_WAS: dict[SideEnd, str] = {
    end: "was given up with its work kept" if end == "given_up" else f"wasn't given up, as {why}"
    for end, why in _WHY_NOT.items()
}


def word_contract_change(seen: Contract, latest: Contract) -> str | None:
    if latest.version <= seen.version:
        return None
    return f"The contract changed to version {latest.version}:\n{diff_contracts(seen, latest)}"


def add_contract_change(text: str, change: str | None) -> str:
    return text if change is None else f"{text}\n\n{change.rstrip()}"
