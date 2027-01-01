import asyncio
from collections.abc import Collection
from dataclasses import dataclass, replace
from functools import partial
from itertools import count

from orbit.agent.application.ports import ContainerScan, OwnProcessNote, ProcessScanFailed
from orbit.agent.domain.check_reuse import (
    COMPLETION_WAIT,
    EMPTY_WINDOW,
    CheckRun,
    CheckTicket,
    CheckWindow,
    CompletionTicket,
    Reuse,
    ReuseStop,
    admit_check_call,
    admit_completion_call,
    classify_call,
    decide_reuse,
    find_baseline_stop,
    is_completion_reported,
    record_call_finish,
    record_call_start,
    record_check_run,
    record_check_runs,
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
    find_opening_tool,
    find_start_move,
    find_strays,
)
from orbit.protocol import Event, ToolCallFinished, ToolCallStarted


@dataclass(frozen=True)
class TurnScan:
    scan: ContainerScan | None
    turn: int
    baseline: ProcessScan | None = None
    own_start: OwnStart = "awaited"
    opened_with: str | None = None
    own: frozenset[ProcessIdentity] = frozenset()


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

    def see(self, event: Event, read_only_tools: Collection[str] = ()) -> None:
        """Move the window by ``event``, a call to one of the runtime's ``read_only_tools``
        leaving it as a call to ``get_task`` does."""
        self._window = _record_call(self._window, event, read_only_tools)
        self._scan = _see_start(self._scan, event)
        self._window_moved.set()

    def admit_check(self, step: str) -> CheckTicket:
        self._window, ticket = admit_check_call(self._window, step)
        return ticket

    def record(self, ticket: CheckTicket, run: CheckRun) -> None:
        """Attach ``run`` to the start of the ``run_check`` call with ``ticket``, or hold it until
        the stream reports that start."""
        self._window = record_check_run(self._window, ticket, run)

    def record_pass(self, ticket: CheckTicket, runs: tuple[CheckRun, ...]) -> None:
        """Attach ``runs``, a pass's runs in the order they ran, to the start of the ``run_check``
        call with ``ticket``, or hold them until the stream reports that start."""
        self._window = record_check_runs(self._window, ticket, runs)

    def retire(self, ticket: CheckTicket) -> None:
        """Drop the start of the ``run_check`` call with ``ticket``, which won't run its step, so no
        later run of the step attaches to it."""
        self._window = retire_check_call(self._window, ticket)

    def admit_completion(self, summary: str | None) -> CompletionTicket:
        self._window, ticket = admit_completion_call(self._window, summary)
        return ticket

    def start_turn(self, scan: ContainerScan | None) -> OwnProcessNote:
        """Scan the processes with ``scan`` from now on, the baseline dropped so the turn's first
        tool call takes it afresh; the note returned leaves the processes it's told of, and those
        under them, out of this turn's strays, and does nothing once another turn has started."""
        turn = next(self._turn_numbers)
        self._scan = TurnScan(scan, turn)
        return partial(self._note_own_process, turn)

    def _note_own_process(self, turn: int, process: ProcessIdentity) -> None:
        now = self._scan
        if now.turn == turn:
            self._scan = replace(now, own=now.own | {process})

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
        return find_strays(scan.baseline, await _list_processes(scan), scan.own)

    async def find_reuse(self, ticket: CompletionTicket, environment: str) -> Reuse | ReuseStop:
        """What the verification of the claim made by the ``complete_task`` call with ``ticket`` may
        count passes from, waiting up to :data:`COMPLETION_WAIT` for the stream to report that
        call's start and that of the call that took the baseline; why not if it doesn't, the
        baseline isn't known, or the agent left a process running."""
        scan = self._scan
        stop = find_baseline_stop(scan.baseline, scan.opened_with)
        if stop is not None:
            return stop
        try:
            async with asyncio.timeout(COMPLETION_WAIT.total_seconds()):
                await self._await_completion(ticket)
        except TimeoutError:
            return ReuseStop("completion_not_seen", "")
        waited = self._scan
        waited_stop = find_baseline_stop(waited.baseline, waited.opened_with)
        if waited_stop is not None:
            return waited_stop
        strays = await self.find_strays()
        return decide_reuse(
            waited.baseline, strays, waited.opened_with, Reuse(self._window, environment)
        )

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
    return replace(scan, baseline=UNSCANNED, opened_with=find_opening_tool(scan.opened_with, tool))


async def _list_processes(scan: TurnScan) -> ProcessScan:
    if scan.scan is None:
        return UNSCANNED
    try:
        return await scan.scan()
    except ProcessScanFailed:
        return UNSCANNED


def _record_call(
    window: CheckWindow, event: Event, read_only_tools: Collection[str]
) -> CheckWindow:
    match event:
        case ToolCallStarted(
            call_id=call_id, orbit_tool=orbit_tool, name=name, arguments=arguments
        ):
            kind = classify_call(orbit_tool, name, arguments, read_only_tools)
            return record_call_start(window, call_id, kind)
        case ToolCallFinished(call_id=call_id):
            return record_call_finish(window, call_id)
        case _:
            return window
