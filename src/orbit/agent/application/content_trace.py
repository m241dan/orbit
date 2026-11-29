"""Content logs: each event orbit publishes, sent whole as an ``orbit.event`` log record tied to
the span its envelope names, with the ids that place it and what the desk knows of its agent
(the agent-analysis telemetry plan's decisions 3, 4 and 26).

Events answering one connection aren't sent: they're copies of what's sent already.
"""

from collections.abc import Callable
from dataclasses import dataclass

from orbit.protocol import (
    CONNECTION_EVENTS,
    PLAN_TASK,
    ErrorOccurred,
    Event,
    EventEnvelope,
    ToolCallFinished,
)
from orbit.tracing import AttributeValue, Severity, Telemetry

EVENT_RECORD = "orbit.event"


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
        "orbit.task.id": None if agent.task_id == PLAN_TASK else agent.task_id,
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
