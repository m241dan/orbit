from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any, Final

from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.reviews import (
    BatchReview,
    CommitReview,
    Finding,
    ReviewGroup,
    fan_in_due,
)
from orbit.agent.domain.roles import Role
from orbit.agent.domain.tool_arguments import read_text
from orbit.protocol import (
    DUPLICATE_RULE_KIND,
    MISPLACED_RULE_KIND,
    STALE_DOCS_KIND,
    WEAK_TEST_KIND,
    TaskState,
    extract_title,
)
from orbit.wording import shorten_commit

NO_FINDING = "Name the finding, such as F2."
NO_REASON = "Say why you couldn't prove it."
NOT_THE_PROVER = "Only a prover booked for that finding can say it can't prove it."

PROOF_SKIPPED_KINDS: Final = frozenset(
    {MISPLACED_RULE_KIND, DUPLICATE_RULE_KIND, STALE_DOCS_KIND, WEAK_TEST_KIND}
)


@dataclass(frozen=True)
class CannotProve:
    finding: str
    reason: str


def read_cannot_prove(arguments: Mapping[str, Any]) -> CannotProve | ArgumentsRefused:
    finding = read_text(arguments, "finding").strip()
    reason = read_text(arguments, "reason").strip()
    if not finding:
        return ArgumentsRefused(NO_FINDING)
    if not reason:
        return ArgumentsRefused(NO_REASON)
    return CannotProve(finding, reason)


@dataclass(frozen=True)
class ProofChoice:
    prove: tuple[str, ...] = ()
    over_cap: tuple[str, ...] = ()
    not_applicable: tuple[str, ...] = ()


def choose_findings_to_prove(
    group: ReviewGroup, roles: Mapping[str, Role], limit: int
) -> ProofChoice:
    """The findings of ``group`` a prover reproduces, blocking first and then as reported, at most
    ``limit`` of them; those past it are over the cap, and the rest not applicable. A review that
    isn't of a commit or a batch proves nothing at all."""
    if not isinstance(group.job.kind, CommitReview | BatchReview):
        return ProofChoice()
    provable = [finding for finding in group.findings if _is_provable(finding, roles)]
    ordered = sorted(provable, key=lambda finding: finding.severity != "blocking")
    return ProofChoice(
        prove=_list_ids(ordered[:limit]),
        over_cap=_list_ids(ordered[limit:]),
        not_applicable=_list_ids(finding for finding in group.findings if finding not in provable),
    )


def _is_provable(finding: Finding, roles: Mapping[str, Role]) -> bool:
    role = roles.get(finding.role)
    skipped = finding.kind in PROOF_SKIPPED_KINDS and finding.severity != "blocking"
    return role is not None and role.provable and not skipped


def _list_ids(findings: Iterable[Finding]) -> tuple[str, ...]:
    return tuple(finding.id for finding in findings)


def build_finding_values(finding: Finding, commit: str, spec: str) -> dict[str, str]:
    """``{trigger}`` is left to the caller."""
    return {
        "finding": finding.id,
        "title": finding.title,
        "body": finding.body,
        "lens": finding.role,
        "severity": finding.severity,
        "kind": finding.kind or "",
        "commit": shorten_commit(commit),
        "spec": spec,
    }


def add_prover(group: ReviewGroup, finding_id: str, task_id: str) -> ReviewGroup:
    findings = tuple(
        replace(finding, prover=task_id) if finding.id == finding_id else finding
        for finding in group.findings
    )
    provers = group.provers if task_id in group.provers else (*group.provers, task_id)
    return replace(group, findings=findings, provers=provers)


def start_proving(group: ReviewGroup, choice: ProofChoice, limit: int) -> ReviewGroup:
    """``group`` in the ``proving`` stage, each finding of ``choice`` given its proof state: one to
    prove that was given a prover with :func:`add_prover` is pending."""
    over_cap = f"Past proofs_per_review ({limit}): not proved."
    findings = tuple(_start_proof(finding, choice, over_cap) for finding in group.findings)
    return replace(group, stage="proving", findings=findings)


def _start_proof(finding: Finding, choice: ProofChoice, over_cap: str) -> Finding:
    if finding.id in choice.over_cap:
        return replace(finding, proof="unproven", proof_note=over_cap)
    if finding.id not in choice.prove:
        return replace(finding, proof="not_applicable")
    if finding.prover is None:
        return replace(finding, proof="unproven", proof_note="No prover was queued for it.")
    return replace(finding, proof="pending")


def can_say_unproven(group: ReviewGroup | None, task_id: str, finding_id: str) -> bool:
    if group is None or group.stage != "proving" or task_id not in group.provers:
        return False
    return any(
        _is_waiting_on(finding, task_id) for finding in group.findings if finding.id == finding_id
    )


def _is_waiting_on(finding: Finding, task_id: str) -> bool:
    return finding.prover == task_id and finding.proof == "pending"


def mark_unproven(group: ReviewGroup, finding_id: str, note: str) -> ReviewGroup:
    findings = tuple(
        _mark_finding_unproven(finding, note) if finding.id == finding_id else finding
        for finding in group.findings
    )
    return replace(group, findings=findings)


def _mark_finding_unproven(finding: Finding, note: str) -> Finding:
    return replace(finding, proof="unproven", proof_note=note)


def is_proving_done(group: ReviewGroup) -> bool:
    return group.stage == "proving" and all(task in group.ended for task in group.provers)


def is_review_due(group: ReviewGroup) -> bool:
    return fan_in_due(group) or is_proving_done(group)


@dataclass(frozen=True)
class QueueProvers:
    choice: ProofChoice


@dataclass(frozen=True)
class FinishProving:
    pass


@dataclass(frozen=True)
class MergeReview:
    pass


type ReviewStep = QueueProvers | FinishProving | MergeReview


def choose_review_step(group: ReviewGroup, choice: ProofChoice) -> ReviewStep:
    """What a due ``group`` does next. One that already has provers merges rather than queueing
    them again, as a review fanned in again after a restart does."""
    if is_proving_done(group):
        return FinishProving()
    if not choice.prove or group.provers:
        return MergeReview()
    return QueueProvers(choice)


def finish_proving(group: ReviewGroup, provers: Mapping[str, TaskState | None]) -> ReviewGroup:
    """``group`` with every finding still pending made unproven, its note saying how its prover,
    as ``provers`` holds it by task id, none for one taken off the board, ended."""
    findings = tuple(
        _mark_finding_unproven(finding, word_prover_ending(provers.get(finding.prover)))
        if finding.proof == "pending" and finding.prover is not None
        else finding
        for finding in group.findings
    )
    return replace(group, findings=findings)


def word_prover_ending(state: TaskState | None) -> str:
    if state is None:
        return "The prover's task was removed."
    match state.status:
        case "error":
            return _add_reason("The prover's task ended in error", _find_reason(state))
        case "gave_up":
            return _add_reason("The prover gave up", _find_reason(state))
        case "cancelled":
            return _add_reason("The prover's task was stopped", _find_reason(state))
        case _:
            return "The prover's task ended without proving it."


def _find_reason(state: TaskState) -> str:
    return extract_title(state.reason_detail) or state.reason


def _add_reason(ending: str, reason: str) -> str:
    stripped = reason.strip().rstrip(".")
    return f"{ending}: {stripped}." if stripped else f"{ending}."
