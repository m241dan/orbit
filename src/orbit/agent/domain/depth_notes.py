"""When the planner hears of a change to its depth: nothing before its conversation's first
prompt, nor for the depth it last heard; a newer change replaces a note no prompt has carried
yet, in its place among the notes, and a change back drops it. A fresh conversation hears no
such note."""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from pydantic import ConfigDict

from orbit.agent.domain.roles import word_depth_note
from orbit.protocol import PlannerDepth


@dataclass(frozen=True)
class DepthNotes:
    """What the planner has heard of its depth: ``heard``, the depth it was last prompted at,
    none before its conversation's first prompt, and ``pending``, the note of a change from it
    no prompt has carried yet, if there's one, which only a planner that heard a depth has. A
    session saves it as it is, and reads back no other key."""

    __pydantic_config__ = ConfigDict(extra="forbid")

    heard: PlannerDepth | None = None
    pending: str | None = None


@dataclass(frozen=True)
class PlannerNotes:
    """What the planner is still to hear: its ``notes``, in order, and ``depth``, what it has
    heard of its depth, whose pending note, if there's one, is among them."""

    notes: tuple[str, ...] = ()
    depth: DepthNotes = DepthNotes()


NOTHING_HEARD = DepthNotes()
"""What a planner has heard of its depth before its conversation's first prompt: nothing."""

NO_PLANNER_NOTES = PlannerNotes()
"""What a planner told nothing is still to hear: nothing, of its depth either."""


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


def restore_depth_notes(saved: DepthNotes, in_effect: PlannerDepth) -> DepthNotes:
    """What a restored planner conversation has heard of its depth: ``saved``, what it had heard
    as its session was saved, its pending note with it; else, saved having heard none, as a
    session saved before what its planner heard was, ``in_effect``, the depth the restored session
    asks at."""
    return saved if saved.heard is not None else DepthNotes(in_effect)


def drop_depth_notes(notes: Sequence[str], *unheard: DepthNotes) -> tuple[str, ...]:
    """``notes`` without the pending note of each of ``unheard``, the rest in order, for a fresh
    conversation, which hears its depth from its instructions."""
    pending = {depth_notes.pending for depth_notes in unheard}
    return tuple(note for note in notes if note not in pending)
