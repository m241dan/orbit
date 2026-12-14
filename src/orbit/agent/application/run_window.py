"""One agent run's check window: its tool calls since its last foreign call, with the check runs
Orbit made for it, and the baseline of its processes, from which a claim's verification may
count passes.

Each :class:`~orbit.agent.application.agent_run.AgentRun` holds its own, empty at the start, in
memory, for that run only.
"""

import asyncio
from dataclasses import dataclass
from datetime import timedelta

from orbit.agent.application.ports import LiveProcesses, ProcessScanFailed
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
    ProcessCheck,
    ProcessScan,
    check_processes,
    is_scanned,
)
from orbit.protocol import Event, ToolCallFinished, ToolCallStarted

COMPLETION_WAIT = timedelta(seconds=5)
"""How long a claim's verification waits for the stream to report its ``complete_task`` start,
without which nothing is reused."""


@dataclass(frozen=True)
class _Baseline:
    """The agent's tagged ``processes`` at its first ``get_task``, carrying ``tag``:
    :data:`UNSCANNED` when they couldn't be told."""

    tag: str
    processes: ProcessScan


class RunWindow:
    """The check window of one agent's run, empty at first, and the baseline of its processes,
    scanned by ``live_processes``, taken at its first ``get_task``; without a scanner they can't
    be told, and nothing is reused. A contained run's turns each scan their own container
    instead, once started, the baseline retaken at each turn's first Orbit tool call."""

    def __init__(self, live_processes: LiveProcesses | None) -> None:
        self._live_processes = live_processes
        self._window = EMPTY_WINDOW  # The agent's tool calls since its last foreign call.
        self._moved = asyncio.Event()  # Set as the stream changes the window.
        self._baseline: _Baseline | None = None  # Taken at the agent's first get_task.
        self._turns = 0  # The turns started in containers of their own.

    @property
    def window(self) -> CheckWindow:
        """The agent's tool calls since its last foreign call, with its check runs."""
        return self._window

    def see(self, event: Event) -> None:
        """Record ``event`` from the agent's stream: a tool call's start, by Orbit's own name for
        the tool if it's one of Orbit's, or its finish changes the window, and any other event
        leaves it as it was."""
        self._window = _record_call(self._window, event)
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

    def start_turn(self, live_processes: LiveProcesses | None) -> None:
        """Scan the processes with ``live_processes`` from now on, those of a turn that starts in
        a container of its own, its baseline dropped, so the turn's first Orbit tool call takes
        it afresh; without a scanner they can't be told."""
        self._live_processes = live_processes
        self._turns += 1
        self._baseline = None

    async def see_orbit_call(self, tag: str) -> None:
        """Take the baseline of the processes, those carrying ``tag``, at the first Orbit tool
        call of a turn started in a container of its own; a run on the host waits for its first
        ``get_task``."""
        if self._turns:
            await self.take_baseline(tag)

    async def take_baseline(self, tag: str) -> None:
        """Take the baseline of the live processes carrying ``tag``, unless it's taken already:
        by the agent's first ``get_task``, the runtime and its MCP servers are up. A scan a new
        turn overtakes is dropped."""
        if self._baseline is not None:
            return
        turn = self._turns
        scanned = _Baseline(tag, await self._list_processes(tag))
        if self._turns == turn:
            self._baseline = self._baseline or scanned

    async def check_processes(self) -> ProcessCheck:
        """Whether the agent has left processes running beyond its baseline: unknown when none
        was taken, or either scan failed."""
        if self._baseline is None:
            return "unknown"
        now = await self._list_processes(self._baseline.tag)
        return check_processes(self._baseline.processes, now)

    async def find_reuse(self, ticket: CompletionTicket, environment: str) -> Reuse | None:
        """What the verification of the claim made by the ``complete_task`` call with ``ticket``,
        run in ``environment``, may count passes from: the check window once the stream
        reported that call's start, within :data:`COMPLETION_WAIT`, if it did and the agent left
        no process running; none otherwise, or when its baseline processes aren't known, without
        which strays can't be told."""
        if self._baseline is None or not is_scanned(self._baseline.processes):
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
        ``ticket``."""
        while not is_completion_reported(self._window, ticket):
            self._moved.clear()
            await self._moved.wait()

    async def _list_processes(self, tag: str) -> ProcessScan:
        """The live processes carrying ``tag``: :data:`UNSCANNED` when they can't be told."""
        if self._live_processes is None:
            return UNSCANNED
        try:
            return await self._live_processes(tag)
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
