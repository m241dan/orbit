from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal, assert_never

from orbit.agent.domain.appeals import Appeal
from orbit.agent.domain.proofs import Proof, StoredProof
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.reviews import (
    NOT_APPLICABLE_PROOF,
    Finding,
    FindingOutcome,
    FixedFinding,
    OwnFinding,
    ProofState,
    ReviewGroup,
)
from orbit.agent.domain.tool_arguments import read_text, read_words
from orbit.wording import CUT_MARK, keep_head, noun, shorten_commit

FindingVerdict = Literal["resolved", "unresolved"]

MAX_NOTE_CHARACTERS = 2000

OWN_FINDINGS_HEADING = "Your findings this batch fixes; give each a verdict with verify_finding:"
REOPENED_TITLE = "Reopened: "
NO_VERDICT = 'verify_finding refused: verdict must be "resolved" or "unresolved".'
NO_NOTE = "verify_finding needs a note saying why."
NOT_JUDGING = "Only a batch review's lens gives verdicts, on its own findings the batch fixes."
NO_PROOF = "Proof: none; proving didn't run for it."
PENDING_PROOF = "Proof: pending."
PASSED_AT_LANDING = "Last run: passed as its fix landed."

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
    group = groups.get(own.batch)
    findings = () if group is None else group.findings
    return next((finding for finding in findings if finding.id == own.finding), None)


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
    marked = _mark_in(groups, own, verdict)
    if verdict.verdict == "resolved":
        return marked
    return {**marked, batch: _add_reopened(marked[batch], judged, verdict.note, task_id)}


def _mark_in(
    groups: Mapping[str, ReviewGroup], own: OwnFinding, verdict: Verdict
) -> dict[str, ReviewGroup]:
    return {
        key: _mark_judged(group, own.finding, verdict) if key == own.batch else group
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


def _add_reopened(group: ReviewGroup, judged: Finding, note: str, task_id: str) -> ReviewGroup:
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


def word_own_findings(
    fixed: Sequence[FixedFinding], proofs: Sequence[StoredProof], appeals: Sequence[Appeal]
) -> str:
    """The briefing of a lens on ``fixed``, its findings a batch fixes, with each one's stored
    proof among ``proofs``, never a hidden variant, and the ``appeals`` of that proof; empty
    when there are none."""
    if not fixed:
        return ""
    words = (_word_own(item, _find_proof(item, proofs), appeals) for item in fixed)
    return "\n\n".join([OWN_FINDINGS_HEADING, *words])


def _find_proof(item: FixedFinding, proofs: Sequence[StoredProof]) -> Proof | None:
    held = [
        stored.proof
        for stored in proofs
        if stored.proof.batch == item.batch and stored.proof.finding == item.finding.id
    ]
    return held[-1] if held else None


def _word_own(item: FixedFinding, proof: Proof | None, appeals: Sequence[Appeal]) -> str:
    finding = item.finding
    lines = (
        _word_heading(finding),
        finding.body,
        *_word_proof_state(finding),
        *(() if proof is None else _word_stored_proof(proof, appeals)),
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
    if proof.state == "landed":
        return (PASSED_AT_LANDING,)
    return (
        f"Last run: failed at {shorten_commit(proof.commit)}, as Orbit confirmed it:",
        proof.output,
    )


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
