import asyncio
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any

from orbit.agent.application.failures import unexpected
from orbit.agent.application.ports import Publish
from orbit.agent.domain.refusals import Refused, stopped_on
from orbit.execution import background, turns
from orbit.protocol import BUSY, INTERNAL, BusyChanged, BusyLane, ErrorOccurred, Event
from orbit.tracing import no_span


def _never() -> bool:
    return False


def _admit() -> None: ...


@dataclass(frozen=True)
class SessionGate:
    """What keeps work from starting; ``check`` raises :class:`Refused` while the session is halted.
    Each is asked afresh, as any may change across an ``await``."""

    halted: Callable[[], bool] = _never
    read_only: Callable[[], bool] = _never
    check: Callable[[], None] = _admit


OPEN_GATE = SessionGate()


def crash_report(lane: str, exc: BaseException) -> ErrorOccurred:
    message = unexpected(stopped_on(f"The {lane} lane", exc), exc)
    return ErrorOccurred(code=INTERNAL, message=message)


def _detached[T](work: Coroutine[Any, Any, T]) -> asyncio.Task[T]:
    with no_span():
        return asyncio.create_task(work)


class Background(background.Background):
    """A failure that escapes the work is reported once with ``publish``, and the work starts with
    no span current."""

    def __init__(self, name: str, publish: Publish) -> None:
        async def report(exc: Exception) -> None:
            await publish(crash_report(name, exc))

        super().__init__(report, _detached)


class TurnSlot(turns.TurnSlot):
    """A second turn is refused, as busy, with ``refusal``, unless the turn running has a refusal of
    its own. ``post`` must not block: a turn's end is reported from its done-callback."""

    def __init__(self, lane: BusyLane, refusal: str, post: Callable[[Event], None]) -> None:
        def show_busy(busy: bool) -> None:
            post(BusyChanged(busy=busy, lane=lane))

        def report(exc: BaseException) -> None:
            post(crash_report(lane, exc))

        super().__init__(refusal, show_busy, report, _detached)

    def begin(
        self, work: Coroutine[Any, Any, object], refusal: str | None = None
    ) -> asyncio.Task[object]:
        """Raises :class:`Refused`, as busy, with the running turn's refusal, after closing
        ``work``, when a turn still runs."""
        try:
            return super().begin(work, refusal)
        except turns.SlotBusy as busy:
            raise Refused(BUSY, busy.refusal) from None


class StoppableRun[T]:
    """A user's stop holds, cancelling each run as it starts, until :meth:`reset`: so a stop before
    a run begins still cancels it."""

    def __init__(self) -> None:
        self._stopped = False
        self._run: asyncio.Task[T] | None = None

    @property
    def stopped(self) -> bool:
        return self._stopped

    async def run_alone(self, run: Coroutine[Any, Any, T]) -> T:
        """What ``run`` returned; raises :class:`asyncio.CancelledError` when the user stops it,
        even before it starts."""
        task = asyncio.create_task(run)
        if self._stopped:
            task.cancel()
        self._run = task
        try:
            return await task
        finally:
            self._run = None

    def stop(self) -> None:
        self._stopped = True
        if self._run is not None:
            self._run.cancel()

    def reset(self) -> None:
        self._stopped = False
