"""The rules of a ``propose_paired_task`` call: its arguments read or refused, the workspaces its
contract names resolved, where a side's habitat stands, the pair it starts, and how its outcome
and refusals are said."""

from typing import Any

import pytest

from orbit.agent.domain.pair_proposals import (
    HABITAT_UNPROVEN,
    PairProposal,
    PairProposed,
    ProposedSide,
    describe_pair,
    find_other_side,
    find_side_habitat,
    name_contract_workspaces,
    read_pair_proposal,
    start_pair,
    word_pair_proposed,
    word_proposal_refusal,
)
from orbit.agent.domain.pairs import TaskRef
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.tool_arguments import read_object
from orbit.protocol import PairChanged
from tests.pair_fakes import habitat_of

API = TaskRef("api", "s1", "3")
CLIENT = TaskRef("client", "s1", "1")
ARGUMENTS: dict[str, Any] = {
    "other_workspace": " client ",
    "contract": {"text": "GET /items."},
    "this_task": {"title": "Serve", "prompt": "Add it."},
    "other_task": {"title": "Call", "prompt": ""},
}


def test_a_proposal_reads_the_other_workspace_contract_both_tasks_and_provides_here() -> None:
    assert read_pair_proposal(ARGUMENTS) == PairProposal(
        "client",
        {"text": "GET /items."},
        ProposedSide("Serve", "Add it."),
        ProposedSide("Call", ""),
        "this",
    )


def test_a_proposal_may_have_the_other_side_provide() -> None:
    proposal = read_pair_proposal({**ARGUMENTS, "provider": "other"})
    assert isinstance(proposal, PairProposal)
    assert proposal.provider == "other"


@pytest.mark.parametrize(
    ("changes", "refusal"),
    [
        ({"other_workspace": " "}, "A pair needs the other workspace, by id or path."),
        ({"contract": "GET /items."}, "A pair needs a contract: an object with its text."),
        ({"provider": "both"}, "provider is 'this' or 'other'."),
        ({"this_task": "Serve"}, "this_task needs a title and a prompt."),
        ({"this_task": {"prompt": "Add it."}}, "this_task: A task needs a title."),
        ({"other_task": None}, "other_task needs a title and a prompt."),
    ],
)
def test_a_proposal_is_refused_naming_what_is_wrong(changes: dict[str, Any], refusal: str) -> None:
    assert read_pair_proposal({**ARGUMENTS, **changes}) == ArgumentsRefused(refusal)


def test_an_object_argument_is_read_and_anything_else_is_none() -> None:
    assert read_object({"contract": {"text": "x"}}, "contract") == {"text": "x"}
    assert read_object({"contract": ["x"]}, "contract") is None
    assert read_object({}, "contract") is None


def test_the_workspaces_a_contract_names_become_ids_and_the_rest_stay() -> None:
    contract = {
        "text": "GET /items.",
        "services": [{"workspace": "this", "port": 8000}, "odd", {"workspace": 7}],
        "steps": ({"workspace": "/src/client"}, {"workspace": "third"}),
    }
    aliases = {"this": "api", "/src/client": "client"}

    assert name_contract_workspaces(contract, aliases) == {
        "text": "GET /items.",
        "services": [{"workspace": "api", "port": 8000}, "odd", {"workspace": 7}],
        "steps": [{"workspace": "client"}, {"workspace": "third"}],
    }


def test_a_contract_without_services_or_steps_as_lists_is_left_as_it_is() -> None:
    contract = {"text": "GET /items.", "services": "none"}
    assert name_contract_workspaces(contract, {"this": "api"}) == contract


def test_a_habitat_with_a_proven_slice_is_proven_and_any_other_is_not() -> None:
    assert find_side_habitat(habitat_of("api")) == "proven"
    assert find_side_habitat(habitat_of("api", proven=False)) == "unproven"
    assert find_side_habitat(None) == "unproven"


def test_a_pair_started_is_a_draft_with_its_provider_as_proposed() -> None:
    here = start_pair(("p1", "c1"), API, CLIENT, "this")
    there = start_pair(("p1", "c1"), API, CLIENT, "other")

    assert (here.id, here.contract_id, here.owner_workspace_id) == ("p1", "c1", "api")
    assert (here.state, here.messages_used, here.revisions_used) == ("draft", 0, 0)
    assert (here.provider, here.consumer) == (API, CLIENT)
    assert (there.provider, there.consumer, there.owner_workspace_id) == (CLIENT, API, "api")


def test_the_other_side_of_a_pair_is_the_side_not_given() -> None:
    pair = start_pair(("p1", "c1"), API, CLIENT, "this")
    assert find_other_side(pair, API) == CLIENT
    assert find_other_side(pair, CLIENT) == API


def test_a_pair_is_described_as_it_stands_at_its_contracts_version() -> None:
    pair = start_pair(("p1", "c1"), API, CLIENT, "other")
    assert describe_pair(pair, 2) == PairChanged(
        pair_id="p1",
        state="draft",
        provider_task="1",
        provider_workspace="client",
        consumer_task="3",
        consumer_workspace="api",
        contract_version=2,
    )


def test_the_planner_is_told_the_pair_and_both_drafts() -> None:
    assert word_pair_proposed(PairProposed("p1", "3", "client", "1")) == (
        "Proposed pair p1: added draft task 3 here and draft task 1 in workspace 'client';"
        " accepting or removing either does the same to both."
    )


def test_a_refusal_names_the_workspace_at_fault() -> None:
    assert word_proposal_refusal(HABITAT_UNPROVEN, "client") == (
        "The habitat of workspace 'client' isn't proven yet; both sides need a proven habitat."
    )
