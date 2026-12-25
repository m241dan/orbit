from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from orbit import __version__
from orbit.agent.application.failures import unexpected
from orbit.agent.domain.refusals import Refused, failed_to
from orbit.protocol import (
    INCOMPATIBLE,
    INTERNAL,
    INVALID,
    PROTOCOL_VERSION,
    Catalog,
    ErrorOccurred,
    Event,
    EventEnvelope,
    Hello,
    Notice,
    UsageChanged,
    Welcome,
    list_supported_versions,
)
from orbit.wording import NO_STEPS_NOTE, join_in_words, noun

HELLO_FIRST_MESSAGE = "Send Hello first."
HELLO_AGAIN_MESSAGE = "Hello was already received."

View = Callable[[str], Awaitable[None]]
"""Have the frontend view the session it's given and publish its snapshot to it. Raises
:class:`Refused` for a session there's none of."""


@dataclass(frozen=True)
class HandshakeParts:
    catalog: Callable[[], Awaitable[Catalog]]
    latest_usage: Callable[[], UsageChanged | None]
    last_seq: Callable[[], int]
    current_version: int = PROTOCOL_VERSION


@dataclass(frozen=True)
class HostGreeting:
    open_session: Callable[[], str]
    missed: Callable[[int], Awaitable[Sequence[EventEnvelope] | None]]
    workspace: str | None
    no_steps: Callable[[], bool]
    startup_notes: Sequence[str]
    leftovers: Callable[[], Awaitable[Sequence[str]]]
    start: Callable[[], None]
    closing: Callable[[], bool]


class Handshake:
    """Opens a stream: nothing but ``Hello`` is let through until it's welcomed, and the live
    events :meth:`deliver`\\ed while the frontend is being caught up are held and resent once it
    is, so it sees them in order."""

    def __init__(
        self,
        parts: HandshakeParts,
        greet: Callable[[Event], Awaitable[None]],
        resend: Callable[[EventEnvelope], None],
    ) -> None:
        self._parts = parts
        self._greet = greet
        self._resend = resend
        self._listening = False
        self._held: list[EventEnvelope] | None = None
        self._welcomed = False
        self._client_name: str | None = None
        self._protocol_version: int | None = None
        self._brief_tasks = False
        self._since: int | None = None
        self._greeted = False
        self._incompatible = False

    @property
    def welcomed(self) -> bool:
        return self._welcomed

    @property
    def client(self) -> str | None:
        return self._client_name

    @property
    def protocol_version(self) -> int | None:
        return self._protocol_version

    @property
    def brief_tasks(self) -> bool:
        return self._brief_tasks

    @property
    def greeted(self) -> bool:
        return self._greeted

    def leave(self) -> None:
        """Count the frontend attached to no session again, so its next ``Attach`` greets it anew,
        with a snapshot."""
        self._greeted = False
        self._since = None

    @property
    def listening(self) -> bool:
        """Whether the session's events are delivered to the frontend, from the moment it's
        attaching, so none falls between what it missed and the live ones."""
        return self._listening

    @property
    def held(self) -> int:
        return len(self._held or ())

    def deliver(self, envelope: EventEnvelope) -> None:
        if self._held is None:
            self._resend(envelope)
        else:
            self._held.append(envelope)

    @property
    def ended(self) -> bool:
        return self._incompatible

    def admit(self) -> None:
        if not self._welcomed:
            raise Refused(INVALID, HELLO_FIRST_MESSAGE)

    async def hello(self, hello: Hello, command_id: str) -> None:
        """Raises :class:`Refused` for a second Hello or a protocol version this orbit doesn't
        speak; a failure fetching the catalog propagates with no Welcome sent."""
        if self._welcomed:
            raise Refused(INVALID, HELLO_AGAIN_MESSAGE)
        supported = list_supported_versions(self._parts.current_version)
        if hello.protocol_version not in supported:
            self._incompatible = True
            raise Refused(INCOMPATIBLE, _word_unsupported(hello.protocol_version, supported))
        catalog = await self._parts.catalog()
        self._welcomed = True
        self._client_name = hello.client
        self._protocol_version = hello.protocol_version
        self._brief_tasks = hello.brief_tasks
        since = hello.since
        self._since = since if since is not None and since <= self._parts.last_seq() else None
        await self._greet(Welcome(command_id=command_id, server_version=__version__))
        await self._greet(catalog)

    async def join(self, greeting: HostGreeting, session: str, view: View) -> None:
        """Raises :class:`Refused`, changing nothing, for a session there's none of; a step that
        fails after the session is viewed is published as an ``internal`` error, and the steps after
        it still run."""
        opened = session == greeting.open_session()
        if not opened:
            await view(session)
        missed = await self._listen(greeting if opened else None)
        try:
            if opened:
                await self._attempt(lambda: self._catch_up(missed, lambda: view(session)))
            for step in self._steps(greeting):
                await self._attempt(step)
        finally:
            self._joined(greeting)

    def _joined(self, greeting: HostGreeting) -> None:
        self._release()
        self._greeted = True
        if not greeting.closing():
            greeting.start()

    async def _listen(self, opened: HostGreeting | None) -> Sequence[EventEnvelope] | None:
        self._listening = True
        self._held = []
        try:
            return None if opened is None else await self._missed(opened)
        except BaseException:
            self._listening = False
            self._held = None
            raise

    def _release(self) -> None:
        held, self._held = self._held or [], None
        for envelope in held:
            self._resend(envelope)

    async def _missed(self, greeting: HostGreeting) -> Sequence[EventEnvelope] | None:
        return None if self._since is None else await greeting.missed(self._since)

    async def _catch_up(
        self, missed: Sequence[EventEnvelope] | None, snapshot: Callable[[], Awaitable[None]]
    ) -> None:
        for envelope in missed or ():
            self._resend(envelope)
        self._release()
        if missed is None:
            await snapshot()

    def _steps(self, greeting: HostGreeting) -> list[Callable[[], Awaitable[None]]]:
        return [
            self._publish_usage,
            lambda: self._publish_notes(greeting),
            lambda: self._publish_leftovers(greeting),
        ]

    async def _attempt(self, step: Callable[[], Awaitable[None]]) -> None:
        try:
            await step()
        except Exception as exc:
            message = unexpected(failed_to("finish greeting the frontend", exc), exc)
            await self._greet(ErrorOccurred(code=INTERNAL, message=message))

    async def _publish_usage(self) -> None:
        latest = self._parts.latest_usage()
        if latest is not None:
            await self._greet(latest)

    async def _publish_notes(self, greeting: HostGreeting) -> None:
        for note in _notes(greeting):
            await self._greet(Notice(message=note))

    async def _publish_leftovers(self, greeting: HostGreeting) -> None:
        for note in await greeting.leftovers():
            await self._greet(Notice(message=note))


def _word_unsupported(version: int, supported: Sequence[int]) -> str:
    speaks = join_in_words([str(each) for each in supported])
    return (
        f"Protocol version {version} isn't supported; "
        f"this orbit speaks {noun(len(supported), 'version')} {speaks}."
    )


def _notes(greeting: HostGreeting) -> list[str]:
    workspace = greeting.workspace
    notes = [f"Workspace: {workspace}"] if workspace is not None else []
    if greeting.no_steps():
        notes.append(NO_STEPS_NOTE)
    return [*notes, *greeting.startup_notes]
