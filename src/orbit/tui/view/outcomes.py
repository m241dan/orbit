"""Following what the backend makes of the commands sent: what to do once each is accepted or
refused, by command id, or for only the latest of a kind where a newer one supersedes it."""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Final, Literal

from orbit.protocol import Command


def _nothing() -> None:
    """Does nothing, for an outcome nothing awaits."""


def _ignored(_code: str) -> None:
    """Does nothing with a refusal's code, when nothing awaits it."""


@dataclass(frozen=True)
class Awaited:
    """What to do once a command is ``accepted``, and once it's ``refused`` or isn't sent,
    after which ``why``, if given, takes the message saying why, in place of the conversation
    showing it, and ``code`` the refusal's code; when it ``supersedes``, it's awaited in place
    of any earlier command of its kind that does too."""

    accepted: Callable[[], None] = _nothing
    refused: Callable[[], None] = _nothing
    why: Callable[[str], None] | None = None
    code: Callable[[str], None] = _ignored
    supersedes: bool = False


@dataclass(frozen=True)
class Outcomes:
    """The commands whose outcome is ``awaited``, by command id, each with its kind and what
    awaits it, and those ``superseded`` by a newer one of their kind, whose outcome, once it
    arrives, is left out."""

    awaited: Mapping[str, tuple[str, Awaited]] = field(default_factory=dict)
    superseded: frozenset[str] = frozenset()


SUPERSEDED: Final = "superseded"
"""What settling a command superseded by a newer one of its kind gives, in place of what
awaited it."""

Settled = Awaited | Literal["superseded"] | None
"""What a command's outcome settles: what awaited it, :data:`SUPERSEDED`, or nothing."""


def _find_superseded(outcomes: Outcomes, kind: str, awaited: Awaited) -> frozenset[str]:
    """The ids of the commands of the ``kind`` in ``outcomes`` that a newer one awaited as
    ``awaited`` supersedes: the superseding ones, when it supersedes too."""
    if not awaited.supersedes:
        return frozenset()
    entries = outcomes.awaited.items()
    return frozenset(
        key for key, (other_kind, other) in entries if other.supersedes and other_kind == kind
    )


def awaiting(outcomes: Outcomes, command_id: str, kind: str, awaited: Awaited) -> Outcomes:
    """``outcomes`` also awaiting the outcome of ``command_id``, a command of the ``kind``, as
    ``awaited``; one that supersedes takes the place of any earlier superseding command of that
    kind, so only the latest counts, and the earlier is remembered as superseded."""
    dropped = _find_superseded(outcomes, kind, awaited)
    kept = {key: entry for key, entry in outcomes.awaited.items() if key not in dropped}
    return Outcomes({**kept, command_id: (kind, awaited)}, outcomes.superseded | dropped)


def settled(outcomes: Outcomes, command_id: str) -> tuple[Outcomes, Settled]:
    """``outcomes`` no longer awaiting or remembering ``command_id``, and what its outcome
    settles: what awaited it, :data:`SUPERSEDED` if a newer command took its place, or none
    when nothing does."""
    if command_id in outcomes.superseded:
        return replace(outcomes, superseded=outcomes.superseded - {command_id}), SUPERSEDED
    entry = outcomes.awaited.get(command_id)
    if entry is None:
        return outcomes, None
    rest = {key: other for key, other in outcomes.awaited.items() if key != command_id}
    return replace(outcomes, awaited=rest), entry[1]


Send = Callable[[Command, Awaited], Awaitable[object]]
"""Sends a command to the backend, awaiting its outcome as told; whatever it returns is
ignored."""
