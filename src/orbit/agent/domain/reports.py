"""Reports: findings agents keep in the workspace, with the rules for saving, listing and reading
them through orbit's tools."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.tool_arguments import read_text
from orbit.protocol import LARGEST_REPORT_ID, ReportShown, ReportSummary

REPORT_LIMIT = 200 * 1024
"""The most bytes a report's body may hold, in UTF-8."""

TOO_LARGE = "That report is over 200 KB; summarise it and keep only the essential output."
NO_TITLE = "A report needs a title."
NO_REPORTS = "There are no reports yet."
NO_ID = "Name the report by the id list_reports gives it."


@dataclass(frozen=True)
class NewReport:
    """A report to save: its ``title`` and Markdown ``body``, the role it's by (``author``), the
    session it was saved in (``session_id``) and when (``at``)."""

    title: str
    body: str
    author: str
    session_id: str
    at: datetime


def read_new_report(arguments: Mapping[str, Any]) -> tuple[str, str] | ArgumentsRefused:
    """The title, stripped, and Markdown body of the report an agent saves with ``arguments``;
    or why it's refused: it has no title, or its body is over :data:`REPORT_LIMIT`."""
    title, body = read_text(arguments, "title").strip(), read_text(arguments, "body")
    if not title:
        return ArgumentsRefused(NO_TITLE)
    if len(body.encode()) > REPORT_LIMIT:
        return ArgumentsRefused(TOO_LARGE)
    return title, body


def saved_note(report_id: int) -> str:
    """What the agent that saved the report ``report_id`` is told."""
    return f"Saved report {report_id}."


def unknown_report(report_id: int) -> str:
    """Why the report ``report_id`` can't be read or deleted: there's none."""
    return f"There's no report {report_id}."


def read_report_id(arguments: Mapping[str, Any]) -> int | ArgumentsRefused:
    """The report id ``arguments`` name as ``id``: a whole number, or its digits; refused with
    :data:`NO_ID` otherwise, or when it's over :data:`LARGEST_REPORT_ID`."""
    given = arguments.get("id")
    value = _digits(given.strip()) if isinstance(given, str) else given
    if isinstance(value, int) and not isinstance(value, bool) and value <= LARGEST_REPORT_ID:
        return value
    return ArgumentsRefused(NO_ID)


def _digits(text: str) -> int | None:
    """The whole number ``text`` spells in ASCII digits; none if it doesn't, or has more digits
    than :data:`LARGEST_REPORT_ID`, so a long string isn't converted."""
    if text.isascii() and text.isdigit() and len(text) <= len(str(LARGEST_REPORT_ID)):
        return int(text)
    return None


def report_list(reports: Sequence[ReportSummary]) -> str:
    """``reports`` as ``list_reports`` answers: a line each, with its id, title, author and
    date, in the order given; a note when there are none."""
    if not reports:
        return NO_REPORTS
    return "\n".join(
        f"{report.id}. {report.title} (by the {report.author}, {report.time:%Y-%m-%d})"
        for report in reports
    )


def report_text(report: ReportShown) -> str:
    """``report`` as ``read_report`` answers: its title as a heading, then its body."""
    return f"# {report.title}\n\n{report.body}"
