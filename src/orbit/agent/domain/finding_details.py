from collections.abc import Collection, Mapping
from dataclasses import dataclass
from posixpath import commonpath
from typing import Literal

from orbit.agent.domain.proofs import ProofKind, ProofRecordState
from orbit.agent.domain.reviews import ReviewGroup
from orbit.protocol import FindingProofState, FindingShown

FindingDetailKey = tuple[str, str, str]
"""A finding by its session, the lens review task that reported it and its id."""

HiddenVariantPresence = Literal["with_hidden_variant", "without_hidden_variant"]


@dataclass(frozen=True)
class FindingDetail:
    """The ``body`` and proof ``note``, none before proving decides it, of finding ``finding``
    that lens review task ``task_id`` reported in the review whose batch is ``review``, of the
    session ``session_id``."""

    session_id: str
    review: str
    task_id: str
    finding: str
    body: str
    note: str | None = None


@dataclass(frozen=True)
class KeptProof:
    """The newest proof of a finding as the store keeps it, read without its hidden variant's
    files: only whether it has one, ``hidden``."""

    kind: ProofKind
    files: Mapping[str, str]
    command: tuple[str, ...]
    output: str
    state: ProofRecordState
    hidden: HiddenVariantPresence = "without_hidden_variant"


@dataclass(frozen=True)
class KeptFinding:
    detail: FindingDetail
    proof: KeptProof | None = None


def find_detail_key(detail: FindingDetail) -> FindingDetailKey:
    return (detail.session_id, detail.task_id, detail.finding)


def list_finding_details(
    session_id: str, groups: Mapping[str, ReviewGroup]
) -> dict[FindingDetailKey, FindingDetail]:
    """The detail of each finding of ``groups``, by batch, that a lens review task reported."""
    details = (
        FindingDetail(
            session_id, batch, finding.reported_in, finding.id, finding.body, finding.proof_note
        )
        for batch, group in groups.items()
        for finding in group.findings
        if finding.reported_in is not None
    )
    return {find_detail_key(detail): detail for detail in details}


def list_pending_details(
    pending: Mapping[FindingDetailKey, FindingDetail],
    saved: Mapping[FindingDetailKey, FindingDetail],
    details: Mapping[FindingDetailKey, FindingDetail],
) -> dict[FindingDetailKey, FindingDetail]:
    """The details still to save: those of ``pending``, left from a save that failed, and of
    ``details``, which supersede them by key, that differ from what ``saved`` holds of them, or
    that it lacks."""
    candidates = {**pending, **details}
    return {key: detail for key, detail in candidates.items() if saved.get(key) != detail}


def find_proof_path(files: Collection[str]) -> str:
    """A proof's place in the spec folder: the folder its ``files`` share, or its one file."""
    return commonpath(sorted(files)) if files else ""


def show_kept_finding(kept: KeptFinding) -> FindingShown:
    detail, proof = kept.detail, kept.proof
    return FindingShown(
        task_id=detail.task_id,
        finding=detail.finding,
        body=detail.body,
        note=detail.note,
        proof=None if proof is None else _describe_proof(proof),
        hidden_variant=proof is not None and proof.hidden == "with_hidden_variant",
    )


def _describe_proof(proof: KeptProof) -> FindingProofState:
    return FindingProofState(
        kind=proof.kind,
        files=dict(proof.files),
        command=proof.command,
        output=proof.output,
        state=proof.state,
        path=find_proof_path(proof.files.keys()),
    )


def word_unknown_finding(task_id: str, finding: str) -> str:
    return f"No finding {finding} of task {task_id}."


def word_finding_unread(task_id: str, finding: str, error: str) -> str:
    return f"Orbit couldn't read finding {finding} of task {task_id}: {error}"
