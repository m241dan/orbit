from collections.abc import Callable
from dataclasses import dataclass

from orbit.protocol import PROTOCOL_VERSION, Event, EventEnvelope, HistoryPage, Snapshot

EventConversion = Callable[[Event], Event]
"""Turn an event into the form an app on the previous protocol version knows."""


def keep_event(event: Event) -> Event:
    return event


def convert_for_previous_version(event: Event, convert: EventConversion) -> Event:
    match event:
        case Snapshot():
            transcript = _convert_all(event.transcript, convert)
            return convert(event.model_copy(update={"transcript": transcript}))
        case HistoryPage():
            events = _convert_all(event.events, convert)
            return convert(event.model_copy(update={"events": events}))
        case _:
            return convert(event)


def _convert_all(
    envelopes: tuple[EventEnvelope, ...], convert: EventConversion
) -> tuple[EventEnvelope, ...]:
    return tuple(
        envelope.model_copy(update={"payload": convert(envelope.payload)}) for envelope in envelopes
    )


@dataclass(frozen=True)
class ProtocolSupport:
    """The protocol version a server speaks, ``current_version``, and how it ``convert``\\s an
    event for an app on the version before it."""

    current_version: int = PROTOCOL_VERSION
    convert: EventConversion = keep_event
