import asyncio
from collections import Counter
from collections.abc import Awaitable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Literal

from orbit.agent.application.container_cpu import note_cpu_use, note_step_cpu
from orbit.agent.application.ports import RunStep
from orbit.agent.application.span_usage import usage_attributes
from orbit.agent.domain.agents import Agent
from orbit.agent.domain.cgroup_cpu import CpuReading
from orbit.agent.domain.command_endings import (
    CommandEndingName,
    CommandExited,
    CommandRun,
    count_output_bytes,
    name_command_ending,
)
from orbit.agent.domain.shell_commands import find_tool_program
from orbit.agent.domain.verification import (
    StepFailed,
    StepKilled,
    StepOutcome,
    StepPassed,
    VerificationStep,
)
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
    drop_unknown,
    use_span,
)

type TurnSpanReason = TurnEndReason | Literal["unfinished"]

type ToolOutcome = Literal["ok", "error", "unfinished"]

type CommandSpanEnding = CommandEndingName | Literal["cancelled"]


def skill_attributes(skill: str, path: str) -> dict[str, AttributeValue]:
    return {AttributeKey.SKILL_NAME: skill, AttributeKey.SKILL_FILE: path}


def tool_attributes(counts: Mapping[str, int]) -> dict[str, AttributeValue]:
    names = sorted(counts)
    return {
        AttributeKey.AGENT_TOOL_NAMES: names,
        AttributeKey.AGENT_TOOL_COUNTS: [counts[name] for name in names],
        AttributeKey.AGENT_TOOL_CALLS_TOTAL: sum(counts.values()),
    }


@dataclass(frozen=True)
class _Turn:
    id: str
    span: SpanHandle


@dataclass(frozen=True)
class _Call:
    turn_id: str
    span: SpanHandle


def describe_program(started: ToolCallStarted) -> dict[str, AttributeValue]:
    program = find_tool_program(started.name, started.arguments)
    return {} if program is None else {AttributeKey.TOOL_PROGRAM: program}


def _is_ending(turn: _Turn | None, finished: TurnFinished) -> bool:
    return turn is not None and turn.id == finished.turn_id


class AgentProcess:
    def __init__(self, span: SpanHandle, telemetry: Telemetry, identity: Attributes) -> None:
        self.span = span
        self.reason: AgentExitReason = "finished"
        self._telemetry = telemetry
        self._identity = identity
        self._turn: _Turn | None = None
        self._open_calls_by_id: dict[str, _Call] = {}
        self._turns = 0
        self._tools: Counter[str] = Counter()
        self._skill_files: set[str] = set()

    def saw(self, event: Event) -> None:
        if isinstance(event, TurnStarted):
            self._turns += 1
        elif isinstance(event, ToolCallStarted):
            self._tools[event.name] += 1
        elif isinstance(event, TurnFinished) and event.reason == "error":
            self.reason = "crashed"

    @contextmanager
    def trace_publishing(self, event: Event) -> Iterator[Span]:
        """Make the innermost open span current for a block publishing ``event``; a tool call's or
        turn's span ends after the block publishing its finish."""
        self._open(event)
        turn = self._turn
        try:
            with use_span(self._find_innermost(event)) as span:
                yield span
        finally:
            self._close(event, turn)

    def _open(self, event: Event) -> None:
        if isinstance(event, TurnStarted):
            self._start_turn(event.turn_id)
        elif isinstance(event, ToolCallStarted):
            self._start_call(event)

    def _find_innermost(self, event: Event) -> SpanHandle:
        call = (
            self._open_calls_by_id.get(event.call_id)
            if isinstance(event, ToolCallStarted | ToolCallFinished)
            else None
        )
        if call is not None:
            return call.span
        return self.span if self._turn is None else self._turn.span

    def _close(self, event: Event, turn: _Turn | None) -> None:
        if isinstance(event, ToolCallFinished):
            self._finish_call(event)
        elif isinstance(event, TurnFinished) and _is_ending(turn, event):
            self._end_turn(event.reason, event.usage)

    def _start_call(self, started: ToolCallStarted) -> None:
        repeated = self._open_calls_by_id.pop(started.call_id, None)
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
            span = self._telemetry.start(SpanName.TOOL_CALL, attributes)
        self._open_calls_by_id[started.call_id] = _Call(started.turn_id, span)

    def _finish_call(self, finished: ToolCallFinished) -> None:
        call = self._open_calls_by_id.pop(finished.call_id, None)
        if call is not None:
            _end_call(call, "error" if finished.is_error else "ok")

    def _end_calls(self, turn_id: str | None = None) -> None:
        ending = [
            k for k, call in self._open_calls_by_id.items() if turn_id in (None, call.turn_id)
        ]
        for call_id in ending:
            _end_call(self._open_calls_by_id.pop(call_id), "unfinished")

    def start_turn(self, turn_id: str) -> None:
        """Open turn ``turn_id`` without publishing its TurnStarted, as when a turn begun in
        another process carries on in this one."""
        self._start_turn(turn_id)

    def _start_turn(self, turn_id: str) -> None:
        self._end_turn("unfinished")
        with use_span(self.span):
            span = self._telemetry.start(
                SpanName.AGENT_TURN, {AttributeKey.TURN_ID: turn_id, **self._identity}
            )
        self._turn = _Turn(turn_id, span)

    def note_incomplete_usage(self, turn_id: str) -> None:
        turn = self._turn
        if turn is not None and turn.id == turn_id:
            turn.span.set_attributes({AttributeKey.TURN_USAGE_INCOMPLETE: True})

    def note_turn_cpu(self, turn_id: str, used: CpuReading) -> None:
        turn = self._turn
        if turn is not None and turn.id == turn_id:
            note_cpu_use(turn.span, AttributeKey.TURN_CPU_SECONDS, used)

    def _end_turn(self, reason: TurnSpanReason, usage: Usage | None = None) -> None:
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
        self._skill_files.add(f"{skill}/{path}")

    def end(self) -> None:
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
    telemetry: Telemetry = field(default_factory=NoTelemetry)

    @contextmanager
    def process(
        self, agent: Agent, runtime: str, skills: Sequence[str], parent: Span
    ) -> Iterator[AgentProcess]:
        """The traced process of ``agent``, its span ended on leaving the block: killed if the
        block is cancelled, and crashed if an error escapes it."""
        identity = {
            AttributeKey.AGENT_ID: agent.id,
            AttributeKey.ROLE: agent.role,
            AttributeKey.RUNTIME: runtime,
        }
        attributes = {**identity, AttributeKey.AGENT_SKILLS: list(skills)}
        with use_span(parent):
            span = self.telemetry.start(SpanName.AGENT_PROCESS, attributes)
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
        attributes = {AttributeKey.AGENT_TOOL: tool}
        with use_span(process), self.telemetry.span(SpanName.AGENT_REQUEST, attributes) as span:
            yield span


_STEP_RESULTS: dict[type[StepOutcome], str] = {
    StepPassed: "passed",
    StepFailed: "failed",
    StepKilled: "killed",
}


def traced_steps(telemetry: Telemetry, parent: Span, run_step: RunStep) -> RunStep:
    async def run(step: VerificationStep, root: str) -> StepOutcome:
        attributes = {AttributeKey.VERIFY_STEP_NAME: step.name}
        with (
            use_span(parent),
            telemetry.span(SpanName.VERIFY_STEP, attributes) as span,
            note_step_cpu(span),
        ):
            outcome = await run_step(step, root)
            span.set_attributes({AttributeKey.VERIFY_STEP_RESULT: _STEP_RESULTS[type(outcome)]})
            return outcome

    return run


def describe_command_run(run: CommandRun) -> dict[str, AttributeValue]:
    """What a span of a command records of ``run``: its times, ending, exit status and output
    size, never the command line or its output."""
    ending: CommandSpanEnding = name_command_ending(run.ending)
    status = run.ending.status if isinstance(run.ending, CommandExited) else None
    known: dict[str, AttributeValue | None] = {
        AttributeKey.POD_COMMAND_WAIT_SECONDS: run.times.waiting.total_seconds(),
        AttributeKey.POD_COMMAND_START_SECONDS: run.times.starting.total_seconds(),
        AttributeKey.POD_COMMAND_RUN_SECONDS: run.times.running.total_seconds(),
        AttributeKey.POD_COMMAND_ENDING: ending,
        AttributeKey.POD_COMMAND_EXIT_STATUS: status,
        AttributeKey.POD_COMMAND_OUTPUT_BYTES: count_output_bytes(run),
    }
    return drop_unknown(known)


async def trace_command(telemetry: Telemetry, running: Awaitable[CommandRun]) -> CommandRun:
    """The command ``running`` comes to, in a span of its own under the current one, ended
    ``cancelled`` if it's cancelled first."""
    with telemetry.span(SpanName.POD_COMMAND) as span:
        try:
            run = await running
        except asyncio.CancelledError:
            cancelled: CommandSpanEnding = "cancelled"
            span.set_attributes({AttributeKey.POD_COMMAND_ENDING: cancelled})
            raise
        span.set_attributes(describe_command_run(run))
        return run
