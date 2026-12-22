"""Every event orbit publishes, sent whole as an ``orbit.event`` log record, but for those
answering one connection, greetings and re-sends for a viewer."""

import asyncio
import json
from collections.abc import Mapping
from typing import Any

from opentelemetry.sdk._logs import ReadableLogRecord
from opentelemetry.sdk.trace import ReadableSpan

from orbit.agent.api import ControlPlane, PlaneParts
from orbit.agent.application.content_trace import AgentFacts, decide_event_severity, describe_event
from orbit.agent.application.control_plane import _ControlEvents
from orbit.agent.application.outbox import Outbox, Seqs
from orbit.agent.domain.usage import UsageFetch, UsageReport
from orbit.protocol import (
    CODER,
    PLAN_TASK,
    PLANNER,
    AgentStarted,
    ErrorOccurred,
    Event,
    EventEnvelope,
    Notice,
    ReasoningMessage,
    SendMessage,
    Snapshot,
    ToolCallFinished,
    TurnStarted,
    UsageChanged,
    UsageLimit,
)
from orbit.tracing import RecordName, SpanName
from tests.agent_fakes import (
    FakeStore,
    claims_done,
    close,
    events_until,
    greeted,
    idle,
    outbox_for,
    proposes_two,
    publish,
    run,
    send,
    session_for,
)
from tests.connection_helpers import joined, until
from tests.protocol_examples import EVENTS
from tests.telemetry_helpers import Traced

ONE = Notice(message="one")
LIMITS = (UsageLimit(label="Session", percent=60.0),)
CODER_FACTS = AgentFacts(role=CODER, task_id="t1", runtime="claude")
FAILED = ToolCallFinished(
    turn_id="turn-1", agent_id="agent-1", call_id="call-1", output="no", is_error=True
)


def traced_outbox(traced: Traced, facts: AgentFacts | None = CODER_FACTS) -> Outbox:
    """An outbox of the workspace ``w1``, in the session ``a``, recording with ``traced``, its
    agents' lookup finding ``facts`` for any agent."""
    outbox = outbox_for(lambda: "a", FakeStore())
    outbox.workspace = "w1"
    outbox.telemetry = traced.telemetry
    outbox.find_agent = lambda agent_id: facts
    return outbox


def attributes(record: ReadableLogRecord) -> Mapping[str, Any]:
    return record.log_record.attributes or {}


def of_type(traced: Traced, kind: str) -> list[ReadableLogRecord]:
    """The ``orbit.event`` records of events of type ``kind``."""
    return [
        r for r in traced.records(RecordName.EVENT) if attributes(r)["orbit.event.type"] == kind
    ]


def ids(span: ReadableSpan) -> tuple[int, int]:
    """``span``'s trace and span id."""
    assert span.context is not None
    return span.context.trace_id, span.context.span_id


def record_ids(record: ReadableLogRecord) -> tuple[int | None, int | None]:
    return record.log_record.trace_id, record.log_record.span_id


def stamped(outbox: Outbox, event: Event) -> EventEnvelope:
    """The envelope ``outbox`` stamps ``event`` in as it publishes it."""
    sent: list[EventEnvelope] = []
    outbox.deliver = sent.append
    outbox.put_nowait(event)
    return sent[0]


def test_an_events_attributes_name_its_place_its_agent_and_what_the_desk_knows_of_it() -> None:
    envelope = EventEnvelope(seq=7, workspace="w1", session="a", payload=FAILED)

    assert describe_event(envelope, CODER_FACTS) == {
        "orbit.event.type": "tool_call_finished",
        "orbit.seq": 7,
        "orbit.workspace.id": "w1",
        "orbit.session.id": "a",
        "orbit.agent.id": "agent-1",
        "orbit.turn.id": "turn-1",
        "gen_ai.tool.call.id": "call-1",
        "orbit.task.id": "t1",
        "orbit.role": CODER,
        "orbit.runtime": "claude",
    }


def test_an_event_belonging_nowhere_has_only_its_type_and_seq() -> None:
    envelope = EventEnvelope(seq=1, payload=UsageChanged())

    assert describe_event(envelope, None) == {"orbit.event.type": "usage_changed", "orbit.seq": 1}


def test_the_planners_task_is_no_task() -> None:
    envelope = EventEnvelope(seq=1, payload=TurnStarted(turn_id="turn-1", agent_id="agent-1"))
    planner = AgentFacts(role=PLANNER, task_id=PLAN_TASK, runtime="claude")

    assert "orbit.task.id" not in describe_event(envelope, planner)
    assert describe_event(envelope, planner)["orbit.role"] == PLANNER


def test_an_agent_whose_roles_runtime_is_unknown_has_no_runtime() -> None:
    envelope = EventEnvelope(seq=1, payload=TurnStarted(turn_id="turn-1", agent_id="agent-1"))
    facts = AgentFacts(role="gone", task_id="t1", runtime=None)

    assert "orbit.runtime" not in describe_event(envelope, facts)


def test_a_failed_tool_call_warns_an_error_is_an_error_and_the_rest_inform() -> None:
    finished = FAILED.model_copy(update={"is_error": False})

    assert decide_event_severity(FAILED) == "warn"
    assert decide_event_severity(ErrorOccurred(code="internal", message="no")) == "error"
    assert decide_event_severity(finished) == "info"
    assert decide_event_severity(ONE) == "info"


async def test_a_published_event_is_a_record_of_its_whole_json_under_its_envelopes_span() -> None:
    traced = Traced()
    outbox = traced_outbox(traced)
    with traced.telemetry.span("orbit.command"):
        envelope = stamped(outbox, ONE)

    [record] = traced.records(RecordName.EVENT)
    [command] = traced.spans("orbit.command")
    assert json.loads(str(record.log_record.body)) == ONE.model_dump(mode="json")
    assert record.log_record.severity_text == "INFO"
    assert record_ids(record) == ids(command)
    assert dict(attributes(record)) == {
        "orbit.event.type": "notice",
        "orbit.seq": envelope.seq,
        "orbit.workspace.id": "w1",
        "orbit.session.id": "a",
    }
    await outbox.close()


async def test_a_failed_tool_call_is_a_warning_with_its_calls_id() -> None:
    traced = Traced()
    outbox = traced_outbox(traced)
    stamped(outbox, FAILED)

    [record] = traced.records(RecordName.EVENT)
    assert record.log_record.severity_text == "WARN"
    assert attributes(record)["gen_ai.tool.call.id"] == "call-1"
    await outbox.close()


async def test_a_published_reasoning_message_is_a_record_of_its_type() -> None:
    traced = Traced()
    reasoning = ReasoningMessage(turn_id="turn-1", agent_id="agent-1", text="Check the tests.")
    outbox = traced_outbox(traced)
    stamped(outbox, reasoning)

    [record] = of_type(traced, "reasoning_message")
    assert json.loads(str(record.log_record.body)) == reasoning.model_dump(mode="json")
    assert attributes(record)["orbit.turn.id"] == "turn-1"
    await outbox.close()


async def test_an_error_is_an_error_record() -> None:
    traced = Traced()
    outbox = traced_outbox(traced)
    stamped(outbox, ErrorOccurred(agent_id="agent-1", code="internal", message="x"))

    [record] = traced.records(RecordName.EVENT)
    assert record.log_record.severity_text == "ERROR"
    await outbox.close()


async def test_answers_to_one_connection_greetings_and_re_sends_for_a_viewer_are_no_records() -> (
    None
):
    traced = Traced()
    outbox = traced_outbox(traced)
    answers = [
        e.payload for e in EVENTS if isinstance(e.payload, Snapshot) or e.payload.type == "catalog"
    ]
    for answer in answers:
        stamped(outbox, answer)
    outbox.stamp(ONE, logged=False)
    outbox.stamp(ONE, "b")

    assert len(answers) == 2
    assert traced.records(RecordName.EVENT) == []
    await outbox.close()


async def test_a_control_plane_event_is_a_record_without_a_workspace() -> None:
    traced = Traced()
    outbox = traced_outbox(traced)
    stamped(outbox, UsageChanged())

    [record] = traced.records(RecordName.EVENT)
    assert "orbit.workspace.id" not in attributes(record)
    assert "orbit.session.id" not in attributes(record)
    await outbox.close()


async def test_an_event_of_an_agent_the_desk_no_longer_knows_carries_its_id_alone() -> None:
    traced = Traced()
    outbox = traced_outbox(traced, facts=None)
    stamped(outbox, TurnStarted(turn_id="turn-1", agent_id="agent-9"))

    [record] = traced.records(RecordName.EVENT)
    assert attributes(record)["orbit.agent.id"] == "agent-9"
    assert not {"orbit.task.id", "orbit.role", "orbit.runtime"} & set(attributes(record))
    await outbox.close()


async def test_without_telemetry_a_published_event_records_nothing_and_is_delivered_as_ever() -> (
    None
):
    outbox = outbox_for(lambda: "a", FakeStore())

    assert stamped(outbox, ONE) == EventEnvelope(seq=1, session="a", payload=ONE)
    await outbox.close()


async def test_a_coders_turn_is_a_record_under_its_turn_span_with_what_the_desk_knows() -> None:
    traced = Traced()
    session, _, _ = session_for(claims_done, telemetry=traced.telemetry)
    events = await asyncio.wait_for(run(session), 5)
    await close(session)

    [started] = [e for e in events if isinstance(e, AgentStarted)]
    [turn] = [e for e in events if isinstance(e, TurnStarted)]
    [announced] = of_type(traced, "agent_started")
    [record] = of_type(traced, "turn_started")
    [agent_turn] = traced.spans(SpanName.AGENT_TURN)
    assert dict(attributes(record)) == {
        "orbit.event.type": "turn_started",
        "orbit.seq": attributes(record)["orbit.seq"],
        "orbit.workspace.id": session.workspace_id,
        "orbit.session.id": attributes(announced)["orbit.session.id"],
        "orbit.agent.id": started.agent_id,
        "orbit.turn.id": turn.turn_id,
        "orbit.task.id": started.task_id,
        "orbit.role": CODER,
        "orbit.runtime": "claude",
    }
    assert attributes(record)["orbit.seq"] > attributes(announced)["orbit.seq"]
    assert record_ids(record) == ids(agent_turn)


async def test_an_event_of_an_agent_closed_before_its_published_carries_its_id_alone() -> None:
    traced = Traced()
    session, _, _ = session_for(claims_done, telemetry=traced.telemetry)
    await asyncio.wait_for(run(session), 5)
    await publish(session, TurnStarted(turn_id="late", agent_id="agent-1"))
    await close(session)

    [record] = [
        r for r in of_type(traced, "turn_started") if attributes(r)["orbit.turn.id"] == "late"
    ]
    assert attributes(record)["orbit.agent.id"] == "agent-1"
    assert "orbit.role" not in attributes(record)


async def test_a_planners_event_is_a_record_under_its_turn_span_without_a_task() -> None:
    traced = Traced()
    host, _, launcher = session_for(telemetry=traced.telemetry)
    plane = ControlPlane([host], parts=PlaneParts(telemetry=traced.telemetry))
    launcher.planner_turns = [proposes_two]
    await send(plane, SendMessage(agent=PLANNER, text="Plan."))
    await events_until(plane, idle("planner"))
    await close(plane)

    [record] = of_type(traced, "turn_started")
    [agent_turn] = traced.spans(SpanName.AGENT_TURN)
    assert attributes(record)["orbit.role"] == PLANNER
    assert "orbit.task.id" not in attributes(record)
    assert record_ids(record) == ids(agent_turn)


async def fetch_limits() -> UsageFetch:
    """A usage report of :data:`LIMITS`."""
    return UsageReport(LIMITS)


async def test_the_control_planes_own_event_is_a_record_without_a_workspace() -> None:
    traced = Traced()
    host, _, _ = session_for(telemetry=traced.telemetry)
    plane = ControlPlane([host], fetch_limits, parts=PlaneParts(telemetry=traced.telemetry))
    await greeted(plane)
    await events_until(plane, lambda event: isinstance(event, UsageChanged))
    await close(plane)

    [record] = of_type(traced, "usage_changed")
    assert "orbit.workspace.id" not in attributes(record)


async def test_a_later_connections_greeting_with_the_latest_usage_is_no_second_record() -> None:
    traced = Traced()
    host, _, _ = session_for(telemetry=traced.telemetry)
    plane = ControlPlane([host], fetch_limits, parts=PlaneParts(telemetry=traced.telemetry))
    await greeted(plane)
    await events_until(plane, lambda event: isinstance(event, UsageChanged))
    later = await joined(plane, "later")
    arrived = await until(later, lambda event: isinstance(event, UsageChanged))
    await close(plane)

    assert arrived[-1] == UsageChanged(limits=LIMITS)
    assert len(of_type(traced, "usage_changed")) == 1


def test_the_control_planes_greetings_and_re_sends_for_a_viewer_are_no_records() -> None:
    traced = Traced()
    events = _ControlEvents(Seqs(), lambda: (), traced.telemetry)
    events.stamp(ONE, logged=False)
    events.stamp(ErrorOccurred(code="internal", message="no"), logged=False)
    events.stamp(ONE, "b")

    assert traced.records(RecordName.EVENT) == []
