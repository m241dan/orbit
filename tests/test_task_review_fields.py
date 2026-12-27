from datetime import UTC, datetime
from typing import get_args

import pytest
from pydantic import ValidationError

from orbit.agent.domain.reviews import FindingOutcome, ProofState
from orbit.protocol import (
    DISMISSED_OUTCOME,
    FILED_OUTCOME,
    FIXED_OUTCOME,
    GIVEN_UP_OUTCOME,
    MERGED_OUTCOME,
    NOT_APPLICABLE_PROOF,
    PENDING_PROOF,
    PROOF_STATES,
    PROVEN_PROOF,
    REOPENED_OUTCOME,
    UNANSWERED_OUTCOME,
    UNDECIDED_OUTCOME,
    UNPROVEN_PROOF,
    VERIFIED_OUTCOME,
    EventEnvelope,
    FindingState,
    TaskChanged,
    TaskSpec,
    TaskState,
    decode_event,
    encode,
)

STARTED = datetime(2026, 12, 9, 9, 0, tzinfo=UTC)

REVIEWED = TaskState(
    id="7",
    task=TaskSpec(prompt="Review the parser", role="bugs-reviewer"),
    status="completed",
    reviewed=("3", "4"),
    findings=(
        FindingState(
            id="f1",
            title="Fix the crash",
            lens="bugs-reviewer",
            blocking=True,
            outcome=FILED_OUTCOME,
            task="8",
        ),
        FindingState(
            id="f2",
            title="Rename it",
            lens="bugs-reviewer",
            outcome=DISMISSED_OUTCOME,
            reason="Not worth it",
        ),
    ),
    commit="1a2b3c4d",
    started_at=STARTED,
    ended_at=datetime(2026, 12, 9, 9, 10, tzinfo=UTC),
    verify_started_at=datetime(2026, 12, 9, 9, 5, tzinfo=UTC),
    verify_ended_at=datetime(2026, 12, 9, 9, 8, tzinfo=UTC),
)


def test_a_task_without_the_new_fields_has_no_reviews_findings_commit_or_times() -> None:
    state = TaskState.model_validate({"id": "1", "task": {"prompt": "x"}}, context={"wire": True})

    assert (state.reviewed, state.findings, state.commit) == ((), (), None)
    assert (state.started_at, state.ended_at) == (None, None)
    assert (state.verify_started_at, state.verify_ended_at) == (None, None)


def test_a_task_with_every_new_field_round_trips_through_the_wire() -> None:
    envelope = EventEnvelope(seq=1, payload=TaskChanged(task=REVIEWED))

    assert decode_event(encode(envelope)) == envelope


def test_a_finding_defaults_to_normal_undecided_and_unfiled() -> None:
    finding = FindingState(id="f1", title="Fix it", lens="tests-reviewer")

    assert (finding.blocking, finding.outcome) == (False, UNDECIDED_OUTCOME)
    assert (finding.task, finding.reason) == (None, None)


def test_a_finding_with_an_outcome_orbit_doesnt_know_decodes() -> None:
    data = {"id": "f1", "title": "Fix it", "lens": "tests-reviewer", "outcome": "proven"}

    assert FindingState.model_validate(data, context={"wire": True}).outcome == "proven"


def test_a_finding_from_a_newer_peer_drops_fields_it_doesnt_know_on_the_wire() -> None:
    data = {"id": "f1", "title": "Fix it", "lens": "tests-reviewer", "weight": 3}

    assert FindingState.model_validate(data, context={"wire": True}).id == "f1"


def test_a_finding_in_process_refuses_fields_it_doesnt_declare() -> None:
    with pytest.raises(ValidationError):
        FindingState.model_validate({"id": "f1", "title": "x", "lens": "y", "weight": 3})


def test_the_domains_finding_outcomes_are_the_protocols_known_ones() -> None:
    known = (
        UNDECIDED_OUTCOME,
        FILED_OUTCOME,
        MERGED_OUTCOME,
        DISMISSED_OUTCOME,
        UNANSWERED_OUTCOME,
        FIXED_OUTCOME,
        GIVEN_UP_OUTCOME,
        VERIFIED_OUTCOME,
        REOPENED_OUTCOME,
    )

    assert get_args(FindingOutcome) == known


def test_the_domains_proof_states_are_the_protocols_known_ones() -> None:
    known = (NOT_APPLICABLE_PROOF, PENDING_PROOF, PROVEN_PROOF, UNPROVEN_PROOF)

    assert get_args(ProofState) == known == PROOF_STATES
