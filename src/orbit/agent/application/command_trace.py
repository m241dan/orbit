"""Tracing a command: the ``orbit.command`` span it's handled in, from when it's received until
its outcome is published (the remaining spans plan's decision 7).

The span is the current one while the command is handled, so the work it does synchronously
nests under it and the events it publishes, its outcome among them, carry its trace context.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from orbit.agent.domain.command_targets import (
    find_decision,
    find_named_task,
    find_target_agent,
    find_target_consultation,
    find_target_tool_call,
    find_target_trigger,
)
from orbit.agent.domain.refusals import Refused
from orbit.protocol import Command, CommandEnvelope, TaskStatus
from orbit.tracing import (
    AttributeKey,
    AttributeValue,
    CommandOutcomeValue,
    Span,
    SpanName,
    Telemetry,
    use_span,
)

COMMAND_SPAN = SpanName.COMMAND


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
        attributes[AttributeKey.TASK_STATUS] = task_status
    with use_span(telemetry.carried(envelope)), telemetry.span(COMMAND_SPAN, attributes) as span:
        yield span


def accepted(span: Span) -> None:
    """Record on ``span`` that its command was accepted."""
    span.set_attributes({AttributeKey.COMMAND_OUTCOME: CommandOutcomeValue.ACCEPTED})


def refused(span: Span, code: str, message: str, failure: Exception) -> None:
    """Record on ``span`` that its command was refused with ``code`` for ``failure``: as an error
    with ``message`` unless it's a refusal, which is the command's doing, not orbit's."""
    span.set_attributes(
        {AttributeKey.COMMAND_OUTCOME: CommandOutcomeValue.REFUSED, AttributeKey.COMMAND_CODE: code}
    )
    if not isinstance(failure, Refused):
        span.error(message, failure)


def _identity(envelope: CommandEnvelope, scope: CommandScope) -> dict[str, AttributeValue]:
    """The attributes the span of the command in ``envelope``, sent as ``scope`` says, starts
    with: those of ``scope`` that are known."""
    known = {
        AttributeKey.WORKSPACE_ID: scope.workspace,
        AttributeKey.SESSION_ID: scope.session,
        AttributeKey.CLIENT: scope.client,
    }
    attributes: dict[str, AttributeValue] = {AttributeKey.COMMAND_TYPE: envelope.payload.type}
    attributes.update({name: value for name, value in known.items() if value is not None})
    return attributes


def name_targets(command: Command) -> dict[str, AttributeValue]:
    """The attributes naming what ``command`` targets and what it decides, those it has."""
    found: dict[str, AttributeValue | None] = {
        AttributeKey.TASK_ID: find_named_task(command),
        AttributeKey.AGENT_ID: find_target_agent(command),
        AttributeKey.TRIGGER: find_target_trigger(command),
        AttributeKey.CONSULTATION_ID: find_target_consultation(command),
        AttributeKey.TOOL_CALL_ID: find_target_tool_call(command),
        AttributeKey.DECISION: find_decision(command),
    }
    return {name: value for name, value in found.items() if value is not None}
