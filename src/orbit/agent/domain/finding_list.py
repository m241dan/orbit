from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from textwrap import indent
from typing import Any, Literal

from orbit.agent.domain.board import read_page_number
from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.reviews import refuse_kind
from orbit.agent.domain.tool_arguments import read_optional_text
from orbit.agent.domain.tools import LIST_FINDINGS
from orbit.protocol import FINDING_KINDS, PLANNER_ORIGIN, FindingKind, FindingState, TaskState
from orbit.wording import CUT_MARK, keep_head, shorten_commit

FINDINGS_PER_PAGE = 20
MAX_FILED_PROMPT_CHARACTERS = 1000
FILED_PROMPT_INDENT = "    "
NO_COMMIT = "—"
NO_RATE = "—"
NO_KIND = "no kind"
OPEN_SESSION_ONLY_NOTE = "Saved sessions couldn't be read, so this covers the open session only."

SessionTasks = tuple[str, Sequence[TaskState]]
"""A session's id and its task list."""

SessionReach = Literal["every_session", "open_session_only"]


@dataclass(frozen=True)
class FindingQuery:
    kind: FindingKind | None
    since: str | None
    page: int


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


def read_finding_query(arguments: Mapping[str, Any]) -> FindingQuery | ArgumentsRefused:
    page = read_page_number(arguments)
    if isinstance(page, ArgumentsRefused):
        return page
    kind = read_optional_text(arguments, "kind")
    if kind is not None and kind not in FINDING_KINDS:
        return refuse_kind(kind)
    since = (read_optional_text(arguments, "since") or "").strip()
    return FindingQuery(kind, since or None, page)


def find_since(
    sessions: Sequence[SessionTasks], since: str | None
) -> datetime | ArgumentsRefused | None:
    """When the task that landed as ``since`` ended; none when no ``since`` is given."""
    if since is None:
        return None
    matching = _list_landed_as(sessions, since)
    commits = {commit for commit, _ in matching}
    if not commits:
        return ArgumentsRefused(f"No task in this workspace landed as {since}.")
    if len(commits) > 1:
        return ArgumentsRefused(f"{since} matches more than one commit; give more of it.")
    return max(ended_at for _, ended_at in matching)


def _list_landed_as(
    sessions: Sequence[SessionTasks], since: str
) -> tuple[tuple[str, datetime], ...]:
    return tuple(landed for landed in _list_landed(sessions) if landed[0].startswith(since))


def _list_landed(sessions: Sequence[SessionTasks]) -> tuple[tuple[str, datetime], ...]:
    return tuple(
        (state.commit, state.ended_at)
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
            _find_reviewed_commit(review, by_id),
            None if finding.task is None else by_id.get(finding.task),
        )
        for review in tasks
        if _is_after(review.started_at, cutoff)
        for finding in review.findings
    )


def _is_after(when: datetime | None, cutoff: datetime | None) -> bool:
    return cutoff is None or (when is not None and when > cutoff)


def _find_reviewed_commit(review: TaskState, by_id: Mapping[str, TaskState]) -> str | None:
    commits = (by_id[task_id].commit for task_id in review.reviewed if task_id in by_id)
    return next((commit for commit in commits if commit), None)


def _order_newest_first(entry: FindingEntry) -> tuple[bool, float, int, str]:
    started_at = entry.review.started_at
    newest = 0.0 if started_at is None else -started_at.timestamp()
    return started_at is None, newest, len(entry.finding.id), entry.finding.id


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
    kinds = Counter(entry.finding.kind for entry in entries)
    return FindingCounts(
        planned_commits, {kind: kinds[kind] for kind in FINDING_KINDS}, kinds[None]
    )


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
    sessions: Sequence[SessionTasks], query: FindingQuery, reach: SessionReach
) -> str | ArgumentsRefused:
    """Page ``query.page`` of the findings in ``sessions``, opening with the counts over every
    finding since ``query.since``, whatever its kind."""
    cutoff = find_since(sessions, query.since)
    if isinstance(cutoff, ArgumentsRefused):
        return cutoff
    window = pick_findings(sessions, cutoff)
    entries = tuple(entry for entry in window if _is_of_kind(entry, query.kind))
    pages = -(-len(entries) // FINDINGS_PER_PAGE)
    if query.page > max(pages, 1):
        return _word_page_past_end(pages, query.kind)
    counts = word_counts(count_kinds(window, count_planned_commits(sessions, cutoff)))
    return f"{_word_heading(counts, reach)}\n\n{_word_entries(entries, query, pages)}"


def _is_of_kind(entry: FindingEntry, kind: FindingKind | None) -> bool:
    return kind is None or entry.finding.kind == kind


def _word_heading(counts: str, reach: SessionReach) -> str:
    return counts if reach == "every_session" else f"{counts}\n{OPEN_SESSION_ONLY_NOTE}"


def _word_entries(entries: Sequence[FindingEntry], query: FindingQuery, pages: int) -> str:
    if not entries:
        return f"No {_word_findings(query.kind)} yet."
    start = (query.page - 1) * FINDINGS_PER_PAGE
    shown = entries[start : start + FINDINGS_PER_PAGE]
    lines = "\n".join(word_finding_entry(entry) for entry in shown)
    return f"{lines}\n\n{_word_footer(query, pages)}"


def _word_findings(kind: FindingKind | None) -> str:
    return "findings" if kind is None else f"{kind} findings"


def _word_footer(query: FindingQuery, pages: int) -> str:
    heading = f"Findings: page {query.page} of {pages}"
    if query.page == pages:
        return f"{heading}."
    return f"{heading}; {_word_next_call(query)} shows the next {FINDINGS_PER_PAGE}."


def _word_next_call(query: FindingQuery) -> str:
    named = (("kind", query.kind), ("since", query.since))
    given = (f'{name}="{value}"' for name, value in named if value is not None)
    return f"{LIST_FINDINGS}({', '.join((*given, f'page={query.page + 1}'))})"


def _word_page_past_end(pages: int, kind: FindingKind | None) -> str:
    if pages == 0:
        return f"There are no {_word_findings(kind)} yet."
    if pages == 1:
        return f"There is only 1 page of {_word_findings(kind)}."
    return f"There are only {pages} pages of {_word_findings(kind)}."
