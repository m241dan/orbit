"""Each agent tool call's ``orbit.tool.call`` span, a child of its turn's, current while the
call's events are published."""

import asyncio
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.trace import StatusCode

from orbit.agent.application.agent_trace import AgentProcess, AgentTracing
from orbit.agent.domain.agents import Agent
from orbit.agent.external.kiro_acp_updates import KiroAcpTranslation
from orbit.protocol import (
    CODER,
    Event,
    EventEnvelope,
    ToolCallFinished,
    ToolCallStarted,
    TurnFinished,
    TurnStarted,
)
from orbit.tracing import NoSpan, NoTelemetry, SpanName, current_span
from tests.telemetry_helpers import Traced, traceparent_of

AGENT = Agent(id="agent-1", role=CODER, task_id="t", token="token-1")
KIRO_SHELL = Path(__file__).parent / "fixtures" / "kiro" / "acp" / "shell.jsonl"


def attributes(span: ReadableSpan) -> Mapping[str, Any]:
    assert span.attributes is not None
    return span.attributes


def child_of(child: ReadableSpan, parent: ReadableSpan) -> bool:
    assert child.parent is not None and parent.context is not None
    return bool(child.parent.span_id == parent.context.span_id)


def started(
    call_id: str,
    name: str = "Bash",
    turn_id: str = "t1",
    arguments: Mapping[str, Any] | None = None,
) -> ToolCallStarted:
    return ToolCallStarted(
        turn_id=turn_id,
        agent_id=AGENT.id,
        call_id=call_id,
        name=name,
        arguments={"command": "uv run pytest"} if arguments is None else dict(arguments),
    )


def finished(call_id: str, is_error: bool = False) -> ToolCallFinished:
    return ToolCallFinished(
        turn_id="t1", agent_id=AGENT.id, call_id=call_id, output="secret", is_error=is_error
    )


TURN_STARTED = TurnStarted(turn_id="t1", agent_id=AGENT.id)
TURN_FINISHED = TurnFinished(turn_id="t1", agent_id=AGENT.id, reason="completed")


def publish(traced: Traced, process: AgentProcess, events: list[Event]) -> dict[str, str | None]:
    """Publish ``events`` through ``process``, returning each tool event's traceparent by its
    type and call id."""
    carried: dict[str, str | None] = {}
    for event in events:
        with process.trace_publishing(event):
            envelope = traced.telemetry.carry(EventEnvelope(seq=1, payload=event))
            if isinstance(event, ToolCallStarted | ToolCallFinished):
                carried[f"{event.type}:{event.call_id}"] = envelope.traceparent
    return carried


def test_a_failed_tool_call_is_a_failed_span_under_its_turn_carried_by_its_events() -> None:
    traced = Traced()
    tracing = AgentTracing(traced.telemetry)

    with tracing.process(AGENT, "claude", (), current_span()) as process:
        carried = publish(
            traced,
            process,
            [TURN_STARTED, started("c1"), finished("c1", is_error=True), TURN_FINISHED],
        )

    [turn] = traced.spans(SpanName.AGENT_TURN)
    [call] = traced.spans(SpanName.TOOL_CALL)
    assert child_of(call, turn)
    assert dict(attributes(call)) == {
        "gen_ai.operation.name": "execute_tool",
        "gen_ai.tool.name": "Bash",
        "gen_ai.tool.call.id": "c1",
        "orbit.agent.id": "agent-1",
        "orbit.role": CODER,
        "orbit.runtime": "claude",
        "orbit.tool.outcome": "error",
        "error.type": "tool_error",
        "orbit.tool.program": "uv",
    }
    assert call.status.status_code is StatusCode.ERROR
    assert carried == {
        "tool_call_started:c1": traceparent_of(call),
        "tool_call_finished:c1": traceparent_of(call),
    }


def test_a_successful_tool_call_comes_out_ok_without_an_error() -> None:
    traced = Traced()
    tracing = AgentTracing(traced.telemetry)

    with tracing.process(AGENT, "claude", (), current_span()) as process:
        publish(traced, process, [TURN_STARTED, started("c1"), finished("c1"), TURN_FINISHED])

    [call] = traced.spans(SpanName.TOOL_CALL)
    assert attributes(call)["orbit.tool.outcome"] == "ok"
    assert "error.type" not in attributes(call)
    assert call.status.status_code is StatusCode.UNSET


def test_a_tool_call_open_when_its_turn_finishes_ends_unfinished_before_the_turn() -> None:
    traced = Traced()
    tracing = AgentTracing(traced.telemetry)

    with tracing.process(AGENT, "claude", (), current_span()) as process:
        publish(traced, process, [TURN_STARTED, started("c1"), TURN_FINISHED])

    [turn] = traced.spans(SpanName.AGENT_TURN)
    [call] = traced.spans(SpanName.TOOL_CALL)
    assert attributes(call)["orbit.tool.outcome"] == "unfinished"
    assert (call.end_time or 0) <= (turn.end_time or 0)


def test_a_tool_call_open_when_its_process_is_killed_ends_unfinished() -> None:
    traced = Traced()
    tracing = AgentTracing(traced.telemetry)

    with (
        pytest.raises(asyncio.CancelledError),
        tracing.process(AGENT, "claude", (), current_span()) as process,
    ):
        publish(traced, process, [started("c1", turn_id="t0")])
        raise asyncio.CancelledError

    [process_span] = traced.spans(SpanName.AGENT_PROCESS)
    [call] = traced.spans(SpanName.TOOL_CALL)
    assert child_of(call, process_span)
    assert attributes(call)["orbit.tool.outcome"] == "unfinished"
    assert (call.end_time or 0) <= (process_span.end_time or 0)


def test_a_coders_tool_calls_are_counted_and_timed_by_tool_outcome_role_and_runtime() -> None:
    traced = Traced()
    tracing = AgentTracing(traced.telemetry)

    with tracing.process(AGENT, "claude", (), current_span()) as process:
        events: list[Event] = [
            TURN_STARTED,
            started("c1"),
            finished("c1", is_error=True),
            started("c2", name="Read", arguments={"file_path": "a.py"}),
            finished("c2"),
            TURN_FINISHED,
        ]
        publish(traced, process, events)

    common = {"orbit.role": CODER, "orbit.runtime": "claude"}
    bash = {"gen_ai.tool.name": "Bash", "orbit.tool.outcome": "error", **common}
    read = {"gen_ai.tool.name": "Read", "orbit.tool.outcome": "ok", **common}
    assert sorted(traced.counter("orbit.tool.calls"), key=str) == [(bash, 1), (read, 1)]
    assert sorted(traced.histogram("orbit.tool.call.duration"), key=str) == [(bash, 1), (read, 1)]


def test_an_unfinished_tool_call_is_counted_unfinished() -> None:
    traced = Traced()
    tracing = AgentTracing(traced.telemetry)

    with tracing.process(AGENT, "claude", (), current_span()) as process:
        publish(traced, process, [TURN_STARTED, started("c1"), TURN_FINISHED])

    call = {
        "gen_ai.tool.name": "Bash",
        "orbit.tool.outcome": "unfinished",
        "orbit.role": CODER,
        "orbit.runtime": "claude",
    }
    assert traced.counter("orbit.tool.calls") == [(call, 1)]
    assert traced.histogram("orbit.tool.call.duration") == [(call, 1)]


def test_a_tool_call_finished_with_no_open_call_makes_no_span() -> None:
    traced = Traced()
    tracing = AgentTracing(traced.telemetry)

    with tracing.process(AGENT, "claude", (), current_span()) as process:
        publish(traced, process, [TURN_STARTED])
        with process.trace_publishing(finished("c9")) as span:
            assert span is not process.span
        publish(traced, process, [TURN_FINISHED])

    assert traced.spans(SpanName.TOOL_CALL) == []


def test_two_tool_calls_in_flight_each_end_with_their_own_finish() -> None:
    traced = Traced()
    tracing = AgentTracing(traced.telemetry)

    with tracing.process(AGENT, "claude", (), current_span()) as process:
        carried = publish(
            traced,
            process,
            [
                TURN_STARTED,
                started("c1", "Read"),
                started("c2", "Grep"),
                finished("c2", is_error=True),
                finished("c1"),
                TURN_FINISHED,
            ],
        )

    calls = {
        attributes(span)["gen_ai.tool.call.id"]: span for span in traced.spans(SpanName.TOOL_CALL)
    }
    assert {k: attributes(v)["orbit.tool.outcome"] for k, v in calls.items()} == {
        "c1": "ok",
        "c2": "error",
    }
    assert (calls["c2"].end_time or 0) <= (calls["c1"].end_time or 0)
    assert carried == {
        "tool_call_started:c1": traceparent_of(calls["c1"]),
        "tool_call_started:c2": traceparent_of(calls["c2"]),
        "tool_call_finished:c2": traceparent_of(calls["c2"]),
        "tool_call_finished:c1": traceparent_of(calls["c1"]),
    }


def test_a_tool_call_keeps_its_arguments_and_output_off_the_span() -> None:
    traced = Traced()
    tracing = AgentTracing(traced.telemetry)

    with tracing.process(AGENT, "claude", (), current_span()) as process:
        publish(traced, process, [TURN_STARTED, started("c1"), finished("c1"), TURN_FINISHED])

    [call] = traced.spans(SpanName.TOOL_CALL)
    values = [str(value) for value in attributes(call).values()]
    assert not any("pytest" in value or "secret" in value for value in values)


def traced_call(event: ToolCallStarted) -> ReadableSpan:
    """The span of the tool call ``event`` starts, traced through a turn of an agent's process."""
    traced = Traced()
    tracing = AgentTracing(traced.telemetry)
    with tracing.process(AGENT, "claude", (), current_span()) as process:
        publish(traced, process, [TURN_STARTED, event, finished(event.call_id), TURN_FINISHED])
    [call] = traced.spans(SpanName.TOOL_CALL)
    return call


@pytest.mark.parametrize("name", ["Bash", "PowerShell", "Run Command"])
def test_a_shell_tool_call_names_the_program_its_command_runs(name: str) -> None:
    call = traced_call(started("c1", name, arguments={"command": "git push"}))

    assert attributes(call)["orbit.tool.program"] == "git"


def kiro_shell_call() -> dict[str, Any]:
    """The ``session/update`` in Kiro's recorded shell fixture that announces its shell call."""
    messages = [json.loads(line)["message"] for line in KIRO_SHELL.read_text().splitlines()]
    return next(
        message
        for message in messages
        if message.get("method") == "session/update"
        and message["params"]["update"]["sessionUpdate"] == "tool_call"
    )


def test_a_kiro_shell_call_names_the_program_its_command_runs() -> None:
    [event] = KiroAcpTranslation("t1").feed(kiro_shell_call())
    assert isinstance(event, ToolCallStarted)

    call = traced_call(event)

    assert attributes(call)["orbit.tool.program"] == "echo"


def test_a_tool_call_to_another_tool_names_no_program() -> None:
    call = traced_call(started("c1", "Read", arguments={"command": "git push"}))

    assert "orbit.tool.program" not in attributes(call)


@pytest.mark.parametrize("arguments", [{}, {"command": ["git", "push"]}, {"command": "X=1"}])
def test_a_shell_tool_call_without_a_program_in_its_command_names_none(
    arguments: Mapping[str, Any],
) -> None:
    call = traced_call(started("c1", "Bash", arguments=arguments))

    assert "orbit.tool.program" not in attributes(call)


def test_without_telemetry_a_tool_calls_events_are_published_under_its_no_op_span() -> None:
    tracing = AgentTracing(NoTelemetry())

    with tracing.process(AGENT, "claude", (), current_span()) as process:
        with process.trace_publishing(started("c1", turn_id="t0")) as opening:
            assert isinstance(opening, NoSpan) and opening.name == SpanName.TOOL_CALL
        with process.trace_publishing(finished("c1")) as closing:
            assert closing is opening
        with process.trace_publishing(finished("c1")) as after:
            assert after is process.span


def test_a_repeated_tool_call_start_ends_the_earlier_call_unfinished() -> None:
    traced = Traced()
    tracing = AgentTracing(traced.telemetry)

    with tracing.process(AGENT, "claude", (), current_span()) as process:
        publish(
            traced,
            process,
            [TURN_STARTED, started("c1"), started("c1"), finished("c1"), TURN_FINISHED],
        )

    [turn] = traced.spans(SpanName.AGENT_TURN)
    first, second = traced.spans(SpanName.TOOL_CALL)
    assert attributes(first)["orbit.tool.outcome"] == "unfinished"
    assert attributes(second)["orbit.tool.outcome"] == "ok"
    assert all((call.end_time or 0) <= (turn.end_time or 0) for call in (first, second))


def test_a_tool_call_from_another_turn_is_under_the_process_and_outlives_the_turn() -> None:
    traced = Traced()
    tracing = AgentTracing(traced.telemetry)

    with tracing.process(AGENT, "claude", (), current_span()) as process:
        carried = publish(
            traced,
            process,
            [TURN_STARTED, started("c1", turn_id="t0"), TURN_FINISHED, finished("c1")],
        )

    [process_span] = traced.spans(SpanName.AGENT_PROCESS)
    [turn] = traced.spans(SpanName.AGENT_TURN)
    [call] = traced.spans(SpanName.TOOL_CALL)
    assert child_of(call, process_span)
    assert not child_of(call, turn)
    assert attributes(call)["orbit.tool.outcome"] == "ok"
    assert carried == {
        "tool_call_started:c1": traceparent_of(call),
        "tool_call_finished:c1": traceparent_of(call),
    }
