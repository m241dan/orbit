from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from functools import reduce
from typing import Any, Literal, assert_never

from orbit.agent.domain.appeals import Appeal
from orbit.agent.domain.proofs import (
    FindingKey,
    Proof,
    ProofStepFailed,
    ProofStepKilled,
    ProofStepPassed,
    ProofStepUnstarted,
    StoredProof,
    classify_proof_step,
    find_finding_key,
)
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.reviews import (
    NOT_APPLICABLE_PROOF,
    Finding,
    FindingOutcome,
    FixedFinding,
    OwnFinding,
    ProofState,
    ReviewGroup,
    ReviewJob,
    start_review_group,
    word_concerns,
)
from orbit.agent.domain.template_variables import CONCERNS, OWN_FINDINGS, TITLE
from orbit.agent.domain.tool_arguments import read_text, read_words
from orbit.agent.domain.verification import StepOutcome
from orbit.wording import (
    CUT_MARK,
    TAIL_CUT_MARK,
    counted,
    keep_head,
    keep_tail,
    noun,
    shorten_commit,
)

FindingVerdict = Literal["resolved", "unresolved"]
BookedRole = Literal["lens", "other"]
PendingReopenings = Literal["pending", "none"]

MAX_NOTE_CHARACTERS = 2000
MAX_FAILED_OUTPUT_CHARACTERS = 1500

OWN_FINDINGS_HEADING = "Your findings this batch fixes; give each a verdict with verify_finding:"
REOPENED_TITLE = "Reopened: "
NO_VERDICT = 'verify_finding refused: verdict must be "resolved" or "unresolved".'
NO_NOTE = "verify_finding needs a note saying why."
NOT_JUDGING = "Only a batch review's lens gives verdicts, on its own findings the batch fixes."
NO_PROOF = "Proof: none; proving didn't run for it."
PENDING_PROOF = "Proof: pending."
PASSED_AT_LANDING = "Last run: passed as its fix landed."
NOT_MARKED_LANDED = "Not marked landed with its fix, so Orbit holds no run of it since."
RETIRED_PROOF = "Retired: an appeal removed its test, so it no longer runs."
NO_HABITAT_TO_RUN = "Orbit has no habitat to run it in."
RUN_CUT_SHORT = "Orbit stopped before its run finished."

VERDICT_CHECK_TEMPLATE = f"{{{TITLE}}}\n\n{{{OWN_FINDINGS}}}"

_VERDICTS: Mapping[str, FindingVerdict] = {"resolved": "resolved", "unresolved": "unresolved"}
_OUTCOMES: Mapping[FindingVerdict, FindingOutcome] = {
    "resolved": "verified",
    "unresolved": "reopened",
}
VERDICT_OUTCOMES: frozenset[FindingOutcome] = frozenset(_OUTCOMES.values())
_UNSHOWN_PROOFS: Mapping[ProofState | None, str] = {
    "not_applicable": NOT_APPLICABLE_PROOF,
    "pending": PENDING_PROOF,
    None: NO_PROOF,
}


@dataclass(frozen=True)
class ProofPassedAt:
    proof: Proof
    commit: str


@dataclass(frozen=True)
class ProofFailedAt:
    proof: Proof
    commit: str
    output: str


@dataclass(frozen=True)
class ProofUndecidedAt:
    """``proof`` came out with no verdict at ``commit``, for ``reason``: its run couldn't start, as
    with no habitat or a container that wouldn't start, git failed to make its checkout, or Orbit
    stopped before its run finished."""

    proof: Proof
    commit: str
    reason: str


type ProofRecheck = ProofPassedAt | ProofFailedAt | ProofUndecidedAt
"""How a landed proof came out run again at a batch's last commit, before its review."""


@dataclass(frozen=True)
class Reopening:
    """``finding``, reopened for ``note``, to join the batch review's group as a new finding."""

    finding: Finding
    note: str


@dataclass(frozen=True)
class BookedTask:
    task_id: str
    role: BookedRole


@dataclass(frozen=True)
class GroupChoice:
    """The ``group`` a batch review keeps, none when it keeps none, and the ``reporter`` task its
    reopenings are reported in, none when no task reports them."""

    group: ReviewGroup | None
    reporter: str | None


@dataclass(frozen=True)
class Verdict:
    finding: str
    verdict: FindingVerdict
    note: str


def read_verdict(arguments: Mapping[str, Any]) -> Verdict | ArgumentsRefused:
    verdict = _VERDICTS.get(read_words(arguments, "verdict"))
    note = keep_head(read_text(arguments, "note").strip(), MAX_NOTE_CHARACTERS, CUT_MARK)
    if verdict is None:
        return ArgumentsRefused(NO_VERDICT)
    if not note:
        return ArgumentsRefused(NO_NOTE)
    return Verdict(read_words(arguments, "id"), verdict, note)


def list_own(group: ReviewGroup, task_id: str) -> tuple[OwnFinding, ...]:
    return tuple(own for own in group.own if own.task == task_id)


def find_judged(groups: Mapping[str, ReviewGroup], own: OwnFinding) -> Finding | None:
    return _find_finding(groups, own.batch, own.finding)


def _find_finding(groups: Mapping[str, ReviewGroup], batch: str, finding_id: str) -> Finding | None:
    group = groups.get(batch)
    findings = () if group is None else group.findings
    return next((finding for finding in findings if finding.id == finding_id), None)


def is_judged(groups: Mapping[str, ReviewGroup], own: OwnFinding) -> bool:
    """Whether ``own`` has its verdict, or its finding is gone and can't be given one."""
    finding = find_judged(groups, own)
    return finding is None or finding.outcome in VERDICT_OUTCOMES


def list_unjudged(groups: Mapping[str, ReviewGroup], batch: str, task_id: str) -> tuple[str, ...]:
    group = groups.get(batch)
    owned = () if group is None else list_own(group, task_id)
    return tuple(own.finding for own in owned if not is_judged(groups, own))


def refuse_unjudged(groups: Mapping[str, ReviewGroup], batch: str, task_id: str) -> str | None:
    left = list_unjudged(groups, batch, task_id)
    if not left:
        return None
    return (
        f"Give each of your findings a verdict first: {', '.join(left)}"
        f" {noun(len(left), 'has', 'have')} none. Call verify_finding for each."
    )


def refuse_verdict(
    groups: Mapping[str, ReviewGroup], batch: str, task_id: str, finding_id: str
) -> str | None:
    owned = list_own(groups[batch], task_id)
    if not owned:
        return NOT_JUDGING
    named = [own for own in owned if own.finding == finding_id]
    if not named:
        return f"{finding_id} isn't one of your findings this batch fixes."
    return None if _find_unjudged(groups, named) else f"{finding_id} already has a verdict."


def _find_unjudged(
    groups: Mapping[str, ReviewGroup], named: Sequence[OwnFinding]
) -> OwnFinding | None:
    return next((own for own in named if not is_judged(groups, own)), None)


def give_verdict(
    groups: Mapping[str, ReviewGroup], batch: str, task_id: str, verdict: Verdict
) -> dict[str, ReviewGroup]:
    """``groups`` with ``verdict``, which :func:`refuse_verdict` didn't refuse, given by task
    ``task_id`` of the review of batch ``batch``: its finding marked, and an unresolved one
    reopened in that review as a new undecided finding."""
    named = [own for own in list_own(groups[batch], task_id) if own.finding == verdict.finding]
    own = _find_unjudged(groups, named)
    assert own is not None
    judged = find_judged(groups, own)
    assert judged is not None
    marked = _mark_in(groups, own.batch, verdict)
    if verdict.verdict == "resolved":
        return marked
    return {**marked, batch: _add_reopened(marked[batch], judged, verdict.note, task_id)}


def _mark_in(
    groups: Mapping[str, ReviewGroup], batch: str, verdict: Verdict
) -> dict[str, ReviewGroup]:
    return {
        key: _mark_judged(group, verdict.finding, verdict) if key == batch else group
        for key, group in groups.items()
    }


def word_verdict_recorded(verdict: Verdict) -> str:
    match verdict.verdict:
        case "resolved":
            return f"Recorded: {verdict.finding} is verified."
        case "unresolved":
            return f"Recorded: {verdict.finding} is reopened for the merge pass."
        case _:
            assert_never(verdict.verdict)


def _mark_judged(group: ReviewGroup, finding_id: str, verdict: Verdict) -> ReviewGroup:
    outcome = _OUTCOMES[verdict.verdict]
    findings = tuple(
        replace(finding, outcome=outcome, reason=verdict.note)
        if finding.id == finding_id
        else finding
        for finding in group.findings
    )
    return replace(group, findings=findings)


def _add_reopened(
    group: ReviewGroup, judged: Finding, note: str, task_id: str | None
) -> ReviewGroup:
    reopened = Finding(
        id=f"F{len(group.findings) + 1}",
        role=judged.role,
        title=f"{REOPENED_TITLE}{judged.title}",
        body=f"{note}\n\n{judged.body}",
        severity=judged.severity,
        reported_in=task_id,
        kind=judged.kind,
        proof=judged.proof,
        proof_note=judged.proof_note,
        proof_kind=judged.proof_kind,
    )
    return replace(group, findings=(*group.findings, reopened))


def list_fixed_keys(fixed: Mapping[str, Sequence[FixedFinding]]) -> frozenset[FindingKey]:
    """The batch and id of each of the ``fixed`` findings, by lens, whose proofs a round reads."""
    return frozenset((item.batch, item.finding.id) for items in fixed.values() for item in items)


def list_landed_proofs(
    fixed: Mapping[str, Sequence[FixedFinding]], proofs: Sequence[StoredProof]
) -> tuple[Proof, ...]:
    """The proof among ``proofs`` of each of the ``fixed`` findings, by lens, that landed with its
    fix."""
    newest = _collect_newest_proofs(proofs)
    held = (_find_proof(item, newest) for items in fixed.values() for item in items)
    return tuple(proof for proof in held if proof is not None and proof.state == "landed")


def judge_landed_run(proof: Proof, commit: str, outcome: StepOutcome) -> ProofRecheck:
    match classify_proof_step(outcome):
        case ProofStepPassed():
            return ProofPassedAt(proof, commit)
        case ProofStepFailed() | ProofStepKilled():
            return ProofFailedAt(proof, commit, outcome.output)
        case ProofStepUnstarted():
            return ProofUndecidedAt(proof, commit, outcome.output)
        case unexpected:
            assert_never(unexpected)


def judge_landed_runs(
    proofs: Sequence[Proof], commit: str, outcomes: Sequence[StepOutcome]
) -> tuple[ProofRecheck, ...]:
    """How each of ``proofs`` came out at ``commit``, from its run among ``outcomes``, in the same
    order."""
    return tuple(
        judge_landed_run(proof, commit, outcome)
        for proof, outcome in zip(proofs, outcomes, strict=True)
    )


def mark_undecided(
    proofs: Sequence[Proof], commit: str, reason: str
) -> tuple[ProofUndecidedAt, ...]:
    return tuple(ProofUndecidedAt(proof, commit, reason) for proof in proofs)


def word_checkout_failed(error: str) -> str:
    return f"Git failed making its checkout: {error}"


def word_failed_proof(failed: ProofFailedAt) -> str:
    output = keep_tail(failed.output.strip(), MAX_FAILED_OUTPUT_CHARACTERS, TAIL_CUT_MARK)
    return f"Its proof fails at {shorten_commit(failed.commit)} after the fix landed: {output}."


def list_reopenings(
    groups: Mapping[str, ReviewGroup], rechecks: Sequence[ProofRecheck]
) -> tuple[Reopening, ...]:
    """The findings of ``groups`` whose proofs failed among ``rechecks``, each with its note."""
    failed = [recheck for recheck in rechecks if isinstance(recheck, ProofFailedAt)]
    found = (
        (_find_finding(groups, each.proof.batch, each.proof.finding), word_failed_proof(each))
        for each in failed
    )
    return tuple(Reopening(finding, note) for finding, note in found if finding is not None)


def mark_reopened(
    groups: Mapping[str, ReviewGroup], rechecks: Sequence[ProofRecheck]
) -> dict[str, ReviewGroup]:
    """``groups`` with each finding whose proof failed among ``rechecks`` marked ``reopened``, its
    note saying so, as an unresolved verdict marks it."""
    failed = [recheck for recheck in rechecks if isinstance(recheck, ProofFailedAt)]
    return reduce(_mark_failed, failed, dict(groups))


def _mark_failed(groups: dict[str, ReviewGroup], failed: ProofFailedAt) -> dict[str, ReviewGroup]:
    proof = failed.proof
    verdict = Verdict(proof.finding, "unresolved", word_failed_proof(failed))
    return _mark_in(groups, proof.batch, verdict)


def add_reopenings(
    group: ReviewGroup, reopenings: Sequence[Reopening], task_id: str | None
) -> ReviewGroup:
    """``group`` with each of ``reopenings`` added as a new undecided finding, reported in task
    ``task_id``, or in no task when none is booked, for its merge pass."""
    return reduce(
        lambda added, each: _add_reopened(added, each.finding, each.note, task_id),
        reopenings,
        group,
    )


def choose_review_group(
    group: ReviewGroup | None,
    job: ReviewJob,
    members: Sequence[str],
    booked: BookedTask | None,
    reopenings: PendingReopenings,
) -> GroupChoice:
    """The group batch review ``job`` keeps, ``group`` when it has one, as ``booked`` is booked
    among ``members``, and who reports its reopenings. With no task booked, when ``booked`` is
    none, it keeps one only for pending ``reopenings``, reported in its lone member, or in
    none."""
    if booked is None:
        return _choose_for_leftovers(group, job, members, reopenings)
    keeps = group is not None or booked.role == "lens" or len(members) > 1
    return (
        GroupChoice(group or start_review_group(job), booked.task_id)
        if keeps
        else GroupChoice(None, None)
    )


def _choose_for_leftovers(
    group: ReviewGroup | None,
    job: ReviewJob,
    members: Sequence[str],
    reopenings: PendingReopenings,
) -> GroupChoice:
    if reopenings == "none":
        return GroupChoice(None, None)
    return GroupChoice(group or start_review_group(job), next(iter(members), None))


def build_verdict_check_values(job: ReviewJob) -> dict[str, str]:
    """The values of :data:`VERDICT_CHECK_TEMPLATE` for batch review ``job``, but each lens's own
    findings, left to the caller."""
    title = (
        f"Check the fixes of your findings in the {counted(len(job.commits), 'commit')} made for"
        f" review {job.batch}. This is the last round of review, so it's a verdict-only check:"
        " give each finding below a verdict with verify_finding, report nothing new and review"
        " nothing else."
    )
    return {TITLE: title, OWN_FINDINGS: "", CONCERNS: word_concerns(job.concerns)}


def word_own_findings(
    fixed: Sequence[FixedFinding],
    proofs: Sequence[StoredProof],
    appeals: Sequence[Appeal],
    rechecks: Sequence[ProofRecheck],
) -> str:
    """The briefing of a lens on ``fixed``, its findings a batch fixes, with each one's stored
    proof among ``proofs``, never a hidden variant, the ``appeals`` of that proof and how it came
    out among ``rechecks``; empty when there are none."""
    if not fixed:
        return ""
    newest = _collect_newest_proofs(proofs)
    words = (
        _word_own(item, _find_proof(item, newest), appeals, _find_recheck(item, rechecks))
        for item in fixed
    )
    return "\n\n".join([OWN_FINDINGS_HEADING, *words])


def _find_recheck(item: FixedFinding, rechecks: Sequence[ProofRecheck]) -> ProofRecheck | None:
    return next(
        (
            recheck
            for recheck in rechecks
            if (recheck.proof.batch, recheck.proof.finding) == (item.batch, item.finding.id)
        ),
        None,
    )


def _collect_newest_proofs(proofs: Sequence[StoredProof]) -> dict[FindingKey, Proof]:
    return {find_finding_key(stored.proof): stored.proof for stored in proofs}


def _find_proof(item: FixedFinding, newest: Mapping[FindingKey, Proof]) -> Proof | None:
    return newest.get((item.batch, item.finding.id))


def _word_own(
    item: FixedFinding,
    proof: Proof | None,
    appeals: Sequence[Appeal],
    recheck: ProofRecheck | None,
) -> str:
    finding = item.finding
    lines = (
        _word_heading(finding),
        finding.body,
        *_word_proof_state(finding),
        *(() if proof is None else _word_stored_proof(proof, appeals)),
        *(() if recheck is None else (_word_recheck(recheck),)),
    )
    return "\n".join(line for line in lines if line)


def _word_heading(finding: Finding) -> str:
    kind = "" if finding.kind is None else f" · {finding.kind}"
    return f"{finding.id} · {finding.severity}{kind}: {finding.title}"


def _word_proof_state(finding: Finding) -> tuple[str, ...]:
    match finding.proof:
        case "proven" | "unproven":
            return (f"Proof: {finding.proof}.", finding.proof_note or "")
        case "not_applicable" | "pending" | None:
            return (_UNSHOWN_PROOFS[finding.proof],)
        case _:
            assert_never(finding.proof)


def _word_stored_proof(proof: Proof, appeals: Sequence[Appeal]) -> tuple[str, ...]:
    return (
        f"Command: {' '.join(proof.command)}",
        f"Files: {', '.join(proof.files)}",
        *_word_last_run(proof),
        *(_word_appeal(appeal) for appeal in appeals if appeal.test in proof.files),
    )


def _word_last_run(proof: Proof) -> tuple[str, ...]:
    match proof.state:
        case "landed":
            return (PASSED_AT_LANDING,)
        case "confirmed":
            return (
                f"Confirmed failing at {shorten_commit(proof.commit)}, before its fix:",
                proof.output,
                NOT_MARKED_LANDED,
            )
        case "retired":
            return (RETIRED_PROOF,)
        case _:
            assert_never(proof.state)


def _word_recheck(recheck: ProofRecheck) -> str:
    ran = f"Run at {shorten_commit(recheck.commit)} after the batch landed:"
    match recheck:
        case ProofPassedAt():
            return f"{ran} passed."
        case ProofUndecidedAt(reason=reason):
            return f"{ran} not run: {reason}"
        case ProofFailedAt():
            return f"{ran} failed."
        case _:
            assert_never(recheck)


def _word_appeal(appeal: Appeal) -> str:
    asked = f"Appeal {appeal.id} ({appeal.kind}) of {appeal.test}: {appeal.reason}"
    return f"{asked}\n{_word_answer(appeal)}"


def _word_answer(appeal: Appeal) -> str:
    match appeal.state:
        case "answered":
            return f"Answer: {appeal.verdict}: {appeal.note}"
        case "repairing":
            return "Answer: not yet; a prover is repairing the test."
        case "open":
            return "Answer: not yet."
        case _:
            assert_never(appeal.state)
