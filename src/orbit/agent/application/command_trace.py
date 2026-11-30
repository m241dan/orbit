"""Tracing a command: the ``orbit.command`` span it's handled in, from when it's received until
its outcome is published (the remaining spans plan's decision 7).

The span is the current one while the command is handled, so the work it does synchronously
nests under it and the events it publishes, its outcome among them, carry its trace context.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import assert_never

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
    drop_unknown,
    use_span,
)


@dataclass(frozen=True)
class CommandScope:
    """Who sent a command and what it's for: the name of the ``client`` that sent it, and the
    ids of the ``workspace`` and ``session`` it's for, each if known."""

    client: str | None = None
    workspace: str | None = None
    session: str | None = None


@dataclass(frozen=True)
class AcceptedOutcome:
    """That a command was accepted."""


@dataclass(frozen=True)
class RefusedOutcome:
    """That a command was refused with ``code``, saying ``message``, for ``failure``, the
    exception that refused it; two refusals with the same code and message are equal whatever
    their failures."""

    code: str
    message: str
    failure: Exception = field(compare=False)


type CommandOutcome = AcceptedOutcome | RefusedOutcome
"""How a command came out."""

ACCEPTED = AcceptedOutcome()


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
    attributes = {
        **describe_scope(envelope, scope),
        **name_targets(envelope.payload),
        **drop_unknown({AttributeKey.TASK_STATUS: task_status}),
    }
    with (
        use_span(telemetry.carried(envelope)),
        telemetry.span(SpanName.COMMAND, attributes) as span,
    ):
        yield span


def record_outcome(span: Span, outcome: CommandOutcome) -> None:
    """Record on ``span`` how its command came out, as ``outcome`` says, and, when it was
    refused for a failure other than a :class:`Refused`, record that failure as an error with
    the refusal's message."""
    span.set_attributes(describe_outcome(outcome))
    if isinstance(outcome, RefusedOutcome) and _is_orbits_failure(outcome.failure):
        span.error(outcome.message, outcome.failure)


def _is_orbits_failure(failure: Exception) -> bool:
    """Whether ``failure`` is orbit's own, not a :class:`Refused`, which is the command's
    doing."""
    return not isinstance(failure, Refused)


def describe_outcome(outcome: CommandOutcome) -> dict[str, AttributeValue]:
    """The attributes saying how a command came out as ``outcome`` says."""
    match outcome:
        case RefusedOutcome(code=code):
            return {
                AttributeKey.COMMAND_OUTCOME: CommandOutcomeValue.REFUSED,
                AttributeKey.COMMAND_CODE: code,
            }
        case AcceptedOutcome():
            return {AttributeKey.COMMAND_OUTCOME: CommandOutcomeValue.ACCEPTED}
        case _:
            assert_never(outcome)


def describe_scope(envelope: CommandEnvelope, scope: CommandScope) -> dict[str, AttributeValue]:
    """The attributes naming the command in ``envelope`` and where it's from, as ``scope``
    says: its type, and its workspace, session and client, those that are known."""
    return drop_unknown(
        {
            AttributeKey.COMMAND_TYPE: envelope.payload.type,
            AttributeKey.WORKSPACE_ID: scope.workspace,
            AttributeKey.SESSION_ID: scope.session,
            AttributeKey.CLIENT: scope.client,
        }
    )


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
    return drop_unknown(found)
