"""The wording the backend and the frontends share: words joined as `a, b and c` or `a, b or c`,
what releasing merge holds leaves undone, what is said when no verification steps are
configured, and text from outside cleaned of control characters."""

import pytest

from orbit.agent.domain.merge_holds import word_released
from orbit.tui.view.confirm import release_message
from orbit.wording import (
    NO_STEPS_NOTE,
    join_in_words,
    strip_controls,
    word_undone,
    word_unfixed,
    word_unpassed,
)


@pytest.mark.parametrize(
    ("words", "joined"),
    [
        ((), ""),
        (("a",), "a"),
        (("a", "b"), "a and b"),
        (("a", "b", "c"), "a, b and c"),
        (("a", "b", "c", "d"), "a, b, c and d"),
    ],
)
def test_join_in_words_joins_the_last_with_and_and_the_rest_with_commas(
    words: tuple[str, ...], joined: str
) -> None:
    assert join_in_words(words) == joined


@pytest.mark.parametrize(
    ("words", "joined"),
    [
        ((), ""),
        (("a",), "a"),
        (("a", "b"), "a or b"),
        (("a", "b", "c"), "a, b or c"),
    ],
)
def test_join_in_words_with_or_joins_the_last_with_or_and_the_rest_with_commas(
    words: tuple[str, ...], joined: str
) -> None:
    assert join_in_words(words, conjunction="or") == joined


@pytest.mark.parametrize(
    ("sets", "worded"),
    [
        (("stress",), "stress hasn't passed"),
        (("stress", "soak"), "stress and soak haven't passed"),
        (("stress", "soak", "fuzz"), "stress, soak and fuzz haven't passed"),
    ],
)
def test_word_unpassed_agrees_with_one_set_or_several(sets: tuple[str, ...], worded: str) -> None:
    assert word_unpassed(sets) == worded


@pytest.mark.parametrize(
    ("lenses", "worded"),
    [
        (("bugs-reviewer",), "the finding from bugs-reviewer isn't fixed"),
        (("a", "b"), "the findings from a and b aren't fixed"),
        (("a", "b", "c"), "the findings from a, b and c aren't fixed"),
    ],
)
def test_word_unfixed_agrees_with_one_lens_or_several(lenses: tuple[str, ...], worded: str) -> None:
    assert word_unfixed(lenses) == worded


@pytest.mark.parametrize(
    ("sets", "lenses", "worded"),
    [
        (("stress",), (), "stress hasn't passed"),
        (("stress", "soak"), (), "stress and soak haven't passed"),
        ((), ("bugs-reviewer",), "the finding from bugs-reviewer isn't fixed"),
        ((), ("a", "b", "c"), "the findings from a, b and c aren't fixed"),
        (
            ("stress",),
            ("bugs-reviewer",),
            "stress hasn't passed and the finding from bugs-reviewer isn't fixed",
        ),
        (
            ("stress", "soak"),
            ("a", "b", "c"),
            "stress and soak haven't passed and the findings from a, b and c aren't fixed",
        ),
    ],
)
def test_word_undone_joins_the_unpassed_sets_and_the_unfixed_findings_with_and(
    sets: tuple[str, ...], lenses: tuple[str, ...], worded: str
) -> None:
    assert word_undone(sets, lenses) == worded


@pytest.mark.parametrize(
    ("sets", "lenses"),
    [
        (("stress",), ()),
        (("stress", "soak"), ()),
        ((), ("bugs-reviewer",)),
        (("stress", "soak"), ("a", "b", "c")),
    ],
)
def test_the_confirmation_and_the_notice_word_a_release_the_same(
    sets: tuple[str, ...], lenses: tuple[str, ...]
) -> None:
    undone = word_undone(sets, lenses)
    assert release_message(sets, lenses) == f"{undone}."
    assert word_released(sets, lenses) == f"Merges resumed by hand; {undone}."


def test_no_steps_note_says_to_set_steps_up_with_the_planner() -> None:
    assert NO_STEPS_NOTE == "No verification steps — work with the planner to set them up."


@pytest.mark.parametrize(
    ("text", "stripped"),
    [
        ("bad\x1b]52;c;aGk=\x07 news", "bad]52;c;aGk= news"),
        ("\x1b[2K\x1b[1ALanded", "[2K[1ALanded"),
        ("csi\x9b2J and nul\x00 and del\x7f", "csi2J and nul and del"),
        ("next\x85line", "nextline"),
    ],
)
def test_strip_controls_drops_c0_and_c1_control_characters(text: str, stripped: str) -> None:
    assert strip_controls(text) == stripped


def test_strip_controls_turns_line_breaks_and_tabs_into_spaces() -> None:
    assert strip_controls("one\ntwo\r\nthree\tfour\vfive\fsix") == "one two  three four five six"


def test_strip_controls_keeps_printable_unicode() -> None:
    text = "Writing the overview… — ünïcode ✓"
    assert strip_controls(text) == text
