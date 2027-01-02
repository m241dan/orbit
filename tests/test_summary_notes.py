from collections.abc import Sequence

import pytest

from orbit.agent.domain.summary_notes import NO_SUMMARY_NOTES, SummaryNotes, find_summary_notes


@pytest.mark.parametrize(
    ("summaries", "notes"),
    [
        (
            ("Add it\nConcern: retries aren't bounded",),
            SummaryNotes(concerns=("retries aren't bounded",)),
        ),
        (
            ("Add it\nInterface changed: login takes a token",),
            SummaryNotes(interface_changes=("login takes a token",)),
        ),
        (
            ("Add it\nInterface changed: login takes a token", "Fix it\nConcern: no docs"),
            SummaryNotes(("login takes a token",), ("no docs",)),
        ),
        (("Add it",), NO_SUMMARY_NOTES),
        ((), NO_SUMMARY_NOTES),
    ],
    ids=[
        "concerns only",
        "interface changes only",
        "both across summaries",
        "neither",
        "no summaries",
    ],
)
def test_summary_notes_hold_the_interface_changes_and_concerns_of_a_tasks_summaries(
    summaries: Sequence[str], notes: SummaryNotes
) -> None:
    assert find_summary_notes(summaries) == notes
