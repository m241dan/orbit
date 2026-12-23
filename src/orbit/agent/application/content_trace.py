from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import assert_never

from orbit.agent.application.command_trace import (
    AcceptedOutcome,
    CommandOutcome,
    CommandScope,
    RefusedOutcome,
    describe_outcome,
    describe_scope,
)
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
from orbit.tracing import (
    AttributeKey,
    AttributeValue,
    RecordName,
    Severity,
    Span,
    Telemetry,
    drop_unknown,
)


@dataclass(frozen=True)
class AgentFacts:
    role: str
    task_id: str
    runtime: str | None


type FindAgent = Callable[[str], AgentFacts | None]


def find_no_agent(agent_id: str) -> AgentFacts | None:
    return None


def _find_text(event: Event, name: str) -> str | None:
    value = getattr(event, name, None)
    return value if isinstance(value, str) else None


def _describe_agent(agent: AgentFacts | None) -> dict[str, AttributeValue | None]:
    if agent is None:
        return {}
    return {
        AttributeKey.TASK_ID: attribute_task(agent.task_id),
        AttributeKey.ROLE: agent.role,
        AttributeKey.RUNTIME: agent.runtime,
    }


def describe_event(envelope: EventEnvelope, agent: AgentFacts | None) -> dict[str, AttributeValue]:
    event = envelope.payload
    known: dict[str, AttributeValue | None] = {
        AttributeKey.EVENT_TYPE: event.type,
        AttributeKey.SEQ: envelope.seq,
        AttributeKey.WORKSPACE_ID: envelope.workspace,
        AttributeKey.SESSION_ID: envelope.session,
        AttributeKey.AGENT_ID: _find_text(event, "agent_id"),
        AttributeKey.TURN_ID: _find_text(event, "turn_id"),
        AttributeKey.GEN_AI_TOOL_CALL_ID: _find_text(event, "call_id"),
        **_describe_agent(agent),
    }
    return drop_unknown(known)


def decide_event_severity(event: Event) -> Severity:
    match event:
        case ToolCallFinished(is_error=True):
            return "warn"
        case ErrorOccurred():
            return "error"
        case _:
            return "info"


def record_event(telemetry: Telemetry, envelope: EventEnvelope, find_agent: FindAgent) -> None:
    event = envelope.payload
    if not telemetry.keeps_records or isinstance(event, CONNECTION_EVENTS):
        return
    agent_id = _find_text(event, "agent_id")
    agent = None if agent_id is None else find_agent(agent_id)
    telemetry.record(
        RecordName.EVENT,
        event.model_dump(mode="json"),
        describe_event(envelope, agent),
        decide_event_severity(event),
        telemetry.carried(envelope),
    )


def describe_command(
    envelope: CommandEnvelope, scope: CommandScope, outcome: CommandOutcome
) -> dict[str, AttributeValue]:
    return {
        **describe_scope(envelope, scope),
        AttributeKey.COMMAND_ID: envelope.command_id,
        **describe_outcome(outcome),
    }


def decide_command_severity(outcome: CommandOutcome) -> Severity:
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
    if not telemetry.keeps_records:
        return
    telemetry.record(
        RecordName.COMMAND,
        envelope.payload.model_dump(mode="json"),
        describe_command(envelope, scope, outcome),
        decide_command_severity(outcome),
        span,
    )


def compose_launch_body(launch: AgentLaunch, skills: Sequence[str]) -> dict[str, object]:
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
    agent = launch.agent
    known: dict[str, AttributeValue | None] = {
        AttributeKey.AGENT_ID: agent.id,
        AttributeKey.TASK_ID: attribute_task(agent.task_id),
        AttributeKey.ROLE: agent.role,
        AttributeKey.RUNTIME: runtime,
        AttributeKey.WORKSPACE_ID: launch.workspace_id,
        AttributeKey.SESSION_ID: launch.session_id,
    }
    return drop_unknown(known)


def record_launch(
    telemetry: Telemetry, launch: AgentLaunch, runtime: str, skills: Sequence[str], span: Span
) -> None:
    if not telemetry.keeps_records:
        return
    telemetry.record(
        RecordName.AGENT_LAUNCH,
        compose_launch_body(launch, skills),
        describe_launch(launch, runtime),
        parent=span,
    )
