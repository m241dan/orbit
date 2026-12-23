from collections.abc import Sequence
from dataclasses import dataclass, replace

from pydantic import ConfigDict

from orbit.agent.domain.roles import word_depth_note
from orbit.protocol import PlannerDepth


@dataclass(frozen=True)
class DepthNotes:
    __pydantic_config__ = ConfigDict(extra="forbid")

    heard: PlannerDepth | None = None
    pending: str | None = None


@dataclass(frozen=True)
class PlannerNotes:
    notes: tuple[str, ...] = ()
    depth: DepthNotes = DepthNotes()


NOTHING_HEARD = DepthNotes()

NO_PLANNER_NOTES = PlannerNotes()


def change_depth(notes: DepthNotes, depth: PlannerDepth) -> DepthNotes:
    heard = notes.heard
    pending = None if heard is None or heard == depth else word_depth_note(heard, depth)
    return replace(notes, pending=pending)


def hear_depth(notes: DepthNotes, depth: PlannerDepth) -> DepthNotes:
    return replace(notes, heard=depth, pending=None)


def place_depth_note(
    notes: Sequence[str], before: DepthNotes, after: DepthNotes
) -> tuple[str, ...]:
    """The ``notes`` with ``before``'s pending note, which they must hold, replaced in its place
    by ``after``'s, or dropped without one; without one before, ``after``'s is added last."""
    added = () if after.pending is None else (after.pending,)
    if before.pending is None:
        return (*notes, *added)
    at = list(notes).index(before.pending)
    return (*notes[:at], *added, *notes[at + 1 :])


def restore_depth_notes(saved: DepthNotes, in_effect: PlannerDepth) -> DepthNotes:
    return saved if saved.heard is not None else DepthNotes(in_effect)


def drop_depth_notes(notes: Sequence[str], *unheard: DepthNotes) -> tuple[str, ...]:
    pending = {depth_notes.pending for depth_notes in unheard}
    return tuple(note for note in notes if note not in pending)
