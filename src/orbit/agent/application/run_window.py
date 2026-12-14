"""One agent run's check window: its tool calls since its last foreign call, with the check runs
Orbit made for it, and the baseline of its processes, from which a claim's verification may
count passes.

Each :class:`~orbit.agent.application.agent_run.AgentRun` holds its own, empty at the start, in
memory, for that run only.
"""

import asyncio
from dataclasses import dataclass, replace
from datetime import timedelta
from functools import partial
from itertools import count

from orbit.agent.application.ports import ContainerScan, LiveProcesses, ProcessScanFailed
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
    ScanMode,
    StartedCall,
    check_processes,
    find_baseline_move,
    find_start_move,
    is_scanned,
)
from orbit.protocol import Event, ToolCallFinished, ToolCallStarted

COMPLETION_WAIT = timedelta(seconds=5)
"""How long a claim's verification waits for the stream to report its ``complete_task`` start,
and, in a turn's container, the start of the call that took the turn's baseline, without which
nothing is reused."""


@dataclass(frozen=True)
class HostScan:
    """The scan of a run on the host: the live processes carrying ``tag``, its agent's, none
    until it's launched, listed by ``live_processes``, without which they can't be told; and its
    ``baseline``, those at its first ``get_task``, none until then, trusted as it lands, so
    ``own_start`` is always reported."""

    live_processes: LiveProcesses | None
    tag: str | None = None
    baseline: ProcessScan | None = None
    own_start: OwnStart = "reported"


@dataclass(frozen=True)
class TurnScan:
    """The scan of the run's ``turn``-th turn started in a container of its own: every process in
    it, listed by ``scan``, without which they can't be told; its ``baseline``, taken at the
    turn's first call, none until then; and whether the stream has reported the start of the
    call that takes it, ``own_start``, before which the baseline isn't trusted."""

    scan: ContainerScan | None
    turn: int
    baseline: ProcessScan | None = None
    own_start: OwnStart = "awaited"


ScanState = HostScan | TurnScan
"""How a run's processes are scanned, with their baseline."""


class RunWindow:
    """The check window of one agent's run, empty at first, and the baseline of its processes,
    scanned by ``live_processes``, taken at its first ``get_task``; without a scanner they can't
    be told, and nothing is reused. A contained run's turns each scan their own container
    instead, once started, the baseline retaken at each turn's first tool call of any kind, and
    trusted only once the stream reports that call's own start before any foreign one."""

    def __init__(self, live_processes: LiveProcesses | None) -> None:
        self._window = EMPTY_WINDOW  # The agent's tool calls since its last foreign call.
        self._moved = asyncio.Event()  # Set as the stream changes the window.
        self._scan: ScanState = HostScan(live_processes)  # Replaced whole.
        self._turns = count()  # Numbers each turn, so a scan a new turn overtakes is dropped.

    @property
    def window(self) -> CheckWindow:
        """The agent's tool calls since its last foreign call, with its check runs."""
        return self._window

    def see(self, event: Event) -> None:
        """Record ``event`` from the agent's stream: a tool call's start, by Orbit's own name for
        the tool if it's one of Orbit's, or its finish changes the window, and any other event
        leaves it as it was."""
        self._window = _record_call(self._window, event)
        self._scan = _see_start(self._scan, event)
        self._moved.set()

    def admit_check(self, step: str) -> CheckTicket:
        """The ticket of the agent's ``run_check`` call of ``step``, admitted as it arrives,
        which pairs it with its start among those the stream reports."""
        self._window, ticket = admit_check_call(self._window, step)
        return ticket

    def record(self, ticket: CheckTicket, run: CheckRun) -> None:
        """Attach ``run`` to the start of the ``run_check`` call with ``ticket``, or hold it
        until the stream reports that start."""
        self._window = record_check_run(self._window, ticket, run)

    def retire(self, ticket: CheckTicket) -> None:
        """Drop the start of the ``run_check`` call with ``ticket``, which won't run its step, so
        no later run of the step attaches to it."""
        self._window = retire_check_call(self._window, ticket)

    def admit_completion(self, summary: str | None) -> CompletionTicket:
        """The ticket of the agent's ``complete_task`` call with ``summary``, admitted as it
        arrives, refused or not, which pairs it with its start among those the stream
        reports."""
        self._window, ticket = admit_completion_call(self._window, summary)
        return ticket

    def note_launch(self, tag: str) -> None:
        """Scan, on the host, the processes carrying ``tag``, those of the agent just launched; a
        turn's container is scanned whole, whatever the tag."""
        if isinstance(self._scan, HostScan):
            self._scan = replace(self._scan, tag=tag)

    def start_turn(self, scan: ContainerScan | None) -> None:
        """Scan the processes with ``scan`` from now on, those of a turn that starts in a
        container of its own, its baseline dropped, so the turn's first tool call takes it
        afresh; without a scan they can't be told."""
        self._scan = TurnScan(scan, next(self._turns))

    async def see_orbit_call(self) -> None:
        """Take the baseline at a call of one of Orbit's tools, before it's answered, if it's the
        first call of a turn started in a container of its own; a run on the host waits for its
        first ``get_task``."""
        await self._take_baseline("orbit")

    async def take_baseline(self) -> None:
        """Take the baseline at the agent's ``get_task``, unless it's taken already: by the
        agent's first ``get_task``, the runtime and its MCP servers are up."""
        await self._take_baseline("get_task")

    async def check_processes(self) -> ProcessCheck:
        """Whether the agent has left processes running beyond its baseline: unknown when none
        was taken, or either scan failed."""
        scan = self._scan
        if scan.baseline is None:
            return "unknown"
        return check_processes(scan.baseline, await _list_processes(scan))

    async def find_reuse(self, ticket: CompletionTicket, environment: str) -> Reuse | None:
        """What the verification of the claim made by the ``complete_task`` call with ``ticket``,
        run in ``environment``, may count passes from: the check window once the stream
        reported that call's start, and, in a turn's container, that of the call that took the
        turn's baseline, within :data:`COMPLETION_WAIT`, if it did and the agent left no process
        running; none otherwise, or when its baseline processes aren't known, without which
        strays can't be told."""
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
        """Wait until the stream has reported the start of the ``complete_task`` call with
        ``ticket``, and that of the call that took the baseline."""
        while not (
            is_completion_reported(self._window, ticket) and self._scan.own_start == "reported"
        ):
            self._moved.clear()
            await self._moved.wait()

    async def _take_baseline(self, call: BaselineCall) -> None:
        """Take the baseline at ``call``, unless it's taken already or the call doesn't take it.
        A scan the state moves past while it runs, a new turn's or a refusal's, is dropped; the
        stream's other events, the call's own start among them, keep it."""
        before = self._scan
        if before.baseline is not None or find_baseline_move(_find_mode(before), call) != "scan":
            return
        baseline = await _list_processes(before)
        now = self._scan
        if now.baseline is None and _find_turn(now) == _find_turn(before):
            self._scan = replace(now, baseline=baseline)


def _find_mode(scan: ScanState) -> ScanMode:
    """How ``scan`` scans the processes: on the host, or in a turn's container."""
    return "host" if isinstance(scan, HostScan) else "turn"


def _find_turn(scan: ScanState) -> int | None:
    """The number of the turn ``scan`` scans the container of: none on the host."""
    return scan.turn if isinstance(scan, TurnScan) else None


def _see_start(scan: ScanState, event: Event) -> ScanState:
    """The ``scan`` after ``event``: a call's start reports the baseline's own call or refuses the
    baseline where the rule says so, and any other event leaves it, the very same value."""
    if not isinstance(event, ToolCallStarted):
        return scan
    call: StartedCall = "foreign" if event.orbit_tool is None else "orbit"
    match find_start_move(_find_mode(scan), call, scan.own_start, scan.baseline):
        case "report":
            return replace(scan, own_start="reported")
        case "refuse":
            return replace(scan, baseline=UNSCANNED)
        case _:
            return scan


def _find_lister(scan: ScanState) -> ContainerScan | None:
    """What lists the processes ``scan`` scans: none when they can't be told."""
    match scan:
        case HostScan(live_processes=live, tag=tag) if live is not None and tag is not None:
            return partial(live, tag)
        case HostScan():
            return None
        case _:
            return scan.scan


async def _list_processes(scan: ScanState) -> ProcessScan:
    """The live processes ``scan`` scans: :data:`UNSCANNED` when they can't be told."""
    lister = _find_lister(scan)
    if lister is None:
        return UNSCANNED
    try:
        return await lister()
    except ProcessScanFailed:
        return UNSCANNED


def _record_call(window: CheckWindow, event: Event) -> CheckWindow:
    """The ``window`` after ``event``: a tool call's start, by Orbit's own name for the tool,
    ``orbit_tool``, or its finish changes it, and any other event leaves it as it was."""
    match event:
        case ToolCallStarted(call_id=call_id, orbit_tool=orbit_tool, arguments=arguments):
            return record_call_start(window, call_id, classify_call(orbit_tool, arguments))
        case ToolCallFinished(call_id=call_id):
            return record_call_finish(window, call_id)
        case _:
            return window
