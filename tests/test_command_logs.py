"""Every command the control plane handles, connection plumbing included, sent whole as an
``orbit.command`` log record under its command span, with how it came out."""

import json
from collections.abc import Mapping
from typing import Any

import pytest
from opentelemetry.sdk._logs import ReadableLogRecord
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.trace import StatusCode

from orbit.agent.api import ControlPlane, HostParts, PlaneParts, WorkspaceHost
from orbit.agent.application.command_trace import (
    ACCEPTED,
    CommandOutcome,
    CommandScope,
    RefusedOutcome,
    command_span,
    record_outcome,
)
from orbit.agent.application.content_trace import (
    decide_command_severity,
    describe_command,
    record_command,
)
from orbit.agent.domain.refusals import Refused
from orbit.protocol import (
    BUSY,
    INTERNAL,
    INVALID,
    AcceptTask,
    AddWorkspace,
    CommandEnvelope,
    RemoveTask,
    TaskSpec,
)
from orbit.tracing import RecordName, SpanName
from tests.agent_fakes import (
    ATTACH_ID,
    COMMAND_ID,
    HELLO,
    HELLO_ID,
    WORKSPACE,
    FakeStore,
    board_of,
    close,
    frontend,
    greeted,
    host_of,
    send,
    session_for,
)
from tests.connection_helpers import say
from tests.plane_fakes import FakeSource, welcomed
from tests.task_clocks import NOW
from tests.telemetry_helpers import Traced
from tests.waiting import eventually

TASK = TaskSpec(prompt="Add a flag.")
ACCEPT = CommandEnvelope(command_id="c9", payload=AcceptTask(task_id="1"))
PASSWORD = "s3cretPassw0rd"
CREDENTIAL_URL = f"https://alice:{PASSWORD}@git.example.com/repo.git"


def _plane(traced: Traced) -> ControlPlane:
    """A control plane serving a host, both traced by ``traced``."""
    host, _, _ = session_for(telemetry=traced.telemetry)
    return ControlPlane([host], parts=PlaneParts(telemetry=traced.telemetry))


def _attributes(record: ReadableLogRecord) -> Mapping[str, Any]:
    return record.log_record.attributes or {}


def _record(traced: Traced, kind: str) -> ReadableLogRecord:
    """The one ``orbit.command`` record of a command of type ``kind``."""
    [record] = [
        r
        for r in traced.records(RecordName.COMMAND)
        if _attributes(r)["orbit.command.type"] == kind
    ]
    return record


def _span(traced: Traced, kind: str) -> ReadableSpan:
    """The one command span of a command of type ``kind``."""
    [span] = [
        s
        for s in traced.spans(SpanName.COMMAND)
        if (s.attributes or {})["orbit.command.type"] == kind
    ]
    return span


def _ids(span: ReadableSpan) -> tuple[int, int]:
    assert span.context is not None
    return span.context.trace_id, span.context.span_id


def _record_ids(record: ReadableLogRecord) -> tuple[int | None, int | None]:
    return record.log_record.trace_id, record.log_record.span_id


def test_an_accepted_commands_attributes_name_it_its_place_its_client_and_its_outcome() -> None:
    scope = CommandScope(client="orbit-tests", workspace="w1", session="a")

    assert describe_command(ACCEPT, scope, ACCEPTED) == {
        "orbit.command.type": "accept_task",
        "orbit.command.id": "c9",
        "orbit.workspace.id": "w1",
        "orbit.session.id": "a",
        "orbit.client": "orbit-tests",
        "orbit.command.outcome": "accepted",
    }


BUSY_REFUSAL = RefusedOutcome(BUSY, "Busy.", Refused(BUSY, "Busy."))
INTERNAL_REFUSAL = RefusedOutcome(INTERNAL, "Failed.", RuntimeError("boom"))


def test_a_refused_command_from_nowhere_has_its_type_id_outcome_and_code_alone() -> None:
    assert describe_command(ACCEPT, CommandScope(), BUSY_REFUSAL) == {
        "orbit.command.type": "accept_task",
        "orbit.command.id": "c9",
        "orbit.command.outcome": "refused",
        "orbit.command.code": BUSY,
    }


def test_refusals_with_the_same_code_and_message_are_equal_whatever_their_failures() -> None:
    assert RefusedOutcome(BUSY, "Busy.", RuntimeError("one")) == BUSY_REFUSAL


def test_an_accepted_command_informs_a_refused_one_warns_and_an_internal_failure_errs() -> None:
    assert decide_command_severity(ACCEPTED) == "info"
    assert decide_command_severity(BUSY_REFUSAL) == "warn"
    assert decide_command_severity(INTERNAL_REFUSAL) == "error"


def _trace_outcome(
    scope: CommandScope, outcome: CommandOutcome
) -> tuple[ReadableSpan, Mapping[str, Any]]:
    """The command span and the record attributes of ``ACCEPT``, sent as ``scope`` says and
    come out as ``outcome`` says."""
    traced = Traced()
    with command_span(traced.telemetry, ACCEPT, scope) as span:
        record_outcome(span, outcome)
        record_command(traced.telemetry, ACCEPT, scope, outcome, span)
    [record] = traced.records(RecordName.COMMAND)
    return _span(traced, "accept_task"), _attributes(record)


def _exception_events(span: ReadableSpan) -> list[Mapping[str, Any]]:
    """The attributes of the ``exception`` events on ``span``."""
    return [event.attributes or {} for event in span.events if event.name == "exception"]


def _outcome_attributes(attributes: Mapping[str, Any]) -> dict[str, Any]:
    """The outcome and code among ``attributes``, those present."""
    return {
        key: value
        for key, value in attributes.items()
        if key in {"orbit.command.outcome", "orbit.command.code"}
    }


def test_an_accepted_commands_span_and_record_say_only_accepted_and_carry_no_error() -> None:
    span, record = _trace_outcome(CommandScope(), ACCEPTED)

    for attributes in (span.attributes or {}, record):
        assert _outcome_attributes(attributes) == {"orbit.command.outcome": "accepted"}
    assert span.status.status_code is StatusCode.UNSET
    assert not _exception_events(span)


def test_a_refused_commands_span_and_record_both_say_refused_with_its_code() -> None:
    span, record = _trace_outcome(CommandScope(), BUSY_REFUSAL)

    for attributes in (span.attributes or {}, record):
        assert _outcome_attributes(attributes) == {
            "orbit.command.outcome": "refused",
            "orbit.command.code": BUSY,
        }


def test_a_refusal_for_a_refused_leaves_the_command_span_without_an_error() -> None:
    span, _ = _trace_outcome(CommandScope(), BUSY_REFUSAL)

    assert span.status.status_code is StatusCode.UNSET
    assert not _exception_events(span)


def test_a_refusal_for_any_other_failure_errs_with_its_message_and_that_exception() -> None:
    span, record = _trace_outcome(CommandScope(), INTERNAL_REFUSAL)

    assert _outcome_attributes(span.attributes or {}) == {
        "orbit.command.outcome": "refused",
        "orbit.command.code": INTERNAL,
    }
    assert _outcome_attributes(record) == _outcome_attributes(span.attributes or {})
    assert span.status.status_code is StatusCode.ERROR
    assert span.status.description == "Failed."
    [event] = _exception_events(span)
    assert event["exception.type"] == "RuntimeError"
    assert event["exception.message"] == "boom"


def test_an_unknown_workspace_session_and_client_are_left_off_the_span_and_record() -> None:
    span, record = _trace_outcome(CommandScope(), ACCEPTED)

    for attributes in (span.attributes or {}, record):
        assert attributes["orbit.command.type"] == "accept_task"
        assert not {"orbit.workspace.id", "orbit.session.id", "orbit.client"} & set(attributes)


def test_a_known_workspace_session_and_client_are_on_both_the_span_and_record() -> None:
    scope = CommandScope(client="orbit-tests", workspace="w1", session="a")
    span, record = _trace_outcome(scope, ACCEPTED)

    for attributes in (span.attributes or {}, record):
        assert attributes["orbit.workspace.id"] == "w1"
        assert attributes["orbit.session.id"] == "a"
        assert attributes["orbit.client"] == "orbit-tests"


async def test_an_accepted_command_is_a_record_of_its_whole_json_under_its_command_span() -> None:
    traced = Traced()
    plane = _plane(traced)
    host = host_of(plane)
    board_of(host).add_draft(TASK, "planner")
    await send(plane, AcceptTask(task_id="1"))
    session_id = host.saved_session.id
    await close(plane)

    record = _record(traced, "accept_task")
    assert json.loads(str(record.log_record.body)) == {"type": "accept_task", "task_id": "1"}
    assert record.log_record.severity_text == "INFO"
    assert dict(_attributes(record)) == {
        "orbit.command.type": "accept_task",
        "orbit.command.id": COMMAND_ID,
        "orbit.workspace.id": WORKSPACE,
        "orbit.session.id": session_id,
        "orbit.client": "orbit-tests",
        "orbit.command.outcome": "accepted",
    }
    assert _record_ids(record) == _ids(_span(traced, "accept_task"))


async def test_removing_a_running_task_is_a_warning_with_its_refusals_code() -> None:
    traced = Traced()
    plane = _plane(traced)
    board = board_of(host_of(plane))
    board.add_draft(TASK, "planner")
    board.set_status("1", "running", NOW)
    await send(plane, RemoveTask(task_id="1"))
    await close(plane)

    record = _record(traced, "remove_task")
    assert record.log_record.severity_text == "WARN"
    assert _attributes(record)["orbit.command.outcome"] == "refused"
    assert _attributes(record)["orbit.command.code"] == BUSY


async def test_a_command_whose_handling_fails_is_an_error_record(
    caplog: pytest.LogCaptureFixture,
) -> None:
    traced = Traced()
    store = FakeStore()
    store.list_failure = ValueError("the disk is gone")
    plane = ControlPlane(
        [WorkspaceHost(HostParts(store=store))], parts=PlaneParts(telemetry=traced.telemetry)
    )
    await frontend(plane).send(CommandEnvelope(command_id=HELLO_ID, payload=HELLO))
    await close(plane)

    record = _record(traced, "hello")
    assert record.log_record.severity_text == "ERROR"
    assert _attributes(record)["orbit.command.code"] == INTERNAL


async def test_a_hello_and_an_attach_are_records_too() -> None:
    traced = Traced()
    plane = _plane(traced)
    await greeted(plane)
    await close(plane)

    hello = _record(traced, "hello")
    attach = _record(traced, "attach")
    assert json.loads(str(hello.log_record.body)) == HELLO.model_dump(mode="json")
    assert _attributes(hello)["orbit.command.id"] == HELLO_ID
    assert _attributes(attach)["orbit.command.id"] == ATTACH_ID
    assert _attributes(attach)["orbit.command.outcome"] == "accepted"
    assert _record_ids(attach) == _ids(_span(traced, "attach"))


async def test_an_accepted_clone_records_its_url_with_no_password() -> None:
    traced = Traced()
    source = FakeSource()
    plane = ControlPlane(workspaces=source, parts=PlaneParts(telemetry=traced.telemetry))
    connection = await welcomed(plane)
    await say(connection, "clone", AddWorkspace(url=CREDENTIAL_URL))
    await eventually(lambda: source.opened)
    await plane.close()

    record = _record(traced, "add_workspace")
    assert _attributes(record)["orbit.command.outcome"] == "accepted"
    assert json.loads(str(record.log_record.body))["url"] == (
        "https://[redacted:url-credential]@git.example.com/repo.git"
    )
    assert not [r for r in traced.logs.get_finished_logs() if PASSWORD in str(r.log_record.body)]


async def test_a_refused_clone_records_its_url_with_no_password() -> None:
    traced = Traced()
    plane = _plane(traced)
    await send(plane, AddWorkspace(url=CREDENTIAL_URL))
    await close(plane)

    record = _record(traced, "add_workspace")
    assert _attributes(record)["orbit.command.code"] == INVALID
    assert PASSWORD not in str(record.log_record.body)
    assert "[redacted:url-credential]" in str(record.log_record.body)
