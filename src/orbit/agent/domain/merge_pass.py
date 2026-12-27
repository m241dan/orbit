from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal

from orbit.agent.domain.merge_holds import BlockingTask, FixedBy, HoldProof, LensFiling
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.reviews import (
    SEVERITIES,
    Finding,
    FindingOutcome,
    ReviewGroup,
    Severity,
    with_ended,
)
from orbit.agent.domain.suggestions import read_task_suggestion
from orbit.agent.domain.tool_arguments import read_text
from orbit.wording import noun

NOT_A_MERGE_PASS = "Only a merge pass files findings; suggest the task without them."

NO_FINDING_NAMED = (
    "Name the findings the task covers: at least one of this review's undecided findings."
)

NOT_BLOCKING = "File as blocking only when a blocking finding is among findings."

UNPROVEN_BLOCKING = (
    "File as blocking only when a proven blocking finding is among findings; file an unproven"
    " one as normal or dismiss it."
)

NOT_MERGING = "Only a merge pass can dismiss findings."

NO_REASON = "A dismissal needs a reason."

TaskEnding = Literal["fixed", "given_up"]

FILED_OUTCOMES: tuple[FindingOutcome, ...] = ("filed", "merged")
COUNTED_OUTCOMES: tuple[FindingOutcome, ...] = ("filed", "merged", "dismissed", "unanswered")


@dataclass(frozen=True)
class ReviewSuggestion:
    title: str
    prompt: str
    findings: tuple[str, ...] = ()
    severity: Severity = "normal"


@dataclass(frozen=True)
class Dismissal:
    finding: str
    reason: str


def read_review_suggestion(
    arguments: Mapping[str, Any],
) -> ReviewSuggestion | ArgumentsRefused:
    suggestion = read_task_suggestion(arguments)
    if isinstance(suggestion, ArgumentsRefused):
        return suggestion
    findings = _finding_ids(arguments.get("findings"))
    if findings is None:
        return ArgumentsRefused(
            'A task\'s findings are a list of finding ids, such as ["F1", "F3"].'
        )
    title, prompt = suggestion
    severity = arguments.get("severity")
    if severity is None:
        return ReviewSuggestion(title, prompt, findings)
    if severity not in SEVERITIES:
        return ArgumentsRefused(f'A task\'s severity is "blocking" or "normal", not {severity!r}.')
    return ReviewSuggestion(title, prompt, findings, severity)


def _finding_ids(value: object) -> tuple[str, ...] | None:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        return None
    return tuple(dict.fromkeys(item.strip() for item in value))


def read_dismissal(arguments: Mapping[str, Any]) -> Dismissal | ArgumentsRefused:
    reason = read_text(arguments, "reason").strip()
    if not reason:
        return ArgumentsRefused(NO_REASON)
    return Dismissal(read_text(arguments, "finding").strip(), reason)


def _finding(group: ReviewGroup, finding_id: str) -> Finding | None:
    return next((finding for finding in group.findings if finding.id == finding_id), None)


def refuse_decision(group: ReviewGroup, finding_id: str) -> str | None:
    finding = _finding(group, finding_id)
    if finding is None:
        return f"{finding_id} isn't an undecided finding of this review."
    if finding.outcome != "undecided":
        return f"{finding.id} is already {finding.outcome.replace('_', ' ')}."
    return None


def refuse_filing(
    group: ReviewGroup, finding_ids: Sequence[str], severity: Severity = "normal"
) -> str | None:
    if not finding_ids:
        return NO_FINDING_NAMED
    named = tuple(finding for finding in group.findings if finding.id in finding_ids)
    return _undecidable(group, finding_ids) or refuse_severity(named, severity)


def _undecidable(group: ReviewGroup, finding_ids: Sequence[str]) -> str | None:
    refusals = (refuse_decision(group, finding_id) for finding_id in finding_ids)
    return next((refusal for refusal in refusals if refusal is not None), None)


def refuse_severity(findings: Sequence[Finding], severity: Severity) -> str | None:
    if severity != "blocking" or any(can_block(finding) for finding in findings):
        return None
    blocking = any(finding.severity == "blocking" for finding in findings)
    return UNPROVEN_BLOCKING if blocking else NOT_BLOCKING


def can_block(finding: Finding) -> bool:
    return finding.severity == "blocking" and finding.proof in ("proven", None)


def build_blocking_task(group: ReviewGroup, suggestion: ReviewSuggestion) -> BlockingTask | None:
    blocking = _list_blocking_findings(group, suggestion.findings)
    roles = tuple(dict.fromkeys(finding.role for finding in blocking))
    if suggestion.severity != "blocking" or not roles:
        return None
    job = group.job
    filings = tuple(_build_lens_filing(blocking, role) for role in roles)
    title = suggestion.title
    return BlockingTask(roles[0], job.commits[-1], title, job.batch, roles[1:], filings)


def _build_lens_filing(blocking: Sequence[Finding], lens: str) -> LensFiling:
    held = tuple(finding.id for finding in blocking if finding.role == lens)
    return LensFiling(lens, _decide_hold_proof(blocking, lens), held)


def _list_blocking_findings(group: ReviewGroup, finding_ids: Sequence[str]) -> tuple[Finding, ...]:
    named = (_finding(group, finding_id) for finding_id in finding_ids)
    return tuple(finding for finding in named if finding is not None and can_block(finding))


def _decide_hold_proof(blocking: Sequence[Finding], lens: str) -> HoldProof:
    proven = any(finding.role == lens and finding.proof == "proven" for finding in blocking)
    return "proven" if proven else "none"


def list_judged_fixes(groups: Iterable[ReviewGroup], outcome: FindingOutcome) -> frozenset[FixedBy]:
    """The lens, fix task and id of each finding of ``groups`` filed into a fix and given
    ``outcome``."""
    return frozenset(
        FixedBy(finding.role, finding.task, finding.id)
        for group in groups
        for finding in group.findings
        if finding.task is not None and finding.outcome == outcome
    )


def mark_filed(group: ReviewGroup, finding_ids: Sequence[str], task_id: str) -> ReviewGroup:
    findings = tuple(
        replace(finding, outcome=_filing(finding.id, finding_ids), task=task_id)
        if finding.id in finding_ids
        else finding
        for finding in group.findings
    )
    return replace(group, findings=findings)


def list_proven(group: ReviewGroup, finding_ids: Sequence[str]) -> tuple[str, ...]:
    return tuple(
        finding.id
        for finding in group.findings
        if finding.id in finding_ids and finding.proof == "proven"
    )


def find_proven_filings(group: ReviewGroup) -> dict[str, tuple[str, ...]]:
    filed = _list_proven_filed(group)
    return {
        task: tuple(finding_id for filed_to, finding_id in filed if filed_to == task)
        for task, _ in filed
    }


def _list_proven_filed(group: ReviewGroup) -> tuple[tuple[str, str], ...]:
    return tuple(
        (finding.task, finding.id)
        for finding in group.findings
        if finding.task is not None and is_proven_filing(finding)
    )


def is_proven_filing(finding: Finding) -> bool:
    return finding.proof == "proven" and finding.outcome in FILED_OUTCOMES


def _filing(finding_id: str, finding_ids: Sequence[str]) -> FindingOutcome:
    return "filed" if finding_id == finding_ids[0] else "merged"


def mark_dismissed(group: ReviewGroup, dismissed: Dismissal) -> ReviewGroup:
    findings = tuple(
        replace(finding, outcome="dismissed", reason=dismissed.reason)
        if finding.id == dismissed.finding
        else finding
        for finding in group.findings
    )
    return replace(group, findings=findings)


def list_undecided(group: ReviewGroup) -> tuple[str, ...]:
    return tuple(finding.id for finding in group.findings if finding.outcome == "undecided")


def refuse_undecided(group: ReviewGroup) -> str | None:
    left = list_undecided(group)
    if not left:
        return None
    return (
        f"Decide every finding first: {', '.join(left)} {noun(len(left), 'has', 'have')} no"
        " outcome. File them with suggest_task or dismiss them with dismiss_finding."
    )


def end_task_in(group: ReviewGroup, task_id: str) -> ReviewGroup:
    ended = with_ended(group, task_id)
    merged = task_id in ended.merges and all(task in ended.ended for task in ended.merges)
    return _mark_unanswered(ended) if merged else ended


def _mark_unanswered(group: ReviewGroup) -> ReviewGroup:
    findings = tuple(
        replace(finding, outcome="unanswered") if finding.outcome == "undecided" else finding
        for finding in group.findings
    )
    return replace(group, findings=findings)


def find_filed_in(group: ReviewGroup, tasks: Collection[str]) -> tuple[Finding, ...]:
    return tuple(
        finding
        for finding in group.findings
        if finding.task in tasks and finding.outcome in FILED_OUTCOMES
    )


def mark_task_ended(
    group: ReviewGroup, tasks: Collection[str], ending: TaskEnding, reason: str | None = None
) -> ReviewGroup:
    """``group`` with the findings filed in ``tasks`` ended as ``ending``, each given ``reason``
    when one is given and keeping its own otherwise."""
    ending_ids = {finding.id for finding in find_filed_in(group, tasks)}
    findings = tuple(
        _end_finding(finding, ending, reason) if finding.id in ending_ids else finding
        for finding in group.findings
    )
    return replace(group, findings=findings)


def _end_finding(finding: Finding, ending: TaskEnding, reason: str | None) -> Finding:
    return replace(finding, outcome=ending, reason=finding.reason if reason is None else reason)


def count_outcomes(group: ReviewGroup) -> dict[str, int]:
    return {
        outcome: sum(finding.outcome == outcome for finding in group.findings)
        for outcome in COUNTED_OUTCOMES
    }
