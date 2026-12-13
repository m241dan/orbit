"""The habitat builder's proposals: a propose_habitat call's arguments read into a proposal, or
refused naming the argument at fault."""

from typing import Any

import pytest

from orbit.agent.domain.habitat_proposals import (
    NOTES_LIMIT,
    HabitatProposal,
    ProposalRefused,
    read_habitat_proposal,
)
from orbit.agent.domain.verification import VerificationStep

VALID: dict[str, Any] = {
    "dockerfile_path": "docker/dev.Dockerfile",
    "target": "dev",
    "verify": [{"name": "Tests", "command": ["uv", "run", "pytest"]}],
    "allowed_hosts": ["pypi.internal.example"],
    "notes": "  Adds uv.\n",
}


def test_valid_arguments_read_as_a_proposal_with_its_notes_stripped() -> None:
    assert read_habitat_proposal(VALID) == HabitatProposal(
        dockerfile_path="docker/dev.Dockerfile",
        target="dev",
        verify=(VerificationStep("Tests", ("uv", "run", "pytest")),),
        allowed_hosts=("pypi.internal.example",),
        notes="Adds uv.",
    )


def test_only_the_dockerfile_path_is_needed() -> None:
    assert read_habitat_proposal({"dockerfile_path": "Containerfile"}) == HabitatProposal(
        "Containerfile", None, (), (), ""
    )


@pytest.mark.parametrize(
    ("change", "argument", "reason"),
    [
        (
            {"dockerfile_path": "../x"},
            "dockerfile_path",
            "dockerfile_path: Value error, '../x' isn't a relative path inside the project",
        ),
        (
            {"dockerfile_path": "/x"},
            "dockerfile_path",
            "dockerfile_path: Value error, '/x' isn't a relative path inside the project",
        ),
        (
            {"dockerfile_path": ""},
            "dockerfile_path",
            "dockerfile_path: Value error, '' isn't a relative path inside the project",
        ),
        ({"target": ""}, "target", "target: String should have at least 1 character"),
        (
            {"allowed_hosts": ["https://x"]},
            "allowed_hosts",
            "allowed_hosts: Value error, 'https://x' isn't a host name, without a scheme, port"
            " or path",
        ),
        (
            {"verify": [{"name": "Tests", "command": []}]},
            "verify",
            "verify: Value error, step 1 has no command",
        ),
        (
            {"verify": [{"name": "Tests", "command": [" "]}]},
            "verify",
            "verify: Value error, step 1 has no program",
        ),
        (
            {"verify": [{"name": "A", "command": ["a"]}, {"name": "A", "command": ["b"]}]},
            "verify",
            "verify: Value error, step 2 has the same name as step 1",
        ),
        ({"verify": [{"name": "Tests"}]}, "verify", "verify.1.command: Field required"),
        ({"notes": 3}, "notes", "notes: Input should be a valid string"),
    ],
)
def test_bad_arguments_are_refused_naming_the_argument(
    change: dict[str, Any], argument: str, reason: str
) -> None:
    assert read_habitat_proposal(VALID | change) == ProposalRefused(argument, reason)


def test_a_call_without_a_dockerfile_path_is_refused_naming_it() -> None:
    assert read_habitat_proposal({}) == ProposalRefused(
        "dockerfile_path", "dockerfile_path: Field required"
    )


def test_an_unknown_argument_is_refused_naming_it() -> None:
    refused = read_habitat_proposal(VALID | {"stage": "dev"})
    assert refused == ProposalRefused("stage", "stage: Extra inputs are not permitted")


def test_long_notes_are_cut_to_the_limit() -> None:
    proposal = read_habitat_proposal(VALID | {"notes": "x" * (NOTES_LIMIT + 10)})
    assert isinstance(proposal, HabitatProposal)
    assert len(proposal.notes) == NOTES_LIMIT
    assert proposal.notes.endswith("[… cut]")


def test_notes_within_the_limit_stay_whole() -> None:
    proposal = read_habitat_proposal(VALID | {"notes": "x" * NOTES_LIMIT})
    assert isinstance(proposal, HabitatProposal)
    assert proposal.notes == "x" * NOTES_LIMIT
