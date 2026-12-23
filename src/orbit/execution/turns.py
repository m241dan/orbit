import asyncio
from collections.abc import Callable, Coroutine
from typing import Any

from orbit.execution import ignore_change
from orbit.execution.cancelling import stop

type OnBusy = Callable[[bool], None]

type OnCrash = Callable[[BaseException], None]

type StartTask = Callable[[Coroutine[Any, Any, object]], asyncio.Task[object]]


class SlotBusy(Exception):
    def __init__(self, refusal: str) -> None:
        super().__init__(refusal)
        self.refusal = refusal


def crash_of(task: asyncio.Task[object]) -> BaseException | None:
    if task.cancelled():
        return None
    return task.exception()


class TurnSlot:
    """Runs one turn at a time; a second is refused with ``refusal``, unless the running turn has
    one of its own. ``on_busy`` and ``on_crash`` are called from a turn's done-callback, so
    neither may block; ``start_task`` makes a turn's task, in the context the caller chooses."""

    def __init__(
        self,
        refusal: str,
        on_busy: OnBusy,
        on_crash: OnCrash,
        start_task: StartTask = asyncio.create_task,
    ) -> None:
        self._refusal = refusal
        self._busy_refusal = refusal
        self._on_busy = on_busy
        self._on_crash = on_crash
        self._start_task = start_task
        self._turn: asyncio.Task[object] | None = None
        self.freed: Callable[[], None] = ignore_change

    @property
    def running(self) -> bool:
        return self._turn is not None and not self._turn.done()

    @property
    def turn(self) -> asyncio.Task[object] | None:
        return self._turn

    async def start(
        self, work: Coroutine[Any, Any, object], refusal: str | None = None
    ) -> asyncio.Task[object]:
        return self.begin(work, refusal)

    def begin(
        self, work: Coroutine[Any, Any, object], refusal: str | None = None
    ) -> asyncio.Task[object]:
        """Run ``work`` as the slot's turn and return it. Raises :class:`SlotBusy`, with the running
        turn's refusal, when a turn still runs, closing ``work``."""
        if self.running:
            work.close()
            raise SlotBusy(self._busy_refusal)
        self._busy_refusal = self._refusal if refusal is None else refusal
        turn = self._turn = self._start_task(work)
        turn.add_done_callback(self._ended)
        self._on_busy(True)
        return turn

    def cancel(self) -> bool:
        if self._turn is None or self._turn.done():
            return False
        self._turn.cancel()
        return True

    async def close(self) -> None:
        """Cancel the turn and wait for it to end; cancelled meanwhile, this is cancelled once it
        has."""
        turn = self._turn
        if turn is not None and not turn.done():
            await stop(turn)

    def _ended(self, turn: asyncio.Task[object]) -> None:
        crash = crash_of(turn)
        if crash is not None:
            self._on_crash(crash)
        if turn is self._turn:
            self._on_busy(False)
            self.freed()
