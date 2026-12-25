import asyncio
from dataclasses import dataclass, replace
from datetime import timedelta
from itertools import count

from orbit.agent.application.ports import ContainerScan, ProcessScanFailed
from orbit.agent.domain.check_reuse import (
    EMPTY_WINDOW,
    SCAN_FAILED,
    CheckRun,
    CheckTicket,
    CheckWindow,
    CompletionTicket,
    Reuse,
    ReuseStop,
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
    ProcessIdentity,
    ProcessScan,
    StartedCall,
    Unscanned,
    find_baseline_move,
    find_start_move,
    find_strays,
    is_scanned,
    word_strays,
)
from orbit.protocol import Event, ToolCallFinished, ToolCallStarted

COMPLETION_WAIT = timedelta(seconds=5)


@dataclass(frozen=True)
class TurnScan:
    scan: ContainerScan | None
    turn: int
    baseline: ProcessScan | None = None
    own_start: OwnStart = "awaited"
    opened_with: str | None = None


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

    async def find_strays(self) -> frozenset[ProcessIdentity] | Unscanned:
        """The processes the agent has left running beyond its baseline; unscanned when none was
        taken or a scan failed."""
        scan = self._scan
        if scan.baseline is None:
            return UNSCANNED
        return find_strays(scan.baseline, await _list_processes(scan))

    async def find_reuse(self, ticket: CompletionTicket, environment: str) -> Reuse | ReuseStop:
        """What the verification of the claim made by the ``complete_task`` call with ``ticket`` may
        count passes from, waiting up to :data:`COMPLETION_WAIT` for the stream to report that
        call's start and that of the call that took the baseline; why not if it doesn't, the
        baseline isn't known, or the agent left a process running."""
        scan = self._scan
        if not _has_scanned_baseline(scan):
            return _stop_unscanned(scan)
        try:
            async with asyncio.timeout(COMPLETION_WAIT.total_seconds()):
                await self._await_completion(ticket)
        except TimeoutError:
            return ReuseStop("completion_not_seen", "")
        waited = self._scan
        if not _has_scanned_baseline(waited):
            return _stop_unscanned(waited)
        return _check_strays(await self.find_strays(), Reuse(self._window, environment))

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
            return _refuse(scan, event.name)
        case _:
            return scan


def _refuse(scan: TurnScan, tool: str) -> TurnScan:
    opened_with = tool if scan.opened_with is None else scan.opened_with
    return replace(scan, baseline=UNSCANNED, opened_with=opened_with)


def _has_scanned_baseline(scan: TurnScan) -> bool:
    return scan.baseline is not None and is_scanned(scan.baseline)


def _stop_unscanned(scan: TurnScan) -> ReuseStop:
    return ReuseStop("no_baseline", "" if scan.opened_with is None else scan.opened_with)


def _check_strays(
    strays: frozenset[ProcessIdentity] | Unscanned, reuse: Reuse
) -> Reuse | ReuseStop:
    if not is_scanned(strays):
        return ReuseStop("no_baseline", SCAN_FAILED)
    if strays:
        return ReuseStop("strays", word_strays(strays))
    return reuse


async def _list_processes(scan: TurnScan) -> ProcessScan:
    if scan.scan is None:
        return UNSCANNED
    try:
        return await scan.scan()
    except ProcessScanFailed:
        return UNSCANNED


def _record_call(window: CheckWindow, event: Event) -> CheckWindow:
    match event:
        case ToolCallStarted(
            call_id=call_id, orbit_tool=orbit_tool, name=name, arguments=arguments
        ):
            return record_call_start(window, call_id, classify_call(orbit_tool, name, arguments))
        case ToolCallFinished(call_id=call_id):
            return record_call_finish(window, call_id)
        case _:
            return window
