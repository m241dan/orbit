from collections.abc import Sequence

import pytest

from orbit.agent.domain.summary_lines import (
    CONCERN,
    MAX_CONCERN_CHARACTERS,
    MAX_CONCERNS,
    drop_concerns,
    find_concerns,
    find_marked_lines,
)
from orbit.wording import ELLIPSIS

MARK = "Note:"


@pytest.mark.parametrize(
    ("summary", "said"),
    [
        ("Did X\nNote: a thing", ("a thing",)),
        ("Did X", ()),
        ("", ()),
        ("Note: first\nDid X\nNote: second", ("first", "second")),
        ("Did X\n   Note: a thing", ("a thing",)),
        ("Did X\nNote:   ", ()),
        ("Did X\nNote:", ()),
        ("Did X, Note: a thing", ()),
        ("Did X\nnote: a thing", ()),
    ],
    ids=[
        "one line",
        "no line",
        "empty",
        "lines elsewhere in the summary",
        "leading spaces",
        "spaces after the marker",
        "nothing after the marker",
        "mid line",
        "lower case",
    ],
)
def test_marked_lines_are_the_text_after_each_line_starting_with_the_marker(
    summary: str, said: tuple[str, ...]
) -> None:
    assert find_marked_lines(summary, MARK) == said


LONG = "x" * (MAX_CONCERN_CHARACTERS + 1)
FITTING = "y" * MAX_CONCERN_CHARACTERS


@pytest.mark.parametrize(
    ("summaries", "concerns"),
    [
        (("Add the widget\nConcern: retries aren't bounded",), ("retries aren't bounded",)),
        (("Add the widget",), ()),
        ((), ()),
        (("Concern: a\nAdd it\n  Concern: b",), ("a", "b")),
        (("Add it\nConcern:   ",), ()),
        (("Add it\nConcern: a", "Fix it\nConcern: b\nConcern: a"), ("a", "b")),
        (
            ("Add it\n" + "\n".join(f"{CONCERN} c{number}" for number in range(MAX_CONCERNS + 2)),),
            tuple(f"c{number}" for number in range(MAX_CONCERNS)),
        ),
        (
            ("\n".join(f"{CONCERN} {letter}" for letter in "aabcdef"),),
            ("a", "b", "c", "d", "e"),
        ),
        ((f"{CONCERN} {LONG}",), (LONG[: MAX_CONCERN_CHARACTERS - len(ELLIPSIS)] + ELLIPSIS,)),
        ((f"{CONCERN} {FITTING}",), (FITTING,)),
    ],
    ids=[
        "one concern",
        "none",
        "no summaries",
        "before and after the subject",
        "blank concern",
        "repeats across claims",
        "more than five",
        "repeats not counted toward five",
        "over the character cap",
        "at the character cap",
    ],
)
def test_a_tasks_concerns_are_its_summaries_concern_lines_capped_cut_and_unrepeated(
    summaries: Sequence[str], concerns: tuple[str, ...]
) -> None:
    assert find_concerns(summaries) == concerns


def test_dropping_concerns_keeps_every_other_line_in_order() -> None:
    summary = "Concern: a\nAdd it\n  Concern: b\nInterface changed: x"
    assert drop_concerns(summary) == "Add it\nInterface changed: x"
