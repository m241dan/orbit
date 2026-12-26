from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import TaskState

ProofKind = Literal["test", "rule"]
ProofRecordState = Literal["confirmed", "landed", "retired"]


@dataclass(frozen=True)
class Proof:
    session_id: str
    review: str
    finding: str
    commit: str
    kind: ProofKind
    files: Mapping[str, str]
    command: tuple[str, ...]
    place: str | None
    note: str
    output: str
    at: datetime
    state: ProofRecordState = "confirmed"
    task: str | None = None


@dataclass(frozen=True)
class ProofFiling:
    """The session ``session_id``'s ``findings`` of batch ``review``, filed to the task
    ``task``."""

    session_id: str
    review: str
    findings: tuple[str, ...]
    task: str


@dataclass(frozen=True)
class StoredProof:
    id: int
    proof: Proof


SPEC_FOLDER = "spec"
FALLBACK_SPEC_FOLDER = "orbit-spec"
SPEC_MARKER = "orbit.toml"
BUG_REGRESSION_FOLDER = "bug-regression"
LINT_FOLDER = "lint"
CARRIED_STATES: frozenset[ProofRecordState] = frozenset({"confirmed", "landed"})
CARRIED_PROOFS_HEADING = (
    "This task carries proofs that must pass before it lands; Orbit runs them and they're"
    " read-only:"
)


def find_spec_candidates(configured: str | None = None) -> tuple[str, ...]:
    return (SPEC_FOLDER, FALLBACK_SPEC_FOLDER) if configured is None else (configured,)


def find_spec_folder(tracked: Collection[str], configured: str | None = None) -> str:
    if configured is not None:
        return configured
    is_foreign = any(path.startswith(f"{SPEC_FOLDER}/") for path in tracked) and (
        f"{SPEC_FOLDER}/{SPEC_MARKER}" not in tracked
    )
    return FALLBACK_SPEC_FOLDER if is_foreign else SPEC_FOLDER


def find_kind_folder(spec_folder: str, kind: ProofKind) -> str:
    return f"{spec_folder}/{BUG_REGRESSION_FOLDER if kind == 'test' else LINT_FOLDER}"


def is_filed_proof(proof: Proof, filing: ProofFiling) -> bool:
    return (
        proof.session_id == filing.session_id
        and proof.review == filing.review
        and proof.finding in filing.findings
        and proof.state == "confirmed"
    )


def find_carrying_tasks(task_id: str, find: Callable[[str], TaskState | None]) -> tuple[str, ...]:
    return _follow_fixes(task_id, find, ())


def _follow_fixes(
    task_id: str | None, find: Callable[[str], TaskState | None], carrying: tuple[str, ...]
) -> tuple[str, ...]:
    if task_id is None or task_id in carrying:
        return carrying
    state = find(task_id)
    if state is None:
        return carrying
    return _follow_fixes(state.fixes, find, (*carrying, task_id))


def word_carried_proofs(proofs: Sequence[Proof]) -> str:
    return "\n".join([CARRIED_PROOFS_HEADING, *(_word_carried_proof(proof) for proof in proofs)])


def _word_carried_proof(proof: Proof) -> str:
    flagging = "" if proof.place is None else f", flagging {proof.place}"
    return (
        f"- {proof.finding} ({proof.kind}): {', '.join(proof.files)},"
        f" run with {' '.join(proof.command)}{flagging}"
    )


def build_proof_steps(proofs: Sequence[StoredProof]) -> tuple[VerificationStep, ...]:
    """A step per proof of ``proofs``, once each, running its command as stored: a rule's runs
    over the whole project."""
    unique = {stored.id: stored.proof for stored in proofs}
    return tuple(
        VerificationStep(name_proof_step(proof), proof.command) for proof in unique.values()
    )


def name_proof_step(proof: Proof) -> str:
    return f"Proof {proof.finding} of {proof.review}"
