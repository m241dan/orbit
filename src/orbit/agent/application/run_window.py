import asyncio
from dataclasses import dataclass, replace
from datetime import timedelta
from itertools import count

from orbit.agent.application.ports import ContainerScan, ProcessScanFailed
from orbit.agent.domain.check_reuse import (
    EMPTY_WINDOW,
    CheckRun,
    CheckTicket,
    CheckWindow,
    CompletionTicket,
    Reuse,
    admit_check_call,
    admit_completion_call,
    classify_call,
    is_completion_reported,
    record_call_finish,
    record_call_start,
    record_check_run,
    retire_check_call,
)
from orbit.agent.domain.stray_processes import (
    UNSCANNED,
    BaselineCall,
    OwnStart,
    ProcessCheck,
    ProcessScan,
    StartedCall,
    check_processes,
    find_baseline_move,
    find_start_move,
    is_scanned,
)
from orbit.protocol import Event, ToolCallFinished, ToolCallStarted

COMPLETION_WAIT = timedelta(seconds=5)


@dataclass(frozen=True)
class TurnScan:
    scan: ContainerScan | None
    turn: int
    baseline: ProcessScan | None = None
    own_start: OwnStart = "awaited"


class RunWindow:
    """Each turn scans its own container once started, the baseline retaken at the turn's first tool
    call of any kind and trusted only once the stream reports that call's own start before any
    foreign one; before a turn starts, or without a scanner, nothing is reused."""

    def __init__(self) -> None:
        self._window = EMPTY_WINDOW
        self._window_moved = asyncio.Event()
        self._turn_numbers = count()
        self._scan = TurnScan(None, next(self._turn_numbers))

    @property
    def window(self) -> CheckWindow:
        return self._window

    def see(self, event: Event) -> None:
        self._window = _record_call(self._window, event)
        self._scan = _see_start(self._scan, event)
        self._window_moved.set()

    def admit_check(self, step: str) -> CheckTicket:
        self._window, ticket = admit_check_call(self._window, step)
        return ticket

    def record(self, ticket: CheckTicket, run: CheckRun) -> None:
        """Attach ``run`` to the start of the ``run_check`` call with ``ticket``, or hold it until
        the stream reports that start."""
        self._window = record_check_run(self._window, ticket, run)

    def retire(self, ticket: CheckTicket) -> None:
        """Drop the start of the ``run_check`` call with ``ticket``, which won't run its step, so no
        later run of the step attaches to it."""
        self._window = retire_check_call(self._window, ticket)

    def admit_completion(self, summary: str | None) -> CompletionTicket:
        self._window, ticket = admit_completion_call(self._window, summary)
        return ticket

    def start_turn(self, scan: ContainerScan | None) -> None:
        """Scan the processes with ``scan`` from now on, the baseline dropped so the turn's first
        tool call takes it afresh."""
        self._scan = TurnScan(scan, next(self._turn_numbers))

    async def see_orbit_call(self) -> None:
        """Take the baseline at a call of one of Orbit's tools, before it's answered, if it's the
        first call of the turn."""
        await self._take_baseline("orbit")

    async def take_baseline(self) -> None:
        await self._take_baseline("get_task")

    async def check_processes(self) -> ProcessCheck:
        """Whether the agent has left processes running beyond its baseline; ``unknown`` when none
        was taken or a scan failed."""
        scan = self._scan
        if scan.baseline is None:
            return "unknown"
        return check_processes(scan.baseline, await _list_processes(scan))

    async def find_reuse(self, ticket: CompletionTicket, environment: str) -> Reuse | None:
        """What the verification of the claim made by the ``complete_task`` call with ``ticket`` may
        count passes from, waiting up to :data:`COMPLETION_WAIT` for the stream to report that
        call's start and that of the call that took the baseline; none if it doesn't, the baseline
        isn't known, or the agent left a process running."""
        baseline = self._scan.baseline
        if baseline is None or not is_scanned(baseline):
            return None
        try:
            async with asyncio.timeout(COMPLETION_WAIT.total_seconds()):
                await self._await_completion(ticket)
        except TimeoutError:
            return None
        if await self.check_processes() != "clear":
            return None
        return Reuse(self._window, environment)

    async def _await_completion(self, ticket: CompletionTicket) -> None:
        while not (
            is_completion_reported(self._window, ticket) and self._scan.own_start == "reported"
        ):
            self._window_moved.clear()
            await self._window_moved.wait()

    async def _take_baseline(self, call: BaselineCall) -> None:
        before = self._scan
        if before.baseline is not None or find_baseline_move(call) != "scan":
            return
        baseline = await _list_processes(before)
        now = self._scan
        if now.baseline is None and now.turn == before.turn:
            self._scan = replace(now, baseline=baseline)


def _see_start(scan: TurnScan, event: Event) -> TurnScan:
    if not isinstance(event, ToolCallStarted):
        return scan
    call: StartedCall = "foreign" if event.orbit_tool is None else "orbit"
    match find_start_move(call, scan.own_start, scan.baseline):
        case "report":
            return replace(scan, own_start="reported")
        case "refuse":
            return replace(scan, baseline=UNSCANNED)
        case _:
            return scan


async def _list_processes(scan: TurnScan) -> ProcessScan:
    if scan.scan is None:
        return UNSCANNED
    try:
        return await scan.scan()
    except ProcessScanFailed:
        return UNSCANNED


def _record_call(window: CheckWindow, event: Event) -> CheckWindow:
    match event:
        case ToolCallStarted(call_id=call_id, orbit_tool=orbit_tool, arguments=arguments):
            return record_call_start(window, call_id, classify_call(orbit_tool, arguments))
        case ToolCallFinished(call_id=call_id):
            return record_call_finish(window, call_id)
        case _:
            return window
