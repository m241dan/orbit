"""Tracing a command: the ``orbit.command`` span it's handled in, from when it's received until
its outcome is published (the remaining spans plan's decision 7).

The span is the current one while the command is handled, so the work it does synchronously
nests under it and the events it publishes, its outcome among them, carry its trace context.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from orbit.agent.domain.refusals import Refused
from orbit.protocol import (
    AcceptTask,
    AddTask,
    CancelAgent,
    CancelTurn,
    Command,
    CommandEnvelope,
    DecideApproval,
    DecideToolCall,
    EditTask,
    FireTrigger,
    ReleaseHold,
    RemoveTask,
    TaskStatus,
)
from orbit.tracing import AttributeValue, Span, Telemetry, use_span

COMMAND_SPAN = "orbit.command"

OUTCOME = "orbit.command.outcome"
CODE = "orbit.command.code"

TASK_ID = "orbit.task.id"
TASK_STATUS = "orbit.task.status"
AGENT_ID = "orbit.agent.id"
TRIGGER = "orbit.trigger"
CONSULTATION_ID = "orbit.consultation.id"
TOOL_CALL_ID = "orbit.tool_call.id"
DECISION = "orbit.decision"

_DECISIONS: dict[type[Command], str] = {
    AddTask: "added",
    AcceptTask: "accepted",
    EditTask: "edited",
    RemoveTask: "removed",
    CancelAgent: "cancelled",
    CancelTurn: "cancelled",
    ReleaseHold: "released",
}


@dataclass(frozen=True)
class CommandScope:
    """Who sent a command and what it's for: the name of the ``client`` that sent it, and the
    ids of the ``workspace`` and ``session`` it's for, each if known."""

    client: str | None = None
    workspace: str | None = None
    session: str | None = None


@contextmanager
def command_span(
    telemetry: Telemetry,
    envelope: CommandEnvelope,
    scope: CommandScope,
    task_status: TaskStatus | None = None,
) -> Iterator[Span]:
    """The span of the command in ``envelope``, sent as ``scope`` says, current for the block:
    a child of the remote span ``envelope`` carries, if it carries one, else starting its own
    trace, naming what the command targets and decides and the ``task_status`` of the task it
    names before it's handled, if known. An error escaping the block is recorded on it."""
    attributes = _identity(envelope, scope)
    attributes.update(name_targets(envelope.payload))
    if task_status is not None:
        attributes[TASK_STATUS] = task_status
    with use_span(telemetry.carried(envelope)), telemetry.span(COMMAND_SPAN, attributes) as span:
        yield span


def accepted(span: Span) -> None:
    """Record on ``span`` that its command was accepted."""
    span.set_attributes({OUTCOME: "accepted"})


def refused(span: Span, code: str, message: str, failure: Exception) -> None:
    """Record on ``span`` that its command was refused with ``code`` for ``failure``: as an error
    with ``message`` unless it's a refusal, which is the command's doing, not orbit's."""
    span.set_attributes({OUTCOME: "refused", CODE: code})
    if not isinstance(failure, Refused):
        span.error(message, failure)


def _identity(envelope: CommandEnvelope, scope: CommandScope) -> dict[str, AttributeValue]:
    """The attributes the span of the command in ``envelope``, sent as ``scope`` says, starts
    with: those of ``scope`` that are known."""
    known = {
        "orbit.workspace.id": scope.workspace,
        "orbit.session.id": scope.session,
        "orbit.client": scope.client,
    }
    attributes: dict[str, AttributeValue] = {"orbit.command.type": envelope.payload.type}
    attributes.update({name: value for name, value in known.items() if value is not None})
    return attributes


def find_named_task(command: Command) -> str | None:
    """The id of the task ``command`` names, if it names one."""
    return command.task_id if isinstance(command, AcceptTask | EditTask | RemoveTask) else None


def name_targets(command: Command) -> dict[str, AttributeValue]:
    """The attributes naming what ``command`` targets and what it decides, those it has."""
    task_id = find_named_task(command)
    named = {} if task_id is None else {TASK_ID: task_id}
    return {**named, **_name_target(command), **_name_decision(command)}


def _name_target(command: Command) -> dict[str, AttributeValue]:
    """The attributes naming the agent, trigger, consultation or tool call ``command``
    targets, if it targets one."""
    match command:
        case CancelAgent(agent_id=agent_id):
            return {AGENT_ID: agent_id}
        case FireTrigger(trigger=trigger):
            return {TRIGGER: trigger}
        case DecideApproval(consultation=consultation):
            return {CONSULTATION_ID: consultation}
        case DecideToolCall(call=call):
            return {TOOL_CALL_ID: call}
        case _:
            return {}


def _name_decision(command: Command) -> dict[str, AttributeValue]:
    """The attribute naming the decision ``command`` makes, if it makes one: the user's own for
    an approval or tool call, else what's done to the task, agent, turn or hold."""
    if isinstance(command, DecideApproval | DecideToolCall):
        return {DECISION: command.decision}
    decision = _DECISIONS.get(type(command))
    return {} if decision is None else {DECISION: decision}
