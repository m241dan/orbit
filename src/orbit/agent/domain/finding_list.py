import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from textwrap import indent
from typing import Any, Literal

from orbit.agent.domain.paging import (
    count_pages,
    cut_page,
    is_past_end,
    read_page_number,
    word_page_footer,
    word_page_past_end,
)
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.reviews import CONCERN_REPORTER, refuse_kind
from orbit.agent.domain.tool_arguments import read_optional_text
from orbit.agent.domain.tools import LIST_FINDINGS
from orbit.protocol import FINDING_KINDS, PLANNER_ORIGIN, FindingKind, FindingState, TaskState
from orbit.wording import CUT_MARK, keep_head, shorten_commit

FINDINGS_PER_PAGE = 20
FINDINGS_HEADING = "Findings"
MAX_FILED_PROMPT_CHARACTERS = 1000
FILED_PROMPT_INDENT = "    "
NO_COMMIT = "—"
NO_RATE = "—"
NO_KIND = "no kind"
OPEN_SESSION_ONLY_NOTE = "Saved sessions couldn't be read, so this covers the open session only."
COMMIT_NAME = re.compile(r"[0-9a-fA-F]{4,64}")

SessionTasks = tuple[str, Sequence[TaskState]]
"""A session's id and its task list."""

SessionReach = Literal["every_session", "open_session_only"]


@dataclass(frozen=True)
class FindingQuery:
    kind: FindingKind | None
    since: str | None
    page: int


@dataclass(frozen=True)
class NotLanded:
    """No task in the workspace landed as ``since``, which git may still know."""

    since: str


@dataclass(frozen=True)
class Landing:
    """A task that landed as ``commit``, ending at ``ended_at``."""

    commit: str
    ended_at: datetime


@dataclass(frozen=True)
class FindingEntry:
    session: str
    review: TaskState
    finding: FindingState
    commit: str | None
    filed: TaskState | None


@dataclass(frozen=True)
class FindingCounts:
    planned_commits: int
    kinds: Mapping[FindingKind, int]
    unkinded: int
    concerns: int


def read_finding_query(arguments: Mapping[str, Any]) -> FindingQuery | ArgumentsRefused:
    page = read_page_number(arguments)
    if isinstance(page, ArgumentsRefused):
        return page
    kind = read_optional_text(arguments, "kind")
    if kind is not None and kind not in FINDING_KINDS:
        return refuse_kind(kind)
    since = (read_optional_text(arguments, "since") or "").strip()
    return FindingQuery(kind, since or None, page)


def find_landed_since(
    landings: Iterable[Landing], since: str | None
) -> datetime | NotLanded | ArgumentsRefused | None:
    """When the latest of ``landings`` whose commit starts with ``since`` ended; none when no
    ``since`` is given."""
    if since is None:
        return None
    matching = _list_landed_as(landings, since)
    commits = {landing.commit for landing in matching}
    if not commits:
        return NotLanded(since)
    if len(commits) > 1:
        return ArgumentsRefused(f"{since} matches more than one commit; give more of it.")
    return max(landing.ended_at for landing in matching)


def _list_landed_as(landings: Iterable[Landing], since: str) -> tuple[Landing, ...]:
    return tuple(landing for landing in landings if landing.commit.startswith(since))


def is_commit_name(since: str) -> bool:
    return COMMIT_NAME.fullmatch(since) is not None


def refuse_unknown_commit(since: str) -> ArgumentsRefused:
    return ArgumentsRefused(
        f"No task in this workspace landed as {since}, and git knows no commit {since}."
    )


def collect_landings(sessions: Sequence[SessionTasks]) -> tuple[Landing, ...]:
    return tuple(
        Landing(state.commit, state.ended_at)
        for _, tasks in sessions
        for state in tasks
        if state.commit is not None and state.ended_at is not None
    )


def pick_findings(
    sessions: Sequence[SessionTasks], cutoff: datetime | None
) -> tuple[FindingEntry, ...]:
    entries = (
        entry
        for session_id, tasks in sessions
        for entry in _list_entries(session_id, tasks, cutoff)
    )
    return tuple(sorted(entries, key=_order_newest_first))


def _list_entries(
    session_id: str, tasks: Sequence[TaskState], cutoff: datetime | None
) -> tuple[FindingEntry, ...]:
    by_id = {state.id: state for state in tasks}
    return tuple(
        FindingEntry(
            session_id,
            review,
            finding,
            _find_commit(review, finding, by_id),
            None if finding.task is None else by_id.get(finding.task),
        )
        for review in tasks
        for finding in review.findings
        if _is_after(_find_reached_at(review, finding), cutoff)
    )


def _is_after(when: datetime | None, cutoff: datetime | None) -> bool:
    return cutoff is None or (when is not None and when > cutoff)


def _is_concern(finding: FindingState) -> bool:
    return finding.lens == CONCERN_REPORTER


def _find_reached_at(holder: TaskState, finding: FindingState) -> datetime | None:
    return holder.ended_at if _is_concern(finding) else holder.started_at


def _find_commit(
    holder: TaskState, finding: FindingState, by_id: Mapping[str, TaskState]
) -> str | None:
    return holder.commit if _is_concern(finding) else _find_reviewed_commit(holder, by_id)


def _find_reviewed_commit(review: TaskState, by_id: Mapping[str, TaskState]) -> str | None:
    commits = (by_id[task_id].commit for task_id in review.reviewed if task_id in by_id)
    return next((commit for commit in commits if commit), None)


def _order_newest_first(entry: FindingEntry) -> tuple[bool, float, int, str]:
    reached_at = _find_reached_at(entry.review, entry.finding)
    newest = 0.0 if reached_at is None else -reached_at.timestamp()
    return reached_at is None, newest, len(entry.finding.id), entry.finding.id


def count_planned_commits(sessions: Sequence[SessionTasks], cutoff: datetime | None) -> int:
    return sum(
        1
        for _, tasks in sessions
        for state in tasks
        if state.origin == PLANNER_ORIGIN
        and state.commit is not None
        and _is_after(state.ended_at, cutoff)
    )


def count_kinds(entries: Iterable[FindingEntry], planned_commits: int) -> FindingCounts:
    findings = tuple(entry.finding for entry in entries)
    kinds = _count_lens_kinds(findings)
    concerns = sum(1 for finding in findings if _is_concern(finding))
    return FindingCounts(
        planned_commits, {kind: kinds[kind] for kind in FINDING_KINDS}, kinds[None], concerns
    )


def _count_lens_kinds(findings: Iterable[FindingState]) -> Counter[FindingKind | None]:
    return Counter(finding.kind for finding in findings if not _is_concern(finding))


def word_counts(counts: FindingCounts) -> str:
    kinds = (
        f"{kind}: {count} ({_word_rate(count, counts.planned_commits)} per planned commit)"
        for kind, count in counts.kinds.items()
    )
    return "\n".join(
        (
            f"Planned commits: {counts.planned_commits}",
            *kinds,
            f"No kind (reported before kinds were kept): {counts.unkinded}",
            f"Coders' concerns: {counts.concerns}",
        )
    )


def _word_rate(count: int, planned_commits: int) -> str:
    return NO_RATE if planned_commits == 0 else f"{count / planned_commits:.2f}"


def word_finding_entry(entry: FindingEntry) -> str:
    finding = entry.finding
    commit = NO_COMMIT if entry.commit is None else shorten_commit(entry.commit)
    fields = (
        entry.session,
        f"task {entry.review.id}",
        finding.id,
        finding.title,
        finding.lens,
        finding.kind or NO_KIND,
        finding.outcome,
        f"commit {commit}",
    )
    line = " · ".join(fields)
    if entry.filed is None:
        return line
    prompt = keep_head(entry.filed.task.prompt, MAX_FILED_PROMPT_CHARACTERS, CUT_MARK)
    return f"{line}\nFiled as task {entry.filed.id}:\n{indent(prompt, FILED_PROMPT_INDENT)}"


def word_finding_page(
    sessions: Sequence[SessionTasks],
    query: FindingQuery,
    reach: SessionReach,
    cutoff: datetime | None,
) -> str:
    """Page ``query.page`` of the findings in ``sessions``, opening with the counts over every
    finding of a review started after ``cutoff`` and every concern of a coder that ended after
    it, whatever its kind."""
    window = pick_findings(sessions, cutoff)
    entries = tuple(entry for entry in window if _is_of_kind(entry, query.kind))
    pages = count_pages(len(entries), FINDINGS_PER_PAGE)
    if is_past_end(query.page, pages):
        return word_page_past_end(_word_findings(query.kind), pages)
    counts = word_counts(count_kinds(window, count_planned_commits(sessions, cutoff)))
    return f"{_word_heading(counts, reach)}\n\n{_word_entries(entries, query, pages)}"


def _is_of_kind(entry: FindingEntry, kind: FindingKind | None) -> bool:
    return kind is None or entry.finding.kind == kind


def _word_heading(counts: str, reach: SessionReach) -> str:
    return counts if reach == "every_session" else f"{counts}\n{OPEN_SESSION_ONLY_NOTE}"


def _word_entries(entries: Sequence[FindingEntry], query: FindingQuery, pages: int) -> str:
    if not entries:
        return f"No {_word_findings(query.kind)} yet."
    shown = cut_page(entries, query.page, FINDINGS_PER_PAGE)
    lines = "\n".join(word_finding_entry(entry) for entry in shown)
    return f"{lines}\n\n{_word_footer(query, pages)}"


def _word_findings(kind: FindingKind | None) -> str:
    return "findings" if kind is None else f"{kind} findings"


def _word_footer(query: FindingQuery, pages: int) -> str:
    next_call = _word_next_call(query)
    return word_page_footer(FINDINGS_HEADING, query.page, pages, FINDINGS_PER_PAGE, next_call)


def _word_next_call(query: FindingQuery) -> str:
    named = (("kind", query.kind), ("since", query.since))
    given = (f'{name}="{value}"' for name, value in named if value is not None)
    return f"{LIST_FINDINGS}({', '.join((*given, f'page={query.page + 1}'))})"
