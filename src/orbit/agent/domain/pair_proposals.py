from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any, Final, Literal

from orbit.agent.domain.habitats import HabitatRecord, find_proven_slice
from orbit.agent.domain.pairs import (
    Contract,
    ContractRefused,
    ContractTerms,
    TaskPair,
    TaskRef,
    write_contract_version,
)
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.suggestions import read_task_suggestion
from orbit.agent.domain.tool_arguments import read_object, read_string, read_words
from orbit.protocol import PairChanged
from orbit.protocol.pairs import PAIR_NOT_DRAFT, ContractEditRefusal

PairProvider = Literal["this", "other"]

THIS_SIDE: Final = "this"
OTHER_SIDE: Final = "other"

SideHabitat = Literal["unproven", "proven"]


def find_side_habitat(record: HabitatRecord | None) -> SideHabitat:
    return "unproven" if find_proven_slice(record) is None else "proven"


ProposalRefusal = Literal["not_served", "same_workspace", "no_open_session", "habitat_unproven"]

NOT_SERVED: Final = "not_served"
SAME_WORKSPACE: Final = "same_workspace"
NO_OPEN_SESSION: Final = "no_open_session"
HABITAT_UNPROVEN: Final = "habitat_unproven"

_PROPOSAL_WORDS: dict[ProposalRefusal, str] = {
    NOT_SERVED: "No workspace {workspace!r} is served by this orbit.",
    SAME_WORKSPACE: "{workspace!r} is your own workspace; pair with another one.",
    NO_OPEN_SESSION: "Workspace {workspace!r} has no open session to add its task to.",
    HABITAT_UNPROVEN: (
        "The habitat of workspace {workspace!r} isn't proven yet; both sides need a proven habitat."
    ),
}


PAIRS_UNAVAILABLE = "Paired tasks need orbit serve, which keeps them, serving both workspaces."


def word_proposal_refusal(reason: ProposalRefusal, workspace: str) -> str:
    return _PROPOSAL_WORDS[reason].format(workspace=workspace)


def word_other_side_refusal(workspace: str, reason: str) -> str:
    return f"The paired task in workspace {workspace!r} can't be accepted: {reason}"


@dataclass(frozen=True)
class ProposedSide:
    title: str
    prompt: str


@dataclass(frozen=True)
class PairProposal:
    other_workspace: str
    contract: Mapping[str, Any]
    this_task: ProposedSide
    other_task: ProposedSide
    provider: PairProvider


@dataclass(frozen=True)
class PairProposed:
    pair_id: str
    this_task: str
    other_workspace: str
    other_task: str


def read_pair_proposal(arguments: Mapping[str, Any]) -> PairProposal | ArgumentsRefused:
    other = read_words(arguments, "other_workspace")
    contract = read_object(arguments, "contract")
    provider = _read_provider(arguments)
    if not other:
        return ArgumentsRefused("A pair needs the other workspace, by id or path.")
    if contract is None:
        return ArgumentsRefused("A pair needs a contract: an object with its text.")
    if provider is None:
        return ArgumentsRefused(f"provider is {THIS_SIDE!r} or {OTHER_SIDE!r}.")
    this_task = _read_side(arguments, "this_task")
    other_task = _read_side(arguments, "other_task")
    if isinstance(this_task, ArgumentsRefused):
        return this_task
    if isinstance(other_task, ArgumentsRefused):
        return other_task
    return PairProposal(other, contract, this_task, other_task, provider)


def _read_provider(arguments: Mapping[str, Any]) -> PairProvider | None:
    match read_string(arguments, "provider") or THIS_SIDE:
        case "this":
            return THIS_SIDE
        case "other":
            return OTHER_SIDE
        case _:
            return None


def _read_side(arguments: Mapping[str, Any], name: str) -> ProposedSide | ArgumentsRefused:
    given = read_object(arguments, name)
    if given is None:
        return ArgumentsRefused(f"{name} needs a title and a prompt.")
    suggestion = read_task_suggestion(given)
    if isinstance(suggestion, ArgumentsRefused):
        return ArgumentsRefused(f"{name}: {suggestion.text}")
    return ProposedSide(*suggestion)


def name_contract_workspaces(
    contract: Mapping[str, Any], aliases: Mapping[str, str]
) -> dict[str, Any]:
    return {
        **contract,
        **{
            part: [_name_workspace(item, aliases) for item in contract[part]]
            for part in ("services", "steps")
            if isinstance(contract.get(part), list | tuple)
        },
    }


def _name_workspace(item: object, aliases: Mapping[str, str]) -> object:
    if not isinstance(item, Mapping):
        return item
    workspace = item.get("workspace")
    if not isinstance(workspace, str) or workspace not in aliases:
        return item
    return {**item, "workspace": aliases[workspace]}


@dataclass(frozen=True)
class SideAddress:
    workspace_id: str
    path: str | None


def alias_sides(
    owner: SideAddress, other: SideAddress, other_name: str | None = None
) -> dict[str, str]:
    return {
        **{side.path: side.workspace_id for side in (owner, other) if side.path},
        owner.workspace_id: owner.workspace_id,
        other.workspace_id: other.workspace_id,
        THIS_SIDE: owner.workspace_id,
        OTHER_SIDE: other.workspace_id,
        **({other_name: other.workspace_id} if other_name is not None else {}),
    }


def start_pair(
    ids: tuple[str, str], owner: TaskRef, other: TaskRef, provider: PairProvider
) -> TaskPair:
    pair_id, contract_id = ids
    provider_task, consumer_task = (owner, other) if provider == THIS_SIDE else (other, owner)
    return TaskPair(
        id=pair_id,
        owner_workspace_id=owner.workspace_id,
        provider=provider_task,
        consumer=consumer_task,
        contract_id=contract_id,
        state="draft",
        messages_used=0,
        revisions_used=0,
    )


def accept_pair(pair: TaskPair) -> TaskPair | None:
    return replace(pair, state="working") if pair.state == "draft" else None


def give_up_pair(pair: TaskPair) -> TaskPair | None:
    return replace(pair, state="given_up") if pair.state == "draft" else None


def write_first_contract(pair: TaskPair, terms: ContractTerms) -> Contract:
    return write_contract_version(pair, 1, terms)


def revise_contract(
    pair: TaskPair, latest: Contract, terms: ContractTerms | ContractRefused
) -> Contract | ContractEditRefusal | ContractRefused:
    if pair.state != "draft":
        return PAIR_NOT_DRAFT
    if isinstance(terms, ContractRefused):
        return terms
    return write_contract_version(pair, latest.version + 1, terms)


def describe_pair(pair: TaskPair, contract_version: int) -> PairChanged:
    return PairChanged(
        pair_id=pair.id,
        state=pair.state,
        provider_task=pair.provider.task_id,
        provider_workspace=pair.provider.workspace_id,
        consumer_task=pair.consumer.task_id,
        consumer_workspace=pair.consumer.workspace_id,
        contract_version=contract_version,
        messages_used=pair.messages_used,
        revisions_used=pair.revisions_used,
    )


def word_unread_pairs(reason: str) -> str:
    return f"The pairs of tasks couldn't be read, so none are shown: {reason}"


def word_pair_proposed(proposed: PairProposed) -> str:
    return (
        f"Proposed pair {proposed.pair_id}: added draft task {proposed.this_task} here and draft"
        f" task {proposed.other_task} in workspace {proposed.other_workspace!r}; accepting or"
        " removing either does the same to both."
    )
