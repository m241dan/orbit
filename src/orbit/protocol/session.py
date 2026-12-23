from collections.abc import AsyncIterator
from typing import Protocol

from orbit.protocol.envelope import CommandEnvelope, EventEnvelope


class Session(Protocol):
    async def send(self, envelope: CommandEnvelope) -> None: ...

    def events(self) -> AsyncIterator[EventEnvelope]: ...

    async def close(self) -> None:
        """Stop any work in progress and release what the backend holds; the session is
        done afterwards."""
        ...


class SharedSession(Protocol):
    def connect(self) -> Session:
        """A new connection to the session, with its own event stream."""
        ...

    async def close(self) -> None:
        """Stop any work in progress, release what the backend holds and end every
        connection; the session is done afterwards."""
        ...
