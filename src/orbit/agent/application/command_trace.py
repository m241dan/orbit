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
    client: str | None = None
    workspace: str | None = None
    session: str | None = None


@dataclass(frozen=True)
class AcceptedOutcome:
    pass


@dataclass(frozen=True)
class RefusedOutcome:
    code: str
    message: str
    failure: Exception = field(compare=False)


type CommandOutcome = AcceptedOutcome | RefusedOutcome

ACCEPTED = AcceptedOutcome()


@contextmanager
def command_span(
    telemetry: Telemetry,
    envelope: CommandEnvelope,
    scope: CommandScope,
    task_status: TaskStatus | None = None,
) -> Iterator[Span]:
    """The span of the command in ``envelope``, current for the block, a child of the remote span
    it carries, if any; an error escaping the block is recorded on it."""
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
    span.set_attributes(describe_outcome(outcome))
    if isinstance(outcome, RefusedOutcome) and _is_orbits_failure(outcome.failure):
        span.error(outcome.message, outcome.failure)


def _is_orbits_failure(failure: Exception) -> bool:
    return not isinstance(failure, Refused)


def describe_outcome(outcome: CommandOutcome) -> dict[str, AttributeValue]:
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
    return drop_unknown(
        {
            AttributeKey.COMMAND_TYPE: envelope.payload.type,
            AttributeKey.WORKSPACE_ID: scope.workspace,
            AttributeKey.SESSION_ID: scope.session,
            AttributeKey.CLIENT: scope.client,
        }
    )


def name_targets(command: Command) -> dict[str, AttributeValue]:
    found: dict[str, AttributeValue | None] = {
        AttributeKey.TASK_ID: find_named_task(command),
        AttributeKey.AGENT_ID: find_target_agent(command),
        AttributeKey.TRIGGER: find_target_trigger(command),
        AttributeKey.CONSULTATION_ID: find_target_consultation(command),
        AttributeKey.TOOL_CALL_ID: find_target_tool_call(command),
        AttributeKey.DECISION: find_decision(command),
    }
    return drop_unknown(found)
