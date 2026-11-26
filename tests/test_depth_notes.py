"""When the planner hears of a change to its depth: no note before its first prompt or for the
depth it last heard, a newer change replacing a pending note in its place, a change back
dropping it, and a prompt carrying it."""

import pytest

from orbit.agent.domain.depth_notes import (
    DepthNotes,
    change_depth,
    drop_depth_notes,
    hear_depth,
    place_depth_note,
    restore_depth_notes,
)
from orbit.agent.domain.roles import word_depth_note
from orbit.protocol import PlannerDepth

TO_PRODUCT = word_depth_note("behaviour", "product")
TO_TECHNICAL = word_depth_note("behaviour", "technical")


@pytest.mark.parametrize(
    ("before", "depth", "expected"),
    [
        (DepthNotes(), "product", DepthNotes()),
        (DepthNotes("behaviour"), "behaviour", DepthNotes("behaviour")),
        (DepthNotes("behaviour"), "product", DepthNotes("behaviour", TO_PRODUCT)),
        (DepthNotes("behaviour", TO_PRODUCT), "technical", DepthNotes("behaviour", TO_TECHNICAL)),
        (DepthNotes("behaviour", TO_PRODUCT), "behaviour", DepthNotes("behaviour")),
    ],
    ids=[
        "before the first prompt",
        "to the depth heard",
        "away from the depth heard",
        "a newer change",
        "a change back",
    ],
)
def test_a_change_of_depth_leaves_the_note_the_planner_is_still_to_hear(
    before: DepthNotes, depth: PlannerDepth, expected: DepthNotes
) -> None:
    assert change_depth(before, depth) == expected


@pytest.mark.parametrize(
    "before",
    [DepthNotes(), DepthNotes("behaviour"), DepthNotes("behaviour", TO_PRODUCT)],
    ids=["before the first prompt", "nothing pending", "a note pending"],
)
def test_a_prompt_carries_the_pending_note_and_records_the_depth_heard(
    before: DepthNotes,
) -> None:
    assert hear_depth(before, "product") == DepthNotes("product")


@pytest.mark.parametrize(
    ("notes", "before", "after", "expected"),
    [
        (("a", "b"), DepthNotes(), DepthNotes(), ("a", "b")),
        (("a",), DepthNotes("behaviour"), DepthNotes("behaviour", TO_PRODUCT), ("a", TO_PRODUCT)),
        (
            ("a", TO_PRODUCT, "b"),
            DepthNotes("behaviour", TO_PRODUCT),
            DepthNotes("behaviour", TO_TECHNICAL),
            ("a", TO_TECHNICAL, "b"),
        ),
        (
            ("a", TO_PRODUCT, "b"),
            DepthNotes("behaviour", TO_PRODUCT),
            DepthNotes("behaviour"),
            ("a", "b"),
        ),
    ],
    ids=["no note either side", "a new note", "a newer note", "a note dropped"],
)
def test_the_pending_note_takes_its_place_among_the_notes(
    notes: tuple[str, ...], before: DepthNotes, after: DepthNotes, expected: tuple[str, ...]
) -> None:
    assert place_depth_note(notes, before, after) == expected


@pytest.mark.parametrize(
    ("saved", "expected"),
    [
        (DepthNotes(), DepthNotes("product")),
        (DepthNotes("technical"), DepthNotes("technical")),
        (DepthNotes("technical", "Changed."), DepthNotes("technical", "Changed.")),
    ],
    ids=["heard unknown", "heard a depth", "a note pending"],
)
def test_a_restored_planner_has_heard_what_it_saved_else_the_depth_in_effect(
    saved: DepthNotes, expected: DepthNotes
) -> None:
    assert restore_depth_notes(saved, "product") == expected


MOVED = ("Record moved.", "Steps changed.")
"""Notes other than those of a change to the planner's depth."""


@pytest.mark.parametrize(
    ("notes", "unheard", "expected"),
    [
        ((), (), ()),
        (MOVED, (DepthNotes("behaviour"),), MOVED),
        (
            ("Record moved.", TO_PRODUCT, "Steps changed."),
            (DepthNotes("behaviour", TO_PRODUCT),),
            MOVED,
        ),
        (
            (TO_PRODUCT, "Record moved.", TO_TECHNICAL, "Steps changed."),
            (DepthNotes("behaviour", TO_PRODUCT), DepthNotes("behaviour", TO_TECHNICAL)),
            MOVED,
        ),
        (("Record moved.", TO_PRODUCT), (DepthNotes("behaviour"),), ("Record moved.", TO_PRODUCT)),
    ],
    ids=["no notes", "nothing pending", "a note pending", "two pending", "worded so, not pending"],
)
def test_a_fresh_planner_hears_the_notes_but_the_pending_ones_of_a_change_to_its_depth(
    notes: tuple[str, ...], unheard: tuple[DepthNotes, ...], expected: tuple[str, ...]
) -> None:
    assert drop_depth_notes(notes, *unheard) == expected
