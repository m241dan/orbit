"""Tracing agents: the ``orbit.agent.process`` span of each agent's process, a child of what it
works for, with the skills it was delivered and the files of them it read, an
``orbit.agent.turn`` child for each of its turns, current while the turn's events are published,
an ``orbit.tool.call`` child of its turn for each tool it calls, current while the call's events
are published, an ``orbit.agent.request`` child for each of its calls to orbit (a
``read_skill`` call's with the skill and file asked for), and an ``orbit.verify.step`` child of
a call for each verification step it runs (the remaining spans plan's decisions 10 and 11).

Calls arrive in the MCP server's context, not the agent's, so the desk finds a call's process
span by the agent's token and makes it current for the call.
"""

import asyncio
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Literal

from orbit.agent.application.ports import (
    StepFailed,
    StepKilled,
    StepOutcome,
    StepPassed,
    StepRunner,
)
from orbit.agent.application.span_usage import usage_attributes
from orbit.agent.domain.agents import Agent
from orbit.agent.domain.shell_commands import find_tool_program
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import (
    AgentExitReason,
    Event,
    ToolCallFinished,
    ToolCallStarted,
    TurnEndReason,
    TurnFinished,
    TurnStarted,
    Usage,
)
from orbit.tracing import (
    AttributeKey,
    Attributes,
    AttributeValue,
    NoTelemetry,
    Span,
    SpanHandle,
    SpanName,
    Telemetry,
    use_span,
)

PROCESS_SPAN = SpanName.AGENT_PROCESS
AGENT_TURN_SPAN = SpanName.AGENT_TURN
TOOL_CALL_SPAN = SpanName.TOOL_CALL
REQUEST_SPAN = SpanName.AGENT_REQUEST
STEP_SPAN = SpanName.VERIFY_STEP

type TurnSpanReason = TurnEndReason | Literal["unfinished"]
"""How a turn's span says the turn ended: as its TurnFinished said, or unfinished, when its
process ended first."""

type ToolOutcome = Literal["ok", "error", "unfinished"]
"""How a tool call's span says the call came out: as its ToolCallFinished said, or unfinished,
when its turn or process ended first."""


def skill_attributes(skill: str, path: str) -> dict[str, AttributeValue]:
    """The attributes recording a ``read_skill`` call's ask: the skill ``skill`` and the file at
    ``path`` in it, as asked, whether or not it's refused."""
    return {AttributeKey.SKILL_NAME: skill, AttributeKey.SKILL_FILE: path}


def tool_attributes(counts: Mapping[str, int]) -> dict[str, AttributeValue]:
    """The attributes recording the tool calls ``counts`` tallies by tool: the tools' names,
    sorted, their counts in the same order, and the calls in all."""
    names = sorted(counts)
    return {
        AttributeKey.AGENT_TOOL_NAMES: names,
        AttributeKey.AGENT_TOOL_COUNTS: [counts[name] for name in names],
        AttributeKey.AGENT_TOOL_CALLS_TOTAL: sum(counts.values()),
    }


@dataclass(frozen=True)
class _Turn:
    """The agent's turn ``id``, open and traced in ``span``."""

    id: str
    span: SpanHandle


@dataclass(frozen=True)
class _Call:
    """The agent's tool call in turn ``turn_id``, open and traced in ``span``."""

    turn_id: str
    span: SpanHandle


def describe_program(started: ToolCallStarted) -> dict[str, AttributeValue]:
    """The attributes naming the program the shell command ``started`` runs, if it calls a shell
    tool with a command whose program is found; nothing else of its arguments."""
    program = find_tool_program(started.name, started.arguments)
    return {} if program is None else {AttributeKey.TOOL_PROGRAM: program}


def _is_ending(turn: _Turn | None, finished: TurnFinished) -> bool:
    """Whether ``finished`` ends ``turn``, the turn open, if any."""
    return turn is not None and turn.id == finished.turn_id


class AgentProcess:
    """An agent's process, traced in ``span``, tallying the turns it starts, the tools it calls
    and the skills' files it reads, and tracing each turn in a child span of ``telemetry``'s
    that starts with the agent's ``identity`` attributes; its ``reason`` is how it exited,
    ``finished`` unless something says otherwise."""

    def __init__(self, span: SpanHandle, telemetry: Telemetry, identity: Attributes) -> None:
        self.span = span
        self.reason: AgentExitReason = "finished"
        self._telemetry = telemetry
        self._identity = identity
        self._turn: _Turn | None = None
        self._calls: dict[str, _Call] = {}  # The open tool calls, by call id.
        self._turns = 0
        self._tools: Counter[str] = Counter()
        self._skill_files: set[str] = set()  # Each as skill/path.

    def saw(self, event: Event) -> None:
        """Tally ``event``, which the process reported: a turn started, a tool called, or a turn
        ended in error, after which the process counts as crashed."""
        if isinstance(event, TurnStarted):
            self._turns += 1
        elif isinstance(event, ToolCallStarted):
            self._tools[event.name] += 1
        elif isinstance(event, TurnFinished) and event.reason == "error":
            self.reason = "crashed"

    @contextmanager
    def trace_publishing(self, event: Event) -> Iterator[Span]:
        """Make the innermost open span current for a block publishing ``event``: its tool
        call's, started on its ToolCallStarted and ended after its ToolCallFinished, its turn's,
        started on its TurnStarted and ended after its TurnFinished, or the process's outside
        any turn."""
        self._open(event)
        turn = self._turn
        try:
            with use_span(self._find_innermost(event)) as span:
                yield span
        finally:
            self._close(event, turn)

    def _open(self, event: Event) -> None:
        """Open the turn or tool call ``event`` starts, if it starts one."""
        if isinstance(event, TurnStarted):
            self._start_turn(event.turn_id)
        elif isinstance(event, ToolCallStarted):
            self._start_call(event)

    def _find_innermost(self, event: Event) -> SpanHandle:
        """The innermost open span ``event`` belongs to: its tool call's, if open, else the open
        turn's, else the process's."""
        call = (
            self._calls.get(event.call_id)
            if isinstance(event, ToolCallStarted | ToolCallFinished)
            else None
        )
        if call is not None:
            return call.span
        return self.span if self._turn is None else self._turn.span

    def _close(self, event: Event, turn: _Turn | None) -> None:
        """End the tool call or turn ``event`` finishes, if open; ``turn`` was open as it was
        published."""
        if isinstance(event, ToolCallFinished):
            self._finish_call(event)
        elif isinstance(event, TurnFinished) and _is_ending(turn, event):
            self._end_turn(event.reason, event.usage)

    def _start_call(self, started: ToolCallStarted) -> None:
        """Open the tool call ``started`` starts in a child of its turn's span, if that turn is
        open, else of the process's, ending a call open with the same id as unfinished."""
        repeated = self._calls.pop(started.call_id, None)
        if repeated is not None:
            _end_call(repeated, "unfinished")
        turn = self._turn
        parent = turn.span if turn is not None and turn.id == started.turn_id else self.span
        attributes = {
            AttributeKey.GEN_AI_OPERATION_NAME: "execute_tool",
            AttributeKey.GEN_AI_TOOL_NAME: started.name,
            AttributeKey.GEN_AI_TOOL_CALL_ID: started.call_id,
            **self._identity,
            **describe_program(started),
        }
        with use_span(parent):
            span = self._telemetry.start(TOOL_CALL_SPAN, attributes)
        self._calls[started.call_id] = _Call(started.turn_id, span)

    def _finish_call(self, finished: ToolCallFinished) -> None:
        """End the open tool call ``finished`` finishes, if any, as it came out."""
        call = self._calls.pop(finished.call_id, None)
        if call is not None:
            _end_call(call, "error" if finished.is_error else "ok")

    def _end_calls(self, turn_id: str | None = None) -> None:
        """End the tool calls open in turn ``turn_id``, or all of them, as unfinished."""
        ending = [k for k, call in self._calls.items() if turn_id in (None, call.turn_id)]
        for call_id in ending:
            _end_call(self._calls.pop(call_id), "unfinished")

    def start_turn(self, turn_id: str) -> None:
        """Open turn ``turn_id`` without publishing its TurnStarted, as when a turn begun in
        another process carries on in this one, so its events are published under its span."""
        self._start_turn(turn_id)

    def _start_turn(self, turn_id: str) -> None:
        """Open turn ``turn_id`` in a child of the process's span, ending a turn left open as
        unfinished."""
        self._end_turn("unfinished")
        with use_span(self.span):
            span = self._telemetry.start(
                AGENT_TURN_SPAN, {AttributeKey.TURN_ID: turn_id, **self._identity}
            )
        self._turn = _Turn(turn_id, span)

    def _end_turn(self, reason: TurnSpanReason, usage: Usage | None = None) -> None:
        """End the open turn, if any, recording ``reason`` and ``usage``, if known, on it, and
        marking it failed if it ended in error."""
        turn, self._turn = self._turn, None
        if turn is None:
            return
        self._end_calls(turn.id)
        spent = {} if usage is None else usage_attributes(usage)
        turn.span.set_attributes({AttributeKey.TURN_REASON: reason, **spent})
        if reason == "error":
            turn.span.error("The turn ended in error.")
        turn.span.end()

    def read_skill(self, skill: str, path: str) -> None:
        """Tally the agent's reading the file at ``path`` of the skill ``skill``."""
        self._skill_files.add(f"{skill}/{path}")

    def end(self) -> None:
        """End the span, recording how the process exited, its turns, its tool calls and the
        skills' files it read, each once, sorted, after ending a turn left open as
        unfinished."""
        self._end_turn("unfinished")
        self._end_calls()
        self.span.set_attributes(
            {
                AttributeKey.AGENT_EXIT_REASON: self.reason,
                AttributeKey.AGENT_TURNS: self._turns,
                **tool_attributes(self._tools),
                AttributeKey.AGENT_SKILL_FILES: sorted(self._skill_files),
            }
        )
        self.span.end()


def _end_call(call: _Call, outcome: ToolOutcome) -> None:
    """End ``call``'s span, recording its ``outcome``, and marking it failed if it's an
    error."""
    if outcome == "error":
        call.span.set_attributes(
            {AttributeKey.TOOL_OUTCOME: outcome, AttributeKey.ERROR_TYPE: "tool_error"}
        )
        call.span.error("The tool call failed.")
    else:
        call.span.set_attributes({AttributeKey.TOOL_OUTCOME: outcome})
    call.span.end()


@dataclass(frozen=True)
class AgentTracing:
    """What traces agents' processes and their calls: the ``telemetry`` recording them."""

    telemetry: Telemetry = field(default_factory=NoTelemetry)

    @contextmanager
    def process(
        self, agent: Agent, runtime: str, skills: Sequence[str], parent: Span
    ) -> Iterator[AgentProcess]:
        """``agent``'s process on ``runtime``, delivered the ``skills``, by name, traced over the
        block in a span that's a child of ``parent`` and ended on leaving it: killed if the block
        is cancelled, and crashed if an error escapes it, which is recorded on it."""
        identity = {
            AttributeKey.AGENT_ID: agent.id,
            AttributeKey.ROLE: agent.role,
            AttributeKey.RUNTIME: runtime,
        }
        attributes = {**identity, AttributeKey.AGENT_SKILLS: list(skills)}
        with use_span(parent):
            span = self.telemetry.start(PROCESS_SPAN, attributes)
        process = AgentProcess(span, self.telemetry, identity)
        try:
            yield process
        except asyncio.CancelledError:
            process.reason = "killed"
            raise
        except Exception as error:
            process.reason = "crashed"
            process.span.error(str(error), error)
            raise
        finally:
            process.end()

    @contextmanager
    def request(self, process: Span, tool: str) -> Iterator[Span]:
        """The span of an agent's call to ``tool``, a child of ``process``, its process's span,
        current for the block and ended on leaving it."""
        attributes = {AttributeKey.AGENT_TOOL: tool}
        with use_span(process), self.telemetry.span(REQUEST_SPAN, attributes) as span:
            yield span


_STEP_RESULTS: dict[type[StepOutcome], str] = {
    StepPassed: "passed",
    StepFailed: "failed",
    StepKilled: "killed",
}
"""What each way a step comes out is recorded as on its span."""


def traced_steps(telemetry: Telemetry, parent: Span, run_step: StepRunner) -> StepRunner:
    """``run_step``, timing each step it runs as a span of ``telemetry``'s with how the step came
    out, a child of ``parent``, such as the span of the agent's call it runs for."""

    async def run(step: VerificationStep, root: str) -> StepOutcome:
        attributes = {AttributeKey.VERIFY_STEP_NAME: step.name}
        with use_span(parent), telemetry.span(STEP_SPAN, attributes) as span:
            outcome = await run_step(step, root)
            span.set_attributes({AttributeKey.VERIFY_STEP_RESULT: _STEP_RESULTS[type(outcome)]})
            return outcome

    return run
