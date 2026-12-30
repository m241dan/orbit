from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, assert_never

from orbit.agent.domain.verification import (
    StepFailed,
    StepKilled,
    StepOutcome,
    StepPassed,
    StepVerdict,
    Verdicts,
    VerificationStep,
)
from orbit.protocol import TaskState
from orbit.wording import shorten_commit

ProofKind = Literal["test", "rule"]
ProofRecordState = Literal["confirmed", "landed", "retired"]


@dataclass(frozen=True)
class Proof:
    session_id: str
    batch: str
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
    folder_command: tuple[str, ...] | None = None
    hidden: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ProofFiling:
    """The session ``session_id``'s ``findings`` of batch ``batch``, filed to the task
    ``task``."""

    session_id: str
    batch: str
    findings: tuple[str, ...]
    task: str


@dataclass(frozen=True)
class StoredProof:
    id: int
    proof: Proof


@dataclass(frozen=True)
class OfferedCommand:
    """The folder command a stored proof ``id`` of ``kind`` offers its subfolder, if any, with
    the proof's ``state``: all a spec marker's commands are found from."""

    id: int
    kind: ProofKind
    state: ProofRecordState
    folder_command: tuple[str, ...] | None


FindingKey = tuple[str, str]
"""A finding by its batch and its id."""


SPEC_FOLDER = "spec"
FALLBACK_SPEC_FOLDER = "orbit-spec"
SPEC_MARKER = "orbit.toml"
BUG_REGRESSION_FOLDER = "bug-regression"
LINT_FOLDER = "lint"
CARRIED_STATES: frozenset[ProofRecordState] = frozenset({"confirmed", "landed"})
ALREADY_FIXED = "Already fixed: its proofs pass at the base."
MAX_LANDED_SUBJECTS = 20
CARRIED_PROOFS_HEADING = (
    "This task carries proofs that must pass before it lands; Orbit runs them and they're"
    " read-only:"
)


def list_offered_commands(proofs: Sequence[StoredProof]) -> tuple[OfferedCommand, ...]:
    return tuple(
        OfferedCommand(
            stored.id, stored.proof.kind, stored.proof.state, stored.proof.folder_command
        )
        for stored in proofs
    )


def find_finding_key(proof: Proof) -> FindingKey:
    return (proof.batch, proof.finding)


def list_spec_candidates(configured: str | None = None) -> tuple[str, ...]:
    return (SPEC_FOLDER, FALLBACK_SPEC_FOLDER) if configured is None else (configured,)


def is_spec_path(path: str, folder: str) -> bool:
    return path.startswith(f"{folder}/")


def find_spec_folder(tracked: Collection[str], configured: str | None = None) -> str:
    if configured is not None:
        return configured
    is_foreign = any(is_spec_path(path, SPEC_FOLDER) for path in tracked) and (
        find_marker_path(SPEC_FOLDER) not in tracked
    )
    return FALLBACK_SPEC_FOLDER if is_foreign else SPEC_FOLDER


def find_kind_subfolder(kind: ProofKind) -> str:
    return BUG_REGRESSION_FOLDER if kind == "test" else LINT_FOLDER


def build_kind_folder(spec_folder: str, kind: ProofKind) -> str:
    return f"{spec_folder}/{find_kind_subfolder(kind)}"


def find_marker_path(spec_folder: str) -> str:
    return f"{spec_folder}/{SPEC_MARKER}"


def is_filed_proof(proof: Proof, filing: ProofFiling) -> bool:
    return (
        proof.session_id == filing.session_id
        and proof.batch == filing.batch
        and proof.finding in filing.findings
        and proof.state == "confirmed"
    )


def has_landed_work(state: TaskState) -> bool:
    return state.status == "completed" and (
        state.commit is not None or state.reason == ALREADY_FIXED or state.landed_fix is not None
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
    over the whole project; a proof with a hidden variant is followed by its variant's step,
    running the same command."""
    unique = {stored.id: stored.proof for stored in proofs}
    return tuple(step for proof in unique.values() for step in _build_steps_of(proof))


def _build_steps_of(proof: Proof) -> tuple[VerificationStep, ...]:
    own = VerificationStep(name_proof_step(proof), proof.command)
    if not proof.hidden:
        return (own,)
    return own, VerificationStep(name_hidden_step(proof.finding), proof.command)


def name_proof_step(proof: Proof) -> str:
    return f"Proof {proof.finding} of {proof.batch}"


def name_hidden_step(finding: str) -> str:
    return f"Hidden variant of {finding}"


@dataclass(frozen=True)
class ProofsUnread:
    reason: str


@dataclass(frozen=True)
class HiddenVariant:
    """The hidden variant of ``finding``'s proof: its ``files``, each by its path from the
    project's top level, which lie in the spec ``folder`` in place of the proof's own,
    ``replaced``."""

    finding: str
    folder: str
    files: Mapping[str, str]
    replaced: tuple[str, ...] = ()


def list_hidden_variants(proofs: Sequence[StoredProof]) -> dict[str, HiddenVariant]:
    """The hidden variant of each of ``proofs`` that has one, by the name of the step running
    it."""
    return {
        name_hidden_step(stored.proof.finding): find_hidden_variant(stored.proof)
        for stored in proofs
        if stored.proof.hidden
    }


def find_hidden_variant(proof: Proof) -> HiddenVariant:
    folder = next(iter(proof.hidden)).split("/", 1)[0]
    return HiddenVariant(proof.finding, folder, proof.hidden, tuple(proof.files))


def word_hidden_failure(finding: str) -> str:
    return (
        f"A hidden variant of {finding}'s proof fails: your fix may only handle the proof's own"
        " case."
    )


def word_hidden_unprepared(finding: str) -> str:
    return f"Orbit couldn't prepare the hidden variant of {finding}'s proof to run."


def hide_variant_outcome(outcome: StepOutcome, finding: str) -> StepOutcome:
    """``outcome``, of the run of ``finding``'s hidden variant, with nothing of the variant's
    output: a pass passes, a run that failed says only that the variant fails, a kill is a kill,
    and a run that couldn't start keeps the runtime's reason, which names no file of it."""
    match classify_proof_step(outcome):
        case ProofStepPassed():
            return StepPassed("")
        case ProofStepFailed(status=status):
            return StepFailed(word_hidden_failure(finding), status)
        case ProofStepKilled():
            return StepKilled("")
        case ProofStepUnstarted():
            return outcome
        case unexpected:
            assert_never(unexpected)


@dataclass(frozen=True)
class ProofsPassed:
    pass


@dataclass(frozen=True)
class ProofFailed:
    step: str


@dataclass(frozen=True)
class ProofUnstarted:
    """The proof run as the step ``step`` couldn't start, for ``reason``: no habitat to run it in,
    or a container that wouldn't start."""

    step: str
    reason: str


ProofPrerun = ProofsPassed | ProofFailed | ProofUnstarted


@dataclass(frozen=True)
class ProofStepPassed:
    pass


@dataclass(frozen=True)
class ProofStepFailed:
    status: int


@dataclass(frozen=True)
class ProofStepKilled:
    pass


@dataclass(frozen=True)
class ProofStepUnstarted:
    pass


ProofStepResult = ProofStepPassed | ProofStepFailed | ProofStepKilled | ProofStepUnstarted


def classify_proof_step(outcome: StepOutcome) -> ProofStepResult:
    match outcome:
        case StepPassed():
            return ProofStepPassed()
        case StepFailed(exit_status=status):
            return ProofStepUnstarted() if status is None else ProofStepFailed(status)
        case StepKilled():
            return ProofStepKilled()
        case unexpected:
            assert_never(unexpected)


def classify_step(outcome: StepOutcome) -> StepVerdict:
    match classify_proof_step(outcome):
        case ProofStepPassed():
            return "passed"
        case ProofStepFailed():
            return "failed"
        case ProofStepKilled():
            return "killed"
        case ProofStepUnstarted():
            return "unstarted"
        case unexpected:
            assert_never(unexpected)


def judge_steps(steps: Sequence[VerificationStep], outcomes: Sequence[StepOutcome]) -> Verdicts:
    """How each of ``steps`` came out, by its name, paired in order with ``outcomes``; a step
    past the last outcome has none."""
    return tuple(
        (step.name, classify_step(outcome)) for step, outcome in zip(steps, outcomes, strict=False)
    )


def classify_prerun(runs: Sequence[tuple[VerificationStep, StepOutcome]]) -> ProofPrerun:
    verdicts = (_judge_prerun_step(step, outcome) for step, outcome in runs)
    return next((v for v in verdicts if not isinstance(v, ProofsPassed)), ProofsPassed())


def _judge_prerun_step(step: VerificationStep, outcome: StepOutcome) -> ProofPrerun:
    match classify_proof_step(outcome):
        case ProofStepPassed():
            return ProofsPassed()
        case ProofStepFailed() | ProofStepKilled():
            return ProofFailed(step.name)
        case ProofStepUnstarted():
            return ProofUnstarted(step.name, outcome.output)
        case unexpected:
            assert_never(unexpected)


RunKind = Literal["fresh", "keeping"]
RoleVerification = Literal["verified", "unverified"]


@dataclass(frozen=True)
class ProofsFirst:
    proofs: tuple[StoredProof, ...]


@dataclass(frozen=True)
class CoderFirst:
    pass


RunStart = ProofsFirst | CoderFirst


def choose_run_start(
    kind: RunKind, verification: RoleVerification, proofs: tuple[StoredProof, ...]
) -> RunStart:
    """Whether a run tries its ``proofs`` before its coder: only a fresh run of a verified role
    that carries proofs does, so a run keeping earlier work never closes without it."""
    if kind == "fresh" and verification == "verified" and proofs:
        return ProofsFirst(proofs)
    return CoderFirst()


def find_earliest_commit(proofs: Sequence[StoredProof]) -> str:
    return min(proofs, key=lambda stored: stored.proof.at).proof.commit


def word_landed_since(commit: str, subjects: Sequence[str]) -> str:
    since = f"since {shorten_commit(commit)}, the commit its proofs were made at"
    if not subjects:
        return f"Nothing landed {since}."
    shown = [f"- {subject}" for subject in subjects[:MAX_LANDED_SUBJECTS]]
    unshown = len(subjects) - MAX_LANDED_SUBJECTS
    more = [f"and {unshown} more"] if unshown > 0 else []
    return "\n".join([f"Landed {since}:", *shown, *more])


def word_landed_unlisted(commit: str, error: str) -> str:
    return (
        f"Orbit couldn't list the commits landed since {shorten_commit(commit)}, the commit its"
        f" proofs were made at: {error}"
    )


def word_proofs_unlanded(error: str) -> str:
    return f"Orbit couldn't record that its proofs landed, so they stay confirmed: {error}"


def word_prover_proofs_unread(error: str) -> str:
    return f"Orbit couldn't read the session's other proofs: {error}"


def word_carried_proofs_unread(task_id: str, error: str) -> str:
    return f"Orbit couldn't read the proofs task {task_id} carries: {error}"


def word_review_proofs_unread(error: str) -> str:
    return (
        "Orbit couldn't read the proofs of the findings the batch fixed, so the round briefs its"
        f" lenses without them and reruns none: {error}"
    )
