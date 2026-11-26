"""When the planner hears of a change to its depth: nothing before its conversation's first
prompt, nor for the depth it last heard; a newer change replaces a note no prompt has carried
yet, in its place among the notes, and a change back drops it. A fresh conversation hears no
such note."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from itertools import product
from typing import get_args

from orbit.agent.domain.roles import word_depth_note
from orbit.protocol import PlannerDepth


@dataclass(frozen=True)
class DepthNotes:
    """What the planner has heard of its depth: ``heard``, the depth it was last prompted at,
    none before its conversation's first prompt, and ``pending``, the note of a change from it
    no prompt has carried yet, if there's one."""

    heard: PlannerDepth | None = None
    pending: str | None = None


def change_depth(notes: DepthNotes, depth: PlannerDepth) -> DepthNotes:
    """``notes`` once the planner asks at ``depth``: pending the note of a change from the depth
    it heard, in place of any pending; nothing pending before its first prompt, or once
    ``depth`` is the one it heard."""
    heard = notes.heard
    pending = None if heard is None or heard == depth else word_depth_note(heard, depth)
    return replace(notes, pending=pending)


def hear_depth(notes: DepthNotes, depth: PlannerDepth) -> DepthNotes:
    """``notes`` once a prompt at ``depth`` carries the pending note: ``depth`` heard, nothing
    pending."""
    return replace(notes, heard=depth, pending=None)


def place_depth_note(
    notes: Sequence[str], before: DepthNotes, after: DepthNotes
) -> tuple[str, ...]:
    """``notes`` with ``before``'s pending note, one of them if there's one, replaced in its
    place by ``after``'s, or dropped without it; without one before, ``after``'s, if there's
    one, is added last."""
    added = () if after.pending is None else (after.pending,)
    if before.pending is None:
        return (*notes, *added)
    at = list(notes).index(before.pending)
    return (*notes[:at], *added, *notes[at + 1 :])


def restore_depth_notes(notes: Sequence[str], in_effect: PlannerDepth) -> DepthNotes:
    """What a restored planner conversation still to hear ``notes`` has heard of its depth: the
    note of a change to its depth among them pending, if there's one, having heard the depth
    that note changes from, else ``in_effect``, the depth the restored session asks at, as a
    note says it heard another."""
    changes = [
        DepthNotes(heard, note) for note in notes if (heard := _find_changed_from(note)) is not None
    ]
    return changes[-1] if changes else DepthNotes(in_effect)


def drop_depth_notes(notes: Sequence[str]) -> tuple[str, ...]:
    """``notes`` without those of a change to the planner's depth, in order, for a fresh
    conversation, which hears its depth from its instructions."""
    return tuple(note for note in notes if _find_changed_from(note) is None)


def _find_changed_from(note: str) -> PlannerDepth | None:
    """The depth ``note`` says the planner's changed from, if it's the note of such a change."""
    return next(
        (
            heard
            for heard, depth in product(get_args(PlannerDepth), repeat=2)
            if word_depth_note(heard, depth) == note
        ),
        None,
    )
