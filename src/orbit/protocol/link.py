from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

NOT_CONNECTED = "Not connected"


@dataclass(frozen=True)
class Connected:
    url: str


@dataclass(frozen=True)
class Reconnecting:
    """The link to ``url`` is down and being retried, since ``since``, a ``time.monotonic()``
    reading."""

    url: str
    since: float


@dataclass(frozen=True)
class Stopped:
    """The control plane at ``url`` said it was shutting down; the link is retried after it."""

    url: str


@dataclass(frozen=True)
class TokenRefused:
    """The control plane turned the token away, as ``message`` says; the link isn't retried."""

    message: str


@dataclass(frozen=True)
class Ended:
    """The connection to ``url`` ended, for ``reason``, in a way reconnecting would only repeat;
    the link isn't retried."""

    url: str
    reason: str


@dataclass(frozen=True)
class HandshakeFailed:
    """The connection to ``url`` can't be made safely as asked, as ``message`` says; the link isn't
    retried."""

    url: str
    message: str


LinkState = Connected | Reconnecting | Stopped | TokenRefused | Ended | HandshakeFailed


class NotConnected(Exception):
    def __init__(self) -> None:
        super().__init__(NOT_CONNECTED)


class Link(Protocol):
    def watch(self, changed: Callable[[LinkState], None]) -> None:
        """Have ``changed`` called with each state the link moves to."""
        ...
