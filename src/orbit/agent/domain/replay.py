from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import accumulate

from orbit.protocol import (
    UNREPLAYED_EVENT_TYPES,
    AgentStarted,
    ApprovalRequested,
    ConsultationAnswered,
    ConsultationAsked,
    ConversationReset,
    Event,
    EventEnvelope,
    MessageSent,
    encode,
)

ROLE_NAMING_FIELDS: Mapping[str, str] = {
    kind.model_fields["type"].default: field
    for kind, field in (
        (AgentStarted, "role"),
        (MessageSent, "agent"),
        (ConversationReset, "agent"),
        (ConsultationAsked, "asker"),
        (ConsultationAnswered, "asker"),
        (ApprovalRequested, "asker"),
    )
}


@dataclass(frozen=True)
class PageLimit:
    """At most ``count`` events, together at most ``size`` bytes of logged JSON, but always one."""

    count: int
    size: int


@dataclass(frozen=True)
class Newest[T]:
    """The ``kept`` items, newest first, and whether an item beyond them was read."""

    kept: tuple[T, ...]
    more: bool


@dataclass(frozen=True)
class LogBounds:
    first_seq: int | None
    others_seq: int
    own_seq: int | None


@dataclass(frozen=True)
class PagedRole:
    """None of a role's events comes before ``first_seq``, and it has none when that's ``None``."""

    name: str
    agent_ids: frozenset[str]
    first_seq: int | None


@dataclass(frozen=True)
class LogPage:
    """A page of a role's events may hold fewer than asked, or none, and still have a
    ``resume_seq``, when the log's reading stopped short of them."""

    events: tuple[EventEnvelope, ...]
    resume_seq: int | None = None

    @property
    def more(self) -> bool:
        return self.resume_seq is not None


def can_replay(since: int, last_seq: int, bounds: LogBounds) -> bool:
    if since > last_seq or bounds.others_seq > since:
        return False
    if bounds.own_seq is None or bounds.own_seq <= bounds.others_seq:
        return False
    return bounds.first_seq is None or since >= bounds.first_seq - 1


def pending_bounds(
    bounds: LogBounds,
    session_id: str,
    since: int,
    pending: Sequence[tuple[str, EventEnvelope]],
) -> LogBounds:
    own = [envelope.seq for session, envelope in pending if session == session_id]
    others = [envelope.seq for session, envelope in pending if session != session_id]
    return LogBounds(
        first_seq=min([*_listed(bounds.first_seq), *own], default=None),
        others_seq=max([bounds.others_seq, *others]),
        own_seq=max([*_listed(bounds.own_seq), *_up_to(own, since)], default=None),
    )


def _listed(seq: int | None) -> list[int]:
    return [] if seq is None else [seq]


def _up_to(seqs: Sequence[int], since: int) -> list[int]:
    return [seq for seq in seqs if seq <= since]


def in_order(envelopes: Sequence[EventEnvelope]) -> list[EventEnvelope]:
    by_seq = {envelope.seq: envelope for envelope in envelopes}
    return [by_seq[seq] for seq in sorted(by_seq)]


def shown(envelopes: Sequence[EventEnvelope]) -> list[EventEnvelope]:
    return [
        envelope for envelope in envelopes if envelope.payload.type not in UNREPLAYED_EVENT_TYPES
    ]


def measure_event(envelope: EventEnvelope) -> int:
    return len(encode(envelope).encode())


def keep_newest(envelopes: Sequence[EventEnvelope], limit: PageLimit) -> list[EventEnvelope]:
    """The newest of ``envelopes``, which must be in order, within ``limit``, in order."""
    newest = take_newest(reversed(envelopes), measure_event, limit)
    return list(reversed(newest.kept))


def take_newest[T](items: Iterable[T], measure: Callable[[T], int], limit: PageLimit) -> Newest[T]:
    """The first of ``items``, given newest first, that fit ``limit`` with each item's size from
    ``measure``, reading no further than the first item it doesn't keep."""
    read = list(_read_until_refused(_mark_fits(items, measure, limit)))
    kept = tuple(item for item, fits in read if fits)
    return Newest(kept, len(read) > len(kept))


def _mark_fits[T](
    items: Iterable[T], measure: Callable[[T], int], limit: PageLimit
) -> Iterator[tuple[T, bool]]:
    measured = ((item, measure(item)) for item in items)
    totals = accumulate(measured, lambda before, pair: (pair[0], before[1] + pair[1]))
    return (
        (item, place < limit.count and (place == 0 or total <= limit.size))
        for place, (item, total) in enumerate(totals)
    )


def _read_until_refused[T](judged: Iterator[tuple[T, bool]]) -> Iterator[tuple[T, bool]]:
    for item, fits in judged:
        yield item, fits
        if not fits:
            return


def select_paged_role_events(
    envelopes: Sequence[EventEnvelope], role: PagedRole
) -> list[EventEnvelope]:
    agent_ids = role.agent_ids | find_role_agent_ids(envelopes, role.name)
    return select_role_events(envelopes, role.name, agent_ids)


def join_page(
    page: LogPage, unwritten: Sequence[EventEnvelope], before_seq: int, limit: PageLimit
) -> LogPage:
    floor = 0 if page.resume_seq is None else page.resume_seq
    found = in_order(shown([*page.events, *unwritten]))
    earlier = [envelope for envelope in found if floor <= envelope.seq < before_seq]
    kept = keep_newest(earlier, limit)
    return LogPage(tuple(kept), kept[0].seq if len(kept) < len(earlier) else page.resume_seq)


def find_paged_role(envelopes: Sequence[EventEnvelope], role: str) -> PagedRole:
    named = [envelope.seq for envelope in envelopes if _find_named_role(envelope.payload) == role]
    return PagedRole(role, find_role_agent_ids(envelopes, role), min(named, default=None))


def join_paged_roles(logged: PagedRole, unwritten: PagedRole) -> PagedRole:
    first = min([*_listed(logged.first_seq), *_listed(unwritten.first_seq)], default=None)
    return PagedRole(logged.name, logged.agent_ids | unwritten.agent_ids, first)


def find_role_agent_ids(envelopes: Sequence[EventEnvelope], role: str) -> frozenset[str]:
    return frozenset(
        envelope.payload.agent_id
        for envelope in envelopes
        if isinstance(envelope.payload, AgentStarted) and envelope.payload.role == role
    )


def select_role_events(
    envelopes: Sequence[EventEnvelope], role: str, agent_ids: frozenset[str]
) -> list[EventEnvelope]:
    return [
        envelope
        for envelope in envelopes
        if getattr(envelope.payload, "agent_id", None) in agent_ids
        or _find_named_role(envelope.payload) == role
    ]


def _find_named_role(event: Event) -> str | None:
    field = ROLE_NAMING_FIELDS.get(event.type)
    return None if field is None else str(getattr(event, field))
