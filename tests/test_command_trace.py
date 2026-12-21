"""The ``orbit.command`` span each command is handled in: what it is, where it's for, who sent it
and how it came out, under the span its envelope carries, if any, else starting its own trace."""

import pytest
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.trace import StatusCode
from opentelemetry.util.types import AttributeValue

from orbit.agent.api import ControlPlane, HostParts, PlaneParts, WorkspaceHost
from orbit.agent.application.command_trace import name_targets
from orbit.protocol import (
    INTERNAL,
    INVALID,
    PLANNER,
    UNKNOWN,
    AcceptTask,
    AddTask,
    Attach,
    CancelAgent,
    CancelTurn,
    Command,
    CommandAccepted,
    CommandEnvelope,
    CommandRefused,
    DecideApproval,
    DecideToolCall,
    EditTask,
    EventEnvelope,
    FireTrigger,
    ReleaseHold,
    RemoveTask,
    RunTasks,
    SendMessage,
    TaskSpec,
    Welcome,
)
from orbit.tracing import SpanName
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
    queued_envelopes,
    send,
    session_for,
)
from tests.attach_fakes import EARLIER, OPEN, stored, workspace
from tests.telemetry_helpers import Traced, traceparent_of

TASK = TaskSpec(prompt="Add a flag.")

_TYPE = "orbit.command.type"


def _plane(traced: Traced) -> ControlPlane:
    """A control plane serving a host, both traced by ``traced``."""
    host, _, _ = session_for(telemetry=traced.telemetry)
    return ControlPlane([host], parts=PlaneParts(telemetry=traced.telemetry))


def _commands(traced: Traced, kind: str) -> list[ReadableSpan]:
    """The command spans of the commands of type ``kind``, in the order they ended."""
    return [span for span in traced.spans(SpanName.COMMAND) if _attributes(span)[_TYPE] == kind]


def _command(traced: Traced, kind: str) -> ReadableSpan:
    """The one command span of a command of type ``kind``."""
    [span] = _commands(traced, kind)
    return span


def _where(span: ReadableSpan) -> tuple[AttributeValue, AttributeValue]:
    """The ids of the workspace and session the command ``span`` traces is recorded as for."""
    attributes = _attributes(span)
    return attributes["orbit.workspace.id"], attributes["orbit.session.id"]


def _attributes(span: ReadableSpan) -> dict[str, AttributeValue]:
    return dict(span.attributes or {})


def _answer(sent: list[EventEnvelope], command_id: str) -> EventEnvelope:
    """The envelope of the outcome of the command sent as ``command_id``."""
    outcomes = CommandAccepted | CommandRefused | Welcome
    [answer] = [
        envelope
        for envelope in sent
        if isinstance(envelope.payload, outcomes) and envelope.payload.command_id == command_id
    ]
    return answer


def _trace_id(span: ReadableSpan) -> int:
    assert span.context is not None
    return int(span.context.trace_id)


async def test_a_command_is_one_span_naming_it_where_its_for_and_its_client_and_accepted() -> None:
    traced = Traced()
    plane = _plane(traced)
    await send(plane, AddTask(task=TASK))
    sent = queued_envelopes(plane)
    session_id = host_of(plane).saved_session.id
    await close(plane)

    command = _command(traced, "add_task")
    assert _attributes(command) == {
        _TYPE: "add_task",
        "orbit.workspace.id": WORKSPACE,
        "orbit.session.id": session_id,
        "orbit.client": "orbit-tests",
        "orbit.decision": "added",
        "orbit.command.outcome": "accepted",
    }
    assert command.status.status_code is StatusCode.UNSET
    assert _answer(sent, COMMAND_ID).traceparent == traceparent_of(command)


async def test_a_hello_welcomed_is_accepted_naming_its_client_and_its_welcome_carries_it() -> None:
    traced = Traced()
    plane = _plane(traced)
    await frontend(plane).send(CommandEnvelope(command_id=HELLO_ID, payload=HELLO))
    sent = queued_envelopes(plane)
    await close(plane)

    hello = _command(traced, "hello")
    assert _attributes(hello) == {
        _TYPE: "hello",
        "orbit.client": "orbit-tests",
        "orbit.command.outcome": "accepted",
    }
    assert _answer(sent, HELLO_ID).traceparent == traceparent_of(hello)


async def test_a_refused_command_records_its_code_and_its_refusal_carries_it() -> None:
    traced = Traced()
    plane = _plane(traced)
    await frontend(plane).send(CommandEnvelope(command_id=COMMAND_ID, payload=AddTask(task=TASK)))
    sent = queued_envelopes(plane)
    await close(plane)

    command = _command(traced, "add_task")
    assert _attributes(command) == {
        _TYPE: "add_task",
        "orbit.decision": "added",
        "orbit.command.outcome": "refused",
        "orbit.command.code": INVALID,
    }
    assert command.status.status_code is StatusCode.UNSET
    assert _answer(sent, COMMAND_ID).traceparent == traceparent_of(command)


async def test_a_command_records_the_workspace_and_session_its_envelope_names() -> None:
    traced = Traced()
    plane = _plane(traced)
    await greeted(plane)
    envelope = CommandEnvelope(
        command_id=COMMAND_ID, workspace="elsewhere", session="other", payload=RunTasks()
    )
    await frontend(plane).send(envelope)
    await close(plane)

    command = _attributes(_command(traced, "run_tasks"))
    assert (command["orbit.workspace.id"], command["orbit.session.id"]) == ("elsewhere", "other")
    assert command["orbit.command.code"] == UNKNOWN


async def test_a_first_attach_records_the_workspace_and_session_it_names() -> None:
    traced = Traced()
    plane = _plane(traced)
    await greeted(plane)
    sent = queued_envelopes(plane)
    session_id = host_of(plane).saved_session.id
    await close(plane)

    attach = _command(traced, "attach")
    assert _attributes(attach) == {
        _TYPE: "attach",
        "orbit.workspace.id": WORKSPACE,
        "orbit.session.id": session_id,
        "orbit.client": "orbit-tests",
        "orbit.command.outcome": "accepted",
    }
    assert _answer(sent, ATTACH_ID).traceparent == traceparent_of(attach)


async def test_an_attach_to_another_session_records_that_session_not_the_one_viewed() -> None:
    traced = Traced()
    plane = ControlPlane([workspace(stored())], parts=PlaneParts(telemetry=traced.telemetry))
    await greeted(plane)
    switch = Attach(workspace=WORKSPACE, session=EARLIER)
    await frontend(plane).send(CommandEnvelope(command_id=COMMAND_ID, payload=switch))
    await close(plane)

    attaches = _commands(traced, "attach")
    assert [_where(attach) for attach in attaches] == [(WORKSPACE, OPEN), (WORKSPACE, EARLIER)]
    assert _attributes(attaches[-1])["orbit.command.outcome"] == "accepted"


async def test_a_refused_attach_records_the_workspace_and_session_it_names() -> None:
    traced = Traced()
    plane = _plane(traced)
    await frontend(plane).send(CommandEnvelope(command_id=HELLO_ID, payload=HELLO))
    nowhere = Attach(workspace="elsewhere", session="other")
    await frontend(plane).send(CommandEnvelope(command_id=COMMAND_ID, payload=nowhere))
    await close(plane)

    assert _attributes(_command(traced, "attach")) == {
        _TYPE: "attach",
        "orbit.workspace.id": "elsewhere",
        "orbit.session.id": "other",
        "orbit.client": "orbit-tests",
        "orbit.command.outcome": "refused",
        "orbit.command.code": UNKNOWN,
    }


async def test_a_command_whose_handling_fails_has_the_error_status(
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

    hello = _command(traced, "hello")
    assert _attributes(hello)["orbit.command.outcome"] == "refused"
    assert _attributes(hello)["orbit.command.code"] == INTERNAL
    assert hello.status.status_code is StatusCode.ERROR
    assert hello.status.description == "Orbit failed to handle Hello: the disk is gone"
    assert [event.name for event in hello.events] == ["exception"]


async def test_a_command_carrying_a_span_from_another_process_is_its_child() -> None:
    traced, frontend_traced = Traced(), Traced()
    plane = _plane(traced)
    await greeted(plane)
    with frontend_traced.telemetry.span("orbit.tui.action"):
        envelope = frontend_traced.telemetry.carry(
            CommandEnvelope(command_id=COMMAND_ID, payload=AddTask(task=TASK))
        )
    await frontend(plane).send(envelope)
    await close(plane)

    command = _command(traced, "add_task")
    [action] = frontend_traced.spans("orbit.tui.action")
    assert command.parent is not None and action.context is not None
    assert command.parent.is_remote
    assert command.parent.span_id == action.context.span_id
    assert _trace_id(command) == _trace_id(action)


async def test_a_command_carrying_no_trace_context_starts_its_own_trace() -> None:
    traced = Traced()
    plane = _plane(traced)
    with traced.telemetry.span("orbit.connection"):
        await send(plane, AddTask(task=TASK))
    await close(plane)

    command = _command(traced, "add_task")
    [connection] = traced.spans("orbit.connection")
    assert command.parent is None
    assert _trace_id(command) != _trace_id(connection)


@pytest.mark.parametrize(
    ("command", "attributes"),
    [
        (AddTask(task=TASK), {"orbit.decision": "added"}),
        (AcceptTask(task_id="t3"), {"orbit.task.id": "t3", "orbit.decision": "accepted"}),
        (
            EditTask(task_id="t3", task=TASK),
            {"orbit.task.id": "t3", "orbit.decision": "edited"},
        ),
        (RemoveTask(task_id="t3"), {"orbit.task.id": "t3", "orbit.decision": "removed"}),
        (
            CancelAgent(agent_id="agent-7"),
            {"orbit.agent.id": "agent-7", "orbit.decision": "cancelled"},
        ),
        (CancelTurn(), {"orbit.decision": "cancelled"}),
        (ReleaseHold(), {"orbit.decision": "released"}),
        (FireTrigger(trigger="nightly"), {"orbit.trigger": "nightly"}),
        (
            DecideApproval(consultation=2, decision="allow_hour"),
            {"orbit.consultation.id": 2, "orbit.decision": "allow_hour"},
        ),
        (
            DecideToolCall(call=4, decision="deny"),
            {"orbit.tool_call.id": 4, "orbit.decision": "deny"},
        ),
        (SendMessage(agent="planner", text="Hello"), {}),
        (Attach(workspace=WORKSPACE, session="s"), {}),
        (RunTasks(), {}),
    ],
)
def test_a_command_targets_what_it_names_and_records_its_decision(
    command: Command, attributes: dict[str, AttributeValue]
) -> None:
    assert name_targets(command) == attributes


async def test_accepting_a_draft_records_the_task_its_status_before_and_the_decision() -> None:
    traced = Traced()
    plane = _plane(traced)
    await greeted(plane)
    draft = board_of(host_of(plane)).add_draft(TASK, PLANNER)
    await send(plane, AcceptTask(task_id=draft))
    await close(plane)

    command = _attributes(_command(traced, "accept_task"))
    assert command["orbit.command.outcome"] == "accepted"
    assert (command["orbit.task.id"], command["orbit.task.status"]) == (draft, "draft")
    assert command["orbit.decision"] == "accepted"


async def test_removing_a_pending_task_records_its_status_before_and_the_decision() -> None:
    traced = Traced()
    plane = _plane(traced)
    await greeted(plane)
    pending = board_of(host_of(plane)).add(TASK)
    await send(plane, RemoveTask(task_id=pending))
    await close(plane)

    command = _attributes(_command(traced, "remove_task"))
    assert command["orbit.command.outcome"] == "accepted"
    assert (command["orbit.task.status"], command["orbit.decision"]) == ("pending", "removed")


async def test_a_refused_accept_of_an_unknown_task_records_the_task_but_no_status() -> None:
    traced = Traced()
    plane = _plane(traced)
    await send(plane, AcceptTask(task_id="t9"))
    await close(plane)

    command = _attributes(_command(traced, "accept_task"))
    assert command["orbit.command.outcome"] == "refused"
    assert (command["orbit.task.id"], command["orbit.decision"]) == ("t9", "accepted")
    assert "orbit.task.status" not in command


async def test_a_command_for_no_workspace_naming_a_task_records_no_status() -> None:
    traced = Traced()
    plane = _plane(traced)
    await frontend(plane).send(CommandEnvelope(command_id=HELLO_ID, payload=HELLO))
    await frontend(plane).send(
        CommandEnvelope(command_id=COMMAND_ID, payload=RemoveTask(task_id="1"))
    )
    await close(plane)

    command = _attributes(_command(traced, "remove_task"))
    assert command["orbit.command.outcome"] == "refused"
    assert "orbit.task.status" not in command


async def _remove_in(
    traced: Traced, plane: ControlPlane, session: str | None
) -> dict[str, AttributeValue]:
    """The command span's attributes of a ``RemoveTask`` of a pending task ``plane``'s host
    adds to its open session, sent in an envelope for the workspace and ``session``, from a
    connection only greeted, not attached."""
    pending = board_of(host_of(plane)).add(TASK)
    await frontend(plane).send(CommandEnvelope(command_id=HELLO_ID, payload=HELLO))
    remove = RemoveTask(task_id=pending)
    envelope = CommandEnvelope(
        command_id=COMMAND_ID, workspace=WORKSPACE, session=session, payload=remove
    )
    await frontend(plane).send(envelope)
    await close(plane)
    return _attributes(_command(traced, "remove_task"))


async def test_a_command_for_another_session_records_no_status_of_the_open_ones_task() -> None:
    traced = Traced()
    command = await _remove_in(traced, _plane(traced), "other")

    assert command["orbit.session.id"] == "other"
    assert "orbit.task.status" not in command


async def test_a_command_its_envelope_says_is_for_the_open_session_records_its_status() -> None:
    traced = Traced()
    plane = _plane(traced)
    command = await _remove_in(traced, plane, host_of(plane).saved_session.id)

    assert command["orbit.task.status"] == "pending"


async def test_a_command_for_no_session_known_records_the_open_sessions_task_status() -> None:
    traced = Traced()
    command = await _remove_in(traced, _plane(traced), None)

    assert "orbit.session.id" not in command
    assert command["orbit.task.status"] == "pending"


async def test_accepting_a_draft_and_removing_another_counts_each_decision() -> None:
    traced = Traced()
    plane = _plane(traced)
    await greeted(plane)
    board = board_of(host_of(plane))
    draft, other = board.add_draft(TASK, PLANNER), board.add_draft(TASK, PLANNER)
    await send(plane, AcceptTask(task_id=draft))
    await send(plane, RemoveTask(task_id=other))
    await close(plane)

    assert sorted(traced.counter("orbit.decisions"), key=str) == [
        ({_TYPE: "accept_task", "orbit.decision": "accepted"}, 1),
        ({_TYPE: "remove_task", "orbit.decision": "removed"}, 1),
    ]


async def test_a_refused_accept_counts_no_decision() -> None:
    traced = Traced()
    plane = _plane(traced)
    await send(plane, AcceptTask(task_id="t9"))
    await close(plane)

    assert _attributes(_command(traced, "accept_task"))["orbit.command.outcome"] == "refused"
    assert traced.counter("orbit.decisions") == []


async def test_sending_a_message_counts_no_decision() -> None:
    traced = Traced()
    plane = _plane(traced)
    await send(plane, SendMessage(agent="planner", text="Hello"))
    await close(plane)

    assert _commands(traced, "send_message")
    assert traced.counter("orbit.decisions") == []
