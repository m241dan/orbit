from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, TypeIs, assert_never

from orbit.protocol import (
    Catalog,
    CommandAccepted,
    CommandRefused,
    Connected,
    Ended,
    Event,
    EventEnvelope,
    HandshakeFailed,
    LinkState,
    Reconnecting,
    Stopped,
    TokenRefused,
)
from orbit.wording import strip_controls

CLOSED = "The connection to orbit closed."

INTERRUPTED_EXIT: Final = 130

type Item = EventEnvelope | LinkState | None


@dataclass(frozen=True)
class Failed:
    message: str


def is_item(item: object) -> TypeIs[Item]:
    return item is None or isinstance(item, EventEnvelope | LinkState)


def pick_item[T](
    item: Item, pick: Callable[[Event], T | Failed | None], closed: str = CLOSED
) -> T | Failed | None:
    if item is None:
        return Failed(closed)
    return pick(item.payload) if isinstance(item, EventEnvelope) else fail_link(item)


def fail_link(link: LinkState) -> Failed | None:
    failure = word_link_failure(link)
    return None if failure is None else Failed(failure)


def word_link_failure(link: LinkState) -> str | None:
    match link:
        case Connected() | Reconnecting() | Stopped():
            return None
        case TokenRefused(message=message) | HandshakeFailed(message=message):
            return message
        case Ended(url=url, reason=reason):
            because = f": {reason}." if reason else "."
            return f"The connection to orbit at {url} ended{because}"
        case _:
            assert_never(link)


def word_link_loss(link: Reconnecting | Stopped) -> str:
    match link:
        case Stopped(url=url):
            return f"Orbit at {url} is shutting down."
        case Reconnecting(url=url):
            return f"Can't reach orbit at {url}."
        case _:
            assert_never(link)


def pick_catalog(event: Event, hello_id: str) -> Catalog | Failed | None:
    if isinstance(event, Catalog):
        return event
    return pick_refusal(event, hello_id)


def pick_refusal(event: Event, command_id: str) -> Failed | None:
    if isinstance(event, CommandRefused) and event.command_id == command_id:
        return Failed(strip_controls(event.message))
    return None


def pick_answer[T](
    event: Event, command_id: str, answer: Callable[[CommandAccepted], T]
) -> T | Failed | None:
    if isinstance(event, CommandAccepted) and event.command_id == command_id:
        return answer(event)
    return pick_refusal(event, command_id)
