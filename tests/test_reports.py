from datetime import UTC, datetime
from typing import Any

import pytest

from orbit.agent.domain.refusals import ArgumentsRefused
from orbit.agent.domain.reports import (
    MAX_REPORT_BODY_BYTES,
    NO_ID,
    NO_REPORTS,
    NO_TITLE,
    TOO_LARGE,
    read_new_report,
    read_report_id,
    report_list,
    report_text,
    saved_note,
    unknown_report,
)
from orbit.protocol import ReportShown, ReportSummary

WHEN = datetime(2026, 10, 25, 12, 0, tzinfo=UTC)
REFUSED_ID = ArgumentsRefused(NO_ID)


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        (
            {"title": " Timings ", "body": "x" * MAX_REPORT_BODY_BYTES},
            ("Timings", "x" * MAX_REPORT_BODY_BYTES),
        ),
        ({"title": "Timings"}, ("Timings", "")),
        ({"title": 7, "body": 8}, ("7", "8")),
        ({"title": "Timings", "body": "x" * (300 * 1024)}, ArgumentsRefused(TOO_LARGE)),
        (
            {"title": "Timings", "body": "é" * (MAX_REPORT_BODY_BYTES // 2 + 1)},
            ArgumentsRefused(TOO_LARGE),
        ),
        ({"title": "", "body": "body"}, ArgumentsRefused(NO_TITLE)),
        ({"title": "   ", "body": "body"}, ArgumentsRefused(NO_TITLE)),
        ({"body": "body"}, ArgumentsRefused(NO_TITLE)),
    ],
)
def test_a_new_report_is_its_stripped_title_and_body_unless_refused(
    arguments: dict[str, Any], expected: tuple[str, str] | ArgumentsRefused
) -> None:
    assert read_new_report(arguments) == expected


def test_the_refusals_of_a_new_report_keep_their_wording() -> None:
    assert TOO_LARGE == (
        "That report is over 200 KB; summarise it and keep only the essential output."
    )
    assert NO_TITLE == "A report needs a title."


def test_the_saved_note_names_the_id() -> None:
    assert saved_note(3) == "Saved report 3."


def test_an_unknown_report_is_named() -> None:
    assert unknown_report(7) == "There's no report 7."


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ({"id": 2}, 2),
        ({"id": " 12 "}, 12),
        ({"id": "two"}, REFUSED_ID),
        ({"id": True}, REFUSED_ID),
        ({"id": 2.0}, REFUSED_ID),
        ({}, REFUSED_ID),
        ({"id": 2**63 - 1}, 2**63 - 1),
        ({"id": 2**63}, REFUSED_ID),
        ({"id": "99999999999999999999"}, REFUSED_ID),
        ({"id": "9" * 5000}, REFUSED_ID),
        ({"id": "²"}, REFUSED_ID),
        ({"id": "①"}, REFUSED_ID),
    ],
)
def test_a_report_id_is_a_whole_number_or_its_digits(
    arguments: dict[str, Any], expected: int | ArgumentsRefused
) -> None:
    assert read_report_id(arguments) == expected


def test_reports_are_listed_a_line_each_with_id_title_author_and_date() -> None:
    reports = (
        ReportSummary(id=2, title="Memory", author="planner", time=WHEN),
        ReportSummary(id=1, title="Timings", author="experimenter", time=WHEN),
    )
    assert report_list(reports) == (
        "2. Memory (by the planner, 2026-10-25)\n1. Timings (by the experimenter, 2026-10-25)"
    )


def test_no_reports_are_listed_as_a_note() -> None:
    assert report_list(()) == NO_REPORTS


def test_a_report_reads_as_its_title_then_its_body() -> None:
    report = ReportShown(id=1, title="Timings", body="It took 3s.", author="planner", time=WHEN)
    assert report_text(report) == "# Timings\n\nIt took 3s."
