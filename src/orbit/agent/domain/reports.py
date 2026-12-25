from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.tool_arguments import read_text
from orbit.protocol import LARGEST_REPORT_ID, ReportShown, ReportSummary

MAX_REPORT_BODY_BYTES = 200 * 1024

TOO_LARGE = "That report is over 200 KB; summarise it and keep only the essential output."
NO_TITLE = "A report needs a title."
NO_REPORTS = "There are no reports yet."
NO_ID = "Name the report by the id list_reports gives it."


@dataclass(frozen=True)
class NewReport:
    title: str
    body: str
    author: str
    session_id: str
    at: datetime


def read_new_report(arguments: Mapping[str, Any]) -> tuple[str, str] | ArgumentsRefused:
    title, body = read_text(arguments, "title").strip(), read_text(arguments, "body")
    if not title:
        return ArgumentsRefused(NO_TITLE)
    if len(body.encode()) > MAX_REPORT_BODY_BYTES:
        return ArgumentsRefused(TOO_LARGE)
    return title, body


def saved_note(report_id: int) -> str:
    return f"Saved report {report_id}."


def unknown_report(report_id: int) -> str:
    return f"There's no report {report_id}."


def read_report_id(arguments: Mapping[str, Any]) -> int | ArgumentsRefused:
    given = arguments.get("id")
    value = _digits(given.strip()) if isinstance(given, str) else given
    if isinstance(value, int) and not isinstance(value, bool) and value <= LARGEST_REPORT_ID:
        return value
    return ArgumentsRefused(NO_ID)


def _digits(text: str) -> int | None:
    if text.isascii() and text.isdigit() and len(text) <= len(str(LARGEST_REPORT_ID)):
        return int(text)
    return None


def report_list(reports: Sequence[ReportSummary]) -> str:
    if not reports:
        return NO_REPORTS
    return "\n".join(
        f"{report.id}. {report.title} (by the {report.author}, {report.time:%Y-%m-%d})"
        for report in reports
    )


def report_text(report: ReportShown) -> str:
    return f"# {report.title}\n\n{report.body}"
