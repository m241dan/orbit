"""Content logs: each event orbit publishes, sent whole as an ``orbit.event`` log record tied to
the span its envelope names, with the ids that place it and what the desk knows of its agent,
and each command the control plane handles, sent whole as an ``orbit.command`` log record under
its command span, with how it came out, and each launch an agent is handed, sent as an
``orbit.agent.launch`` log record under its process span, with what it was told (the
agent-analysis telemetry plan's decisions 3, 4, 5, 6 and 26).

Events answering one connection aren't sent: they're copies of what's sent already. Every
command is, connection plumbing included.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import assert_never

from orbit.agent.application.command_trace import CommandScope
from orbit.agent.application.ports import AgentLaunch
from orbit.agent.domain.agents import attribute_task
from orbit.protocol import (
    CONNECTION_EVENTS,
    INTERNAL,
    CommandEnvelope,
    ErrorOccurred,
    Event,
    EventEnvelope,
    ToolCallFinished,
)
from orbit.tracing import AttributeValue, Severity, Span, Telemetry

EVENT_RECORD = "orbit.event"
COMMAND_RECORD = "orbit.command"
LAUNCH_RECORD = "orbit.agent.launch"


@dataclass(frozen=True)
class AgentFacts:
    """What the desk knows of a running agent: its ``role``, the ``task_id`` it works on, and
    the ``runtime`` its role runs on, if the role is still known."""

    role: str
    task_id: str
    runtime: str | None


type FindAgent = Callable[[str], AgentFacts | None]
"""What the desk knows of the agent with an id; none once it's no longer running."""


def find_no_agent(agent_id: str) -> AgentFacts | None:
    """Nothing: no agent is known here, as in the control plane."""
    return None


def _text(event: Event, name: str) -> str | None:
    """``event``'s text field ``name``, if it has one set."""
    value = getattr(event, name, None)
    return value if isinstance(value, str) else None


def _describe_agent(agent: AgentFacts | None) -> dict[str, AttributeValue | None]:
    """The attributes saying what's known of ``agent``: its task, but for the planner's, which
    is no task, its role and its runtime; none for an agent that isn't known."""
    if agent is None:
        return {}
    return {
        "orbit.task.id": attribute_task(agent.task_id),
        "orbit.role": agent.role,
        "orbit.runtime": agent.runtime,
    }


def describe_event(envelope: EventEnvelope, agent: AgentFacts | None) -> dict[str, AttributeValue]:
    """The attributes of ``envelope``'s record, each only when known: its event's type, its
    ``seq``, workspace and session, the agent, turn and tool call its event names, and what's
    known of that ``agent``."""
    event = envelope.payload
    known: dict[str, AttributeValue | None] = {
        "orbit.event.type": event.type,
        "orbit.seq": envelope.seq,
        "orbit.workspace.id": envelope.workspace,
        "orbit.session.id": envelope.session,
        "orbit.agent.id": _text(event, "agent_id"),
        "orbit.turn.id": _text(event, "turn_id"),
        "gen_ai.tool.call.id": _text(event, "call_id"),
        **_describe_agent(agent),
    }
    return {name: value for name, value in known.items() if value is not None}


def tell_severity(event: Event) -> Severity:
    """How severe ``event``'s record is: a warning for a failed tool call, an error for an
    error, and information for the rest."""
    match event:
        case ToolCallFinished(is_error=True):
            return "warn"
        case ErrorOccurred():
            return "error"
        case _:
            return "info"


def record_event(telemetry: Telemetry, envelope: EventEnvelope, find_agent: FindAgent) -> None:
    """Send ``envelope``'s event whole as a record of ``telemetry``'s, under the span its trace
    context names, with what ``find_agent`` knows of its agent; nothing for an event answering
    one connection."""
    event = envelope.payload
    if isinstance(event, CONNECTION_EVENTS):
        return
    agent_id = _text(event, "agent_id")
    agent = None if agent_id is None else find_agent(agent_id)
    telemetry.record(
        EVENT_RECORD,
        event.model_dump(mode="json"),
        describe_event(envelope, agent),
        tell_severity(event),
        telemetry.carried(envelope),
    )


@dataclass(frozen=True)
class AcceptedOutcome:
    """That a command was accepted."""


@dataclass(frozen=True)
class RefusedOutcome:
    """That a command was refused with ``code``."""

    code: str


type CommandOutcome = AcceptedOutcome | RefusedOutcome
"""How a command came out."""

ACCEPTED = AcceptedOutcome()


def describe_command(
    envelope: CommandEnvelope, scope: CommandScope, outcome: CommandOutcome
) -> dict[str, AttributeValue]:
    """The attributes of the record of the command in ``envelope``, sent as ``scope`` says and
    come out as ``outcome`` says, each only when known: its type and id, its workspace, session
    and client, its outcome and, when refused, its code."""
    known: dict[str, AttributeValue | None] = {
        "orbit.command.type": envelope.payload.type,
        "orbit.command.id": envelope.command_id,
        "orbit.workspace.id": scope.workspace,
        "orbit.session.id": scope.session,
        "orbit.client": scope.client,
        **_describe_outcome(outcome),
    }
    return {name: value for name, value in known.items() if value is not None}


def _describe_outcome(outcome: CommandOutcome) -> dict[str, AttributeValue]:
    """The attributes saying how a command came out as ``outcome`` says."""
    match outcome:
        case RefusedOutcome(code=code):
            return {"orbit.command.outcome": "refused", "orbit.command.code": code}
        case AcceptedOutcome():
            return {"orbit.command.outcome": "accepted"}
        case _:
            assert_never(outcome)


def tell_command_severity(outcome: CommandOutcome) -> Severity:
    """How severe the record of a command come out as ``outcome`` says is: information when
    accepted, a warning when refused, and an error when refused as ``internal``, as orbit failed
    partway."""
    match outcome:
        case RefusedOutcome(code=code):
            return "error" if code == INTERNAL else "warn"
        case AcceptedOutcome():
            return "info"
        case _:
            assert_never(outcome)


def record_command(
    telemetry: Telemetry,
    envelope: CommandEnvelope,
    scope: CommandScope,
    outcome: CommandOutcome,
    span: Span,
) -> None:
    """Send the command in ``envelope``, sent as ``scope`` says, whole as a record of
    ``telemetry``'s under its command ``span``, saying it came out as ``outcome`` says."""
    telemetry.record(
        COMMAND_RECORD,
        envelope.payload.model_dump(mode="json"),
        describe_command(envelope, scope, outcome),
        tell_command_severity(outcome),
        span,
    )


def describe_told(launch: AgentLaunch, skills: Sequence[str]) -> dict[str, object]:
    """The body of ``launch``'s record: what its agent is told, its prompt and instructions, the
    settings it runs with, the ``skills`` delivered to it, by name, in order, and the orbit tools
    it may call."""
    settings = launch.settings
    return {
        "prompt": launch.prompt,
        "instructions": launch.instructions,
        "model": settings.model,
        "effort": settings.effort,
        "workspace_level": settings.workspace_level,
        "web": settings.web,
        "skills": list(skills),
        "tools": list(launch.tools),
    }


def describe_launch(launch: AgentLaunch, runtime: str) -> dict[str, AttributeValue]:
    """The attributes of ``launch``'s record: its agent, the agent's task, but for the
    planner's, which is no task, its role, the ``runtime`` it runs on, and its workspace and
    session."""
    agent = launch.agent
    known: dict[str, AttributeValue | None] = {
        "orbit.agent.id": agent.id,
        "orbit.task.id": attribute_task(agent.task_id),
        "orbit.role": agent.role,
        "orbit.runtime": runtime,
        "orbit.workspace.id": launch.workspace_id,
        "orbit.session.id": launch.session_id,
    }
    return {name: value for name, value in known.items() if value is not None}


def record_launch(
    telemetry: Telemetry, launch: AgentLaunch, runtime: str, skills: Sequence[str], span: Span
) -> None:
    """Send ``launch``, handed to its agent on ``runtime`` and delivering ``skills``, as a
    record of ``telemetry``'s under its agent's process ``span``."""
    telemetry.record(
        LAUNCH_RECORD,
        describe_told(launch, skills),
        describe_launch(launch, runtime),
        parent=span,
    )
