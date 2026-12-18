"""A ``propose_paired_task`` call's rules: its arguments read, the workspaces its contract
names resolved to ids, why a proposal is refused and how that's said, the pair it starts, how a
draft pair is accepted, given up or has its contract revised, what the planner is told of
it, and what a frontend is told when the pairs can't be read."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any, Final, Literal

from orbit.agent.domain.habitats import HabitatRecord, find_proven_slice
from orbit.agent.domain.pairs import Contract, ContractRefused, ContractTerms, TaskPair, TaskRef
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.suggestions import read_task_suggestion
from orbit.agent.domain.tool_arguments import read_object, read_string, read_words
from orbit.protocol import PairChanged
from orbit.protocol.pairs import PAIR_NOT_DRAFT, ContractEditRefusal

PairProvider = Literal["this", "other"]
"""Which side of a pair provides, and so lands first: the proposing planner's own, ``this``, or
the other workspace's, ``other``."""

THIS_SIDE: Final = "this"
OTHER_SIDE: Final = "other"
"""How a contract's services and steps may name the proposing planner's workspace and the other
one, beside their ids and paths."""

SideHabitat = Literal["off", "unproven", "proven"]
"""Where a workspace's habitat stands for a pair: habitats aren't enabled, it has no slice
proven yet, or it has one."""


def find_side_habitat(record: HabitatRecord | None) -> SideHabitat:
    """Where a workspace's habitat stands for a pair while habitats are enabled, with the
    ``record`` kept of it, none if none is detected yet: ``proven`` once it has a slice proven,
    as runs start from, while rebuilt or stale even; else ``unproven``."""
    return "unproven" if find_proven_slice(record) is None else "proven"


ProposalRefusal = Literal[
    "habitats_off", "not_served", "same_workspace", "no_open_session", "habitat_unproven"
]
"""Why a pair proposed is refused: habitats aren't enabled, the other workspace isn't served,
it's the proposing planner's own, it has no open session, or a side's habitat isn't proven."""

HABITATS_OFF: Final = "habitats_off"
NOT_SERVED: Final = "not_served"
SAME_WORKSPACE: Final = "same_workspace"
NO_OPEN_SESSION: Final = "no_open_session"
HABITAT_UNPROVEN: Final = "habitat_unproven"
"""The reasons a pair proposed is refused."""

_PROPOSAL_WORDS: dict[ProposalRefusal, str] = {
    HABITATS_OFF: "Paired tasks need habitats, and they aren't enabled on this orbit.",
    NOT_SERVED: "No workspace {workspace!r} is served by this orbit.",
    SAME_WORKSPACE: "{workspace!r} is your own workspace; pair with another one.",
    NO_OPEN_SESSION: "Workspace {workspace!r} has no open session to add its task to.",
    HABITAT_UNPROVEN: (
        "The habitat of workspace {workspace!r} isn't proven yet; both sides need a proven habitat."
    ),
}


PAIRS_UNAVAILABLE = "Paired tasks need orbit serve, which keeps them, serving both workspaces."
"""Why a pair is refused where no control plane keeps pairs."""


def word_proposal_refusal(reason: ProposalRefusal, workspace: str) -> str:
    """What tells the planner its pair was refused for ``reason``, naming the ``workspace`` at
    fault."""
    return _PROPOSAL_WORDS[reason].format(workspace=workspace)


def word_other_side_refusal(workspace: str, reason: str) -> str:
    """What tells whoever accepted a side of a pair that it's refused, as its other side, in
    ``workspace``, can't be accepted for ``reason``."""
    return f"The paired task in workspace {workspace!r} can't be accepted: {reason}"


@dataclass(frozen=True)
class ProposedSide:
    """A side's task as a pair's proposal gives it: its ``title``, on one line, and
    ``prompt``."""

    title: str
    prompt: str


@dataclass(frozen=True)
class PairProposal:
    """What a ``propose_paired_task`` call asks for: a pair with the workspace
    ``other_workspace``, by id or path, bound by the ``contract`` its arguments give, as they
    give it, the proposing planner's task ``this_task`` and the other side's ``other_task``,
    the side that provides being ``provider``."""

    other_workspace: str
    contract: Mapping[str, Any]
    this_task: ProposedSide
    other_task: ProposedSide
    provider: PairProvider


@dataclass(frozen=True)
class PairProposed:
    """The pair ``pair_id`` proposed: the proposing planner's draft ``this_task`` in its own
    workspace, and the draft ``other_task`` in the workspace ``other_workspace``."""

    pair_id: str
    this_task: str
    other_workspace: str
    other_task: str


def read_pair_proposal(arguments: Mapping[str, Any]) -> PairProposal | ArgumentsRefused:
    """The pair a ``propose_paired_task`` call's ``arguments`` ask for; or why it's refused:
    no other workspace, a contract or task that isn't an object, a task without a title, or a
    provider other than ``this`` or ``other``."""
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
    """The side ``arguments`` say provides, ``this`` unless they name one; none for any other
    name."""
    match read_string(arguments, "provider") or THIS_SIDE:
        case "this":
            return THIS_SIDE
        case "other":
            return OTHER_SIDE
        case _:
            return None


def _read_side(arguments: Mapping[str, Any], name: str) -> ProposedSide | ArgumentsRefused:
    """The task ``arguments`` give as ``name``; or why it's refused, naming it."""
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
    """``contract`` with the ``workspace`` of each of its services and steps given as one of
    ``aliases``' names, such as ``this``, ``other`` or a path, replaced by the id it names; any
    other value as it is."""
    return {
        **contract,
        **{
            part: [_name_workspace(item, aliases) for item in contract[part]]
            for part in ("services", "steps")
            if isinstance(contract.get(part), list | tuple)
        },
    }


def _name_workspace(item: object, aliases: Mapping[str, str]) -> object:
    """``item``, a service or step, its ``workspace`` replaced by the id ``aliases`` give it, if
    they give one."""
    if not isinstance(item, Mapping):
        return item
    workspace = item.get("workspace")
    if not isinstance(workspace, str) or workspace not in aliases:
        return item
    return {**item, "workspace": aliases[workspace]}


@dataclass(frozen=True)
class SideAddress:
    """How a pair's side may be named: its workspace's id, ``workspace_id``, and its ``path``,
    if it's given one."""

    workspace_id: str
    path: str | None


def alias_sides(owner: SideAddress, other: SideAddress, other_name: str) -> dict[str, str]:
    """The id of the workspace each name of a pair's sides names: each side's path, if it has
    one, and id, ``this`` for ``owner``, ``other`` for ``other``, and ``other_name``, as the
    proposal gave the other workspace, for ``other``."""
    return {
        **{side.path: side.workspace_id for side in (owner, other) if side.path},
        owner.workspace_id: owner.workspace_id,
        other.workspace_id: other.workspace_id,
        THIS_SIDE: owner.workspace_id,
        OTHER_SIDE: other.workspace_id,
        other_name: other.workspace_id,
    }


def start_pair(
    ids: tuple[str, str], owner: TaskRef, other: TaskRef, provider: PairProvider
) -> TaskPair:
    """The pair of the ids ``ids``, its own and its contract's, a draft owned by ``owner``'s
    workspace, between ``owner`` and ``other``, the side ``provider`` names providing."""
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
    """``pair`` working, as a draft accepted; none unless it's a draft."""
    return replace(pair, state="working") if pair.state == "draft" else None


def give_up_pair(pair: TaskPair) -> TaskPair | None:
    """``pair`` given up, as a draft removed; none unless it's a draft."""
    return replace(pair, state="given_up") if pair.state == "draft" else None


def write_first_contract(pair: TaskPair, terms: ContractTerms) -> Contract:
    """The first version of ``pair``'s contract, saying ``terms``."""
    return Contract(
        id=pair.contract_id,
        pair_id=pair.id,
        version=1,
        text=terms.text,
        files=terms.files,
        services=terms.services,
        steps=terms.steps,
    )


def revise_contract(
    pair: TaskPair, latest: Contract, terms: ContractTerms | ContractRefused
) -> Contract | ContractEditRefusal | ContractRefused:
    """The version of ``pair``'s contract after ``latest`` saying ``terms``; or why it's
    refused: ``pair`` is no longer a draft, or, if it is, ``terms`` were refused."""
    if pair.state != "draft":
        return PAIR_NOT_DRAFT
    if isinstance(terms, ContractRefused):
        return terms
    return replace(write_first_contract(pair, terms), version=latest.version + 1)


def find_other_side(pair: TaskPair, task: TaskRef) -> TaskRef:
    """The side of ``pair`` that isn't ``task``."""
    return pair.consumer if task == pair.provider else pair.provider


def describe_pair(pair: TaskPair, contract_version: int) -> PairChanged:
    """The event telling of ``pair`` as it now stands, its contract at ``contract_version``."""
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
    """What tells a frontend why a snapshot shows no pairs of tasks: they couldn't be read, for
    ``reason``."""
    return f"The pairs of tasks couldn't be read, so none are shown: {reason}"


def word_pair_proposed(proposed: PairProposed) -> str:
    """What tells the planner its pair was proposed: its id and both drafts."""
    return (
        f"Proposed pair {proposed.pair_id}: added draft task {proposed.this_task} here and draft"
        f" task {proposed.other_task} in workspace {proposed.other_workspace!r}; accepting or"
        " removing either does the same to both."
    )
