"""Tracing agents: the ``orbit.agent.process`` span of each agent's process, a child of what it
works for, with the skills it was delivered and the files of them it read, an
``orbit.agent.turn`` child for each of its turns, current while the turn's events are published,
an ``orbit.agent.request`` child for each of its calls to orbit (a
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

from orbit.agent.application.ports import StepRunner
from orbit.agent.application.span_usage import usage_attributes
from orbit.agent.domain.agents import Agent
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import (
    AgentExitReason,
    Event,
    ToolCallStarted,
    TurnEndReason,
    TurnFinished,
    TurnStarted,
    Usage,
)
from orbit.tracing import (
    Attributes,
    AttributeValue,
    NoTelemetry,
    Span,
    SpanHandle,
    Telemetry,
    use_span,
)

PROCESS_SPAN = "orbit.agent.process"
AGENT_TURN_SPAN = "orbit.agent.turn"
REQUEST_SPAN = "orbit.agent.request"
STEP_SPAN = "orbit.verify.step"

type TurnSpanReason = TurnEndReason | Literal["unfinished"]
"""How a turn's span says the turn ended: as its TurnFinished said, or unfinished, when its
process ended first."""

REQUEST_ERROR = "orbit.agent.request.error"
SKILL_NAME = "orbit.skill.name"
SKILL_FILE = "orbit.skill.file"


def skill_attributes(skill: str, path: str) -> dict[str, AttributeValue]:
    """The attributes recording a ``read_skill`` call's ask: the skill ``skill`` and the file at
    ``path`` in it, as asked, whether or not it's refused."""
    return {SKILL_NAME: skill, SKILL_FILE: path}


def tool_attributes(counts: Mapping[str, int]) -> dict[str, AttributeValue]:
    """The attributes recording the tool calls ``counts`` tallies by tool: the tools' names,
    sorted, their counts in the same order, and the calls in all."""
    names = sorted(counts)
    return {
        "orbit.agent.tool_names": names,
        "orbit.agent.tool_counts": [counts[name] for name in names],
        "orbit.agent.tool_calls_total": sum(counts.values()),
    }


@dataclass(frozen=True)
class _Turn:
    """The agent's turn ``id``, open and traced in ``span``."""

    id: str
    span: SpanHandle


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
        """Make the innermost open span current for a block publishing ``event``: its turn's,
        started on its TurnStarted and ended after its TurnFinished, or the process's outside
        any turn."""
        if isinstance(event, TurnStarted):
            self._start_turn(event.turn_id)
        turn = self._turn
        try:
            with use_span(self.span if turn is None else turn.span) as span:
                yield span
        finally:
            if isinstance(event, TurnFinished) and _is_ending(turn, event):
                self._end_turn(event.reason, event.usage)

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
                AGENT_TURN_SPAN, {"orbit.turn.id": turn_id, **self._identity}
            )
        self._turn = _Turn(turn_id, span)

    def _end_turn(self, reason: TurnSpanReason, usage: Usage | None = None) -> None:
        """End the open turn, if any, recording ``reason`` and ``usage``, if known, on it, and
        marking it failed if it ended in error."""
        turn, self._turn = self._turn, None
        if turn is None:
            return
        spent = {} if usage is None else usage_attributes(usage)
        turn.span.set_attributes({"orbit.turn.reason": reason, **spent})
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
        self.span.set_attributes(
            {
                "orbit.agent.exit_reason": self.reason,
                "orbit.agent.turns": self._turns,
                **tool_attributes(self._tools),
                "orbit.agent.skill_files": sorted(self._skill_files),
            }
        )
        self.span.end()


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
        identity = {"orbit.agent.id": agent.id, "orbit.role": agent.role, "orbit.runtime": runtime}
        attributes = {**identity, "orbit.agent.skills": list(skills)}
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
        attributes = {"orbit.agent.tool": tool}
        with use_span(process), self.telemetry.span(REQUEST_SPAN, attributes) as span:
            yield span


def traced_steps(telemetry: Telemetry, parent: Span, run_step: StepRunner) -> StepRunner:
    """``run_step``, timing each step it runs as a span of ``telemetry``'s with how the step came
    out, a child of ``parent``, such as the span of the agent's call it runs for."""

    async def run(step: VerificationStep, root: str) -> tuple[bool, str]:
        attributes = {"orbit.verify.step.name": step.name}
        with use_span(parent), telemetry.span(STEP_SPAN, attributes) as span:
            passed, output = await run_step(step, root)
            span.set_attributes({"orbit.verify.step.result": "passed" if passed else "failed"})
            return passed, output

    return run
