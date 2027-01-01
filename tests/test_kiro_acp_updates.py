import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.domain.runtimes import Failure
from orbit.agent.domain.usage_limits import kiro_failure
from orbit.agent.external.acp_client import AcpError, parse_error
from orbit.agent.external.kiro_acp_updates import KiroAcpTranslation, McpState
from orbit.protocol import (
    AGENT_FAILED,
    AssistantMessage,
    ErrorOccurred,
    Event,
    ReasoningMessage,
    ToolCallFinished,
    ToolCallStarted,
    TurnEndReason,
    TurnFinished,
    Usage,
)
from tests.kiro_messages import PLANTED, UNREADABLE_SHAPE, build_unreadable_failed_call

ACP = Path(__file__).parent / "fixtures" / "kiro" / "acp"
ELAPSED = timedelta(seconds=2)


def sent(name: str) -> list[dict[str, Any]]:
    lines = [json.loads(line) for line in (ACP / name).read_text().splitlines()]
    return [line["message"] for line in lines if line["direction"] == "out"]


def last_prompt_result(messages: list[dict[str, Any]]) -> dict[str, Any]:
    results = [m["result"] for m in messages if "stopReason" in (m.get("result") or {})]
    result: dict[str, Any] = results[-1]
    return result


def turn_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ends = [i for i, m in enumerate(messages) if "stopReason" in (m.get("result") or {})]
    start = ends[-2] + 1 if len(ends) > 1 else 0
    return messages[start : ends[-1]]


def translated(name: str) -> list[Event]:
    messages = sent(name)
    translation = KiroAcpTranslation("t")
    fed = [event for message in turn_messages(messages) for event in translation.feed(message)]
    return [*fed, *translation.finish(last_prompt_result(messages), ELAPSED)]


def completions(name: str) -> list[dict[str, Any]]:
    metas = [kiro_meta(m) for m in sent(name) if m.get("method") == "session/update"]
    return [m for m in metas if m.get("kind") == "turn_completion" and not m.get("replay")]


def kiro_meta(notification: dict[str, Any]) -> dict[str, Any]:
    meta: dict[str, Any] = notification["params"]["update"].get("_meta", {}).get("kiro", {})
    return meta


def summed_credits(name: str) -> float:
    summaries = [summary for meta in completions(name) for summary in meta["promptTurnSummaries"]]
    return float(sum(summary["usage"] for summary in summaries if summary["unit"] == "credit"))


def update(kind: str, **fields: Any) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "method": "session/update",
        "params": {"sessionId": "s", "update": {"sessionUpdate": kind, **fields}},
    }


def chunk(kind: str, text: str, **fields: Any) -> dict[str, Any]:
    return update(kind, content={"type": "text", "text": text}, **fields)


def summary(**kiro: Any) -> dict[str, Any]:
    return update("session_info_update", _meta={"kiro": kiro})


def completion(*usages: tuple[str, float], **kiro: Any) -> dict[str, Any]:
    summaries = [{"unit": unit, "usage": usage} for unit, usage in usages]
    return summary(kind="turn_completion", promptTurnSummaries=summaries, **kiro)


def tool_call(**fields: Any) -> dict[str, Any]:
    return update("tool_call", **{"toolCallId": "c", "title": "Reading", **fields})


def call_update(**fields: Any) -> dict[str, Any]:
    return update("tool_call_update", **{"toolCallId": "c", **fields})


def fed(*messages: dict[str, Any]) -> list[Event]:
    translation = KiroAcpTranslation("t")
    return [event for message in messages for event in translation.feed(message)]


def finished(*messages: dict[str, Any], result: dict[str, Any] | None = None) -> list[Event]:
    translation = KiroAcpTranslation("t")
    events = [event for message in messages for event in translation.feed(message)]
    return [*events, *translation.finish(result or {"stopReason": "end_turn"}, ELAPSED)]


def test_plain_gives_the_reply_then_the_completed_turn_with_its_credits() -> None:
    assert translated("plain.jsonl") == [
        AssistantMessage(turn_id="t", text="Ok"),
        TurnFinished(
            turn_id="t",
            reason="completed",
            usage=Usage(credits=summed_credits("plain.jsonl"), duration_ms=1140),
        ),
    ]


def orbit_tool_calls() -> list[tuple[ToolCallStarted, ToolCallFinished]]:
    events = translated("orbit-tools.jsonl")
    ends = {event.call_id: event for event in events if isinstance(event, ToolCallFinished)}
    return [(e, ends[e.call_id]) for e in events if isinstance(e, ToolCallStarted)]


def test_orbit_tools_starts_each_orbit_tool_with_its_unwrapped_arguments() -> None:
    assert [(start.name, start.arguments) for start, _ in orbit_tool_calls()] == [
        ("@orbit/get_task", {}),
        ("@orbit/report_progress", {"note": "capturing"}),
        ("@orbit/complete_task", {"summary": "done"}),
    ]


def test_orbit_tools_finishes_each_orbit_tool_with_orbits_reply() -> None:
    assert [(end.output, end.is_error) for _, end in orbit_tool_calls()] == [
        (
            "Capture this run for orbit's fixtures: call report_progress with the note"
            " `capturing`, then call complete_task with the summary `done`. Do nothing else.",
            False,
        ),
        ("Noted.", False),
        ("Verified: the work is done.", False),
    ]


def test_orbit_tools_reports_the_failed_call_as_an_error() -> None:
    errors = [
        event
        for event in translated("orbit-tools.jsonl")
        if isinstance(event, ToolCallFinished) and event.is_error
    ]

    assert [error.output for error in errors] == [
        'Unknown tool_id "orbit::get_task<arg_key>arguments</arg_key><arg_value>{}". Use an exact'
        " id from the deferred tools catalog (namespace::tool_name), and load it with tool_load"
        " first."
    ]


def test_resumed_turn_turns_only_its_new_answer_into_messages() -> None:
    messages = sent("resume-second.jsonl")
    translation = KiroAcpTranslation("t")
    events = [event for message in messages for event in translation.feed(message)]
    texts = [event.text for event in events if isinstance(event, AssistantMessage)]

    assert texts == [
        "The number you asked me to remember is **7421**.\n\nNow let me fetch my task.",
        "Now I'll execute the task exactly as instructed.",
    ]
    assert translation.finish(last_prompt_result(messages), ELAPSED)[-1] == TurnFinished(
        turn_id="t",
        reason="completed",
        usage=Usage(credits=summed_credits("resume-second.jsonl"), duration_ms=9690),
    )


def test_replayed_updates_give_nothing() -> None:
    replayed = {"_meta": {"kiro": {"replay": True}}}

    assert finished(
        chunk("agent_message_chunk", "old", **replayed),
        tool_call(**replayed),
        completion(("credit", 1.0), replay=True),
    ) == [TurnFinished(turn_id="t", reason="completed", usage=Usage(duration_ms=2000))]


def test_thoughts_then_an_answer_give_reasoning_then_a_message() -> None:
    assert finished(
        chunk("agent_thought_chunk", "Looking at "),
        chunk("agent_thought_chunk", "the file"),
        chunk("agent_message_chunk", "Fixed it"),
    )[:-1] == [
        ReasoningMessage(turn_id="t", text="Looking at the file"),
        AssistantMessage(turn_id="t", text="Fixed it"),
    ]


def test_a_thought_between_answers_is_released_as_reasoning_in_order() -> None:
    assert finished(
        chunk("agent_message_chunk", "A"),
        chunk("agent_thought_chunk", "B"),
        chunk("agent_message_chunk", "C"),
    )[:-1] == [
        AssistantMessage(turn_id="t", text="A"),
        ReasoningMessage(turn_id="t", text="B"),
        AssistantMessage(turn_id="t", text="C"),
    ]


def test_empty_thought_chunk_gives_nothing() -> None:
    assert finished(chunk("agent_thought_chunk", ""))[:-1] == []


def test_chunk_without_text_gives_nothing_and_keeps_the_message_joining() -> None:
    assert finished(
        chunk("agent_message_chunk", "a"),
        update("agent_thought_chunk", content={"type": "image"}),
        chunk("agent_message_chunk", "b"),
    )[:-1] == [AssistantMessage(turn_id="t", text="ab")]


def test_message_is_released_when_a_tool_call_starts() -> None:
    assert fed(chunk("agent_message_chunk", "Reading."), tool_call()) == [
        AssistantMessage(turn_id="t", text="Reading."),
        ToolCallStarted(turn_id="t", call_id="c", name="Reading", arguments={}),
    ]


def test_tool_call_takes_kiros_tool_name_over_its_title() -> None:
    assert fed(tool_call(_meta={"kiro": {"toolName": "read"}}, rawInput={"path": "a"})) == [
        ToolCallStarted(turn_id="t", call_id="c", name="read", arguments={"path": "a"})
    ]


def test_tool_call_drops_the_purpose_argument_from_wrapped_and_plain_input() -> None:
    wrapped = {"tool_id": "x::y", "arguments": {"a": 1, "__tool_use_purpose": "why"}}

    assert [
        event.arguments
        for event in fed(
            tool_call(rawInput=wrapped),
            tool_call(rawInput={"b": 2, "__tool_use_purpose": "why"}),
        )
        if isinstance(event, ToolCallStarted)
    ] == [{"a": 1}, {"b": 2}]


def test_tool_call_keeps_input_with_arguments_but_no_tool_id() -> None:
    raw = {"arguments": {"a": 1}}

    assert fed(tool_call(rawInput=raw)) == [
        ToolCallStarted(turn_id="t", call_id="c", name="Reading", arguments=raw)
    ]


def test_unended_tool_call_update_gives_nothing() -> None:
    assert fed(call_update(status="in_progress")) == []


@pytest.mark.parametrize(
    ("raw", "output"),
    [
        (None, ""),
        ({"items": [{"Text": "one"}, {"Text": "two"}]}, "one\ntwo"),
        (
            {"items": [{"Json": {"content": [{"type": "text", "text": "a"}, {"type": "image"}]}}]},
            "a",
        ),
        ({"content": [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]}, "a\nb"),
        ({"items": [{"Json": {"content": "x"}}, 3]}, '{"items": [{"Json": {"content": "x"}}, 3]}'),
        ({"exitStatus": 0}, '{"exitStatus": 0}'),
    ],
)
def test_finished_tool_call_output_is_its_texts_or_else_its_json(
    raw: dict[str, Any] | None, output: str
) -> None:
    assert fed(call_update(status="completed", rawOutput=raw)) == [
        ToolCallFinished(turn_id="t", call_id="c", output=output)
    ]


@pytest.mark.parametrize(
    "raw",
    [
        {"isError": True, "content": [{"type": "text", "text": "boom"}]},
        {"items": [{"Json": {"isError": True, "content": [{"type": "text", "text": "boom"}]}}]},
    ],
)
def test_mcp_result_marked_as_an_error_is_an_error(raw: dict[str, Any]) -> None:
    assert fed(call_update(status="completed", rawOutput=raw)) == [
        ToolCallFinished(turn_id="t", call_id="c", output="boom", is_error=True)
    ]


@pytest.mark.parametrize(
    ("output_fields", "output"),
    [
        ({"rawOutput": "Tool read failed: no such file"}, "Tool read failed: no such file"),
        ({"rawOutput": '{"message": "not read"}'}, '{"message": "not read"}'),
        ({"rawOutput": ["first", {"Text": "second"}]}, '["first", {"Text": "second"}]'),
        ({"rawOutput": 3}, "3"),
        ({"rawOutput": 2.5}, "2.5"),
        ({"rawOutput": False}, "false"),
        ({"rawOutput": None}, ""),
        ({}, ""),
    ],
)
def test_failed_tool_call_of_any_output_shape_is_an_error_and_the_turn_goes_on(
    output_fields: dict[str, Any], output: str
) -> None:
    assert finished(
        call_update(toolCallId="call-1", status="failed", **output_fields),
        chunk("agent_message_chunk", "Trying another way."),
    )[:-1] == [
        ToolCallFinished(turn_id="t", call_id="call-1", output=output, is_error=True),
        AssistantMessage(turn_id="t", text="Trying another way."),
    ]


def test_failed_tool_call_with_an_object_output_keeps_its_message() -> None:
    assert fed(call_update(status="failed", rawOutput={"message": "denied"})) == [
        ToolCallFinished(turn_id="t", call_id="c", output="denied", is_error=True)
    ]


def test_list_output_holding_an_item_marked_as_an_error_is_an_error() -> None:
    raw = [{"type": "text", "text": "ok"}, {"isError": True}]

    assert fed(call_update(status="completed", rawOutput=raw)) == [
        ToolCallFinished(turn_id="t", call_id="c", output=json.dumps(raw), is_error=True)
    ]


@pytest.mark.parametrize(
    ("raw", "output"),
    [
        ("isError", "isError"),
        (["isError", 1, None, {"isError": False}], '["isError", 1, null, {"isError": false}]'),
        (7, "7"),
        (True, "true"),
    ],
)
def test_completed_output_of_another_shape_is_not_an_error(raw: object, output: str) -> None:
    assert fed(call_update(status="completed", rawOutput=raw)) == [
        ToolCallFinished(turn_id="t", call_id="c", output=output)
    ]


def test_unknown_notifications_and_updates_give_nothing() -> None:
    assert (
        fed(
            {"jsonrpc": "2.0", "method": "_kiro/mcp/status", "params": {}},
            {"jsonrpc": "2.0", "id": 3, "result": {}},
            update("plan", entries=[]),
            summary(kind="context_usage"),
        )
        == []
    )


def test_credits_add_up_across_summaries_counting_only_credit_units() -> None:
    events = finished(
        completion(("credit", 0.25), ("token", 100)),
        completion(("credit", 0.5)),
    )

    assert events == [
        TurnFinished(turn_id="t", reason="completed", usage=Usage(credits=0.75, duration_ms=2000))
    ]


@pytest.mark.parametrize("elapsed_time", [-1, True, "1140"])
def test_summary_duration_that_is_not_a_count_of_milliseconds_is_ignored(
    elapsed_time: object,
) -> None:
    turn_end = finished(completion(elapsedTime=elapsed_time))[-1]

    assert isinstance(turn_end, TurnFinished) and turn_end.usage == Usage(duration_ms=2000)


@pytest.mark.parametrize(
    ("stop_reason", "reason"),
    [
        ("end_turn", "completed"),
        ("cancelled", "cancelled"),
        ("max_tokens", "max_steps"),
        ("max_turn_requests", "max_steps"),
        ("refusal", "completed"),
        (None, "completed"),
    ],
)
def test_stop_reason_decides_how_the_turn_ends(
    stop_reason: str | None, reason: TurnEndReason
) -> None:
    translation = KiroAcpTranslation("t")
    turn_end = translation.finish({"stopReason": stop_reason}, ELAPSED)

    assert [event.reason for event in turn_end if isinstance(event, TurnFinished)] == [reason]
    assert translation.stop_reason == stop_reason


def test_finish_releases_the_held_message_before_the_turn_ends() -> None:
    assert finished(chunk("agent_message_chunk", "Ok")) == [
        AssistantMessage(turn_id="t", text="Ok"),
        TurnFinished(turn_id="t", reason="completed", usage=Usage(duration_ms=2000)),
    ]


def test_turn_with_no_summary_costs_no_credits_and_takes_the_elapsed_time() -> None:
    turn_end = KiroAcpTranslation("t").finish({"stopReason": "end_turn"}, ELAPSED)

    assert turn_end == [
        TurnFinished(turn_id="t", reason="completed", usage=Usage(credits=0, duration_ms=2000))
    ]


@pytest.mark.parametrize(
    "message",
    [
        update("tool_call", title="Reading"),
        update("tool_call_update", status="completed"),
        update("agent_message_chunk"),
        {"jsonrpc": "2.0", "method": "session/update", "params": {}},
        summary(kind="turn_completion"),
        completion(("credit", -1.0)),
        completion(("credit", float("nan"))),
        completion(("credit", "1")),  # type: ignore[arg-type]
        tool_call(_meta="kiro"),
    ],
)
def test_known_message_missing_what_it_must_hold_raises(message: dict[str, Any]) -> None:
    with pytest.raises(RuntimeError, match=r"^Unexpected output from kiro-cli: "):
        KiroAcpTranslation("t").feed(message)


def test_an_unreadable_messages_error_names_its_shape_past_200_characters_without_values() -> None:
    with pytest.raises(RuntimeError) as raised:
        KiroAcpTranslation("t").feed(build_unreadable_failed_call())

    error = str(raised.value)
    assert error == f"Unexpected output from kiro-cli: {UNREADABLE_SHAPE}"
    assert PLANTED not in error
    assert "failed" not in error


def prompt_error(name: str) -> AcpError:
    errors = [message["error"] for message in sent(name) if "error" in message]
    return parse_error(errors[-1])


def failed_message(name: str) -> str:
    events = KiroAcpTranslation("t").fail(prompt_error(name))
    error = events[0]
    assert isinstance(error, ErrorOccurred)
    return error.message


def test_outage_fails_the_turn_with_kiros_message_and_types() -> None:
    error = prompt_error("outage.jsonl")

    assert KiroAcpTranslation("t").fail(error) == [
        ErrorOccurred(
            turn_id="t",
            code=AGENT_FAILED,
            message="Kiro could not load the available models. Please try again."
            " (ModelRegistryUnavailableError, SERVER_ERROR)",
        ),
        TurnFinished(turn_id="t", reason="error", usage=Usage()),
    ]


def test_outage_message_is_kiros_api_not_answering() -> None:
    assert kiro_failure(failed_message("outage.jsonl")) == Failure("api_unavailable")


def test_bad_model_message_names_the_model_and_its_types_and_fails_the_task() -> None:
    message = failed_message("bad-model.jsonl")

    assert "no-such-model" in message
    assert message.endswith("(AgentModelPinUnservableError, CLIENT_ERROR)")
    assert kiro_failure(message) is None


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({}, "Boom"),
        ({"errorType": "X"}, "Boom (X)"),
        ({"retryErrorType": "SERVER_ERROR"}, "Boom (SERVER_ERROR)"),
        ({"errorType": "X", "retryErrorType": "Y", "agentId": "a"}, "Boom (X, Y)"),
        ({"errorType": 3, "retryErrorType": ""}, "Boom"),
    ],
)
def test_fail_names_the_types_kiro_gives_after_its_message(
    data: dict[str, Any], message: str
) -> None:
    events = KiroAcpTranslation("t").fail(AcpError(-32000, "Boom", data))

    assert events[0] == ErrorOccurred(turn_id="t", code=AGENT_FAILED, message=message)


def test_fail_releases_the_held_message_and_counts_the_credits_so_far() -> None:
    translation = KiroAcpTranslation("t")
    translation.feed(chunk("agent_message_chunk", "Half"))
    translation.feed(completion(("credit", 0.5), elapsedTime=300))

    assert translation.fail(AcpError(-32000, "Boom", {})) == [
        AssistantMessage(turn_id="t", text="Half"),
        ErrorOccurred(turn_id="t", code=AGENT_FAILED, message="Boom"),
        TurnFinished(turn_id="t", reason="error", usage=Usage(credits=0.5, duration_ms=300)),
    ]


def mcp_status(*servers: tuple[str, str]) -> dict[str, Any]:
    reported = [{"name": name, "status": status} for name, status in servers]
    return {"jsonrpc": "2.0", "method": "_kiro/mcp/status", "params": {"servers": reported}}


def fed_translation(*messages: dict[str, Any]) -> KiroAcpTranslation:
    translation = KiroAcpTranslation("t")
    for message in messages:
        translation.feed(message)
    return translation


@pytest.mark.parametrize(
    ("name", "state"), [("plain.jsonl", "connected"), ("mcp-unreachable.jsonl", "failed")]
)
def test_mcp_state_ends_as_kiro_last_reported_orbits_server(name: str, state: McpState) -> None:
    assert fed_translation(*sent(name)).mcp_state == state


def test_mcp_state_is_unknown_before_any_status() -> None:
    assert fed_translation().mcp_state == "unknown"
    assert fed_translation(mcp_status()).mcp_state == "unknown"


def test_mcp_status_of_another_server_leaves_the_state() -> None:
    translation = fed_translation(
        mcp_status(("orbit", "connecting")), mcp_status(("other", "failed"))
    )

    assert translation.mcp_state == "connecting"


def test_mcp_status_that_is_not_known_leaves_the_state() -> None:
    assert fed_translation(mcp_status(("orbit", "connected"), ("orbit", "dazed"))).mcp_state == (
        "connected"
    )


@pytest.mark.parametrize(
    ("display_error", "state"),
    [
        ({"errorType": "mcp_connection_error", "message": 'MCP server "orbit" failed'}, "failed"),
        (
            {"errorType": "mcp_connection_error", "message": 'MCP server "other" failed'},
            "connected",
        ),
        ({"errorType": "other_error", "message": 'MCP server "orbit" failed'}, "connected"),
    ],
)
def test_display_error_connecting_to_orbit_fails_the_mcp_state(
    display_error: dict[str, Any], state: McpState
) -> None:
    translation = fed_translation(
        mcp_status(("orbit", "connected")),
        summary(kind="display_error", displayError=display_error),
    )

    assert translation.mcp_state == state


def failed_status(**server: Any) -> dict[str, Any]:
    reported = [{"name": "orbit", "status": "failed", **server}]
    return {"jsonrpc": "2.0", "method": "_kiro/mcp/status", "params": {"servers": reported}}


def orbit_display_error(message: str) -> dict[str, Any]:
    error = {"errorType": "mcp_connection_error", "message": message}
    return summary(kind="display_error", displayError=error)


def test_a_failed_status_keeps_its_error_message() -> None:
    assert fed_translation(failed_status(errorMessage="fetch failed")).mcp_error == "fetch failed"


@pytest.mark.parametrize("server", [{}, {"errorMessage": "  "}, {"errorMessage": 7}])
def test_a_failed_status_without_an_error_message_keeps_no_error(server: dict[str, Any]) -> None:
    assert fed_translation(failed_status(**server)).mcp_error is None


def test_a_connecting_status_drops_an_earlier_error() -> None:
    translation = fed_translation(
        failed_status(errorMessage="fetch failed"), mcp_status(("orbit", "connecting"))
    )

    assert translation.mcp_error is None


def test_a_display_error_keeps_the_reason_after_failed_to_connect() -> None:
    translation = fed_translation(
        orbit_display_error('MCP server "orbit" failed to connect: fetch failed')
    )

    assert translation.mcp_error == "fetch failed"


def test_a_display_error_without_a_reason_keeps_the_error_before_it() -> None:
    translation = fed_translation(
        failed_status(errorMessage="refused"), orbit_display_error('MCP server "orbit" failed')
    )

    assert translation.mcp_error == "refused"


def test_a_failed_status_without_a_message_keeps_the_display_errors_reason() -> None:
    translation = fed_translation(
        orbit_display_error('MCP server "orbit" failed to connect: fetch failed'), failed_status()
    )

    assert translation.mcp_error == "fetch failed"


def test_replaying_an_unreachable_server_keeps_kiros_reason() -> None:
    assert fed_translation(*sent("mcp-unreachable.jsonl")).mcp_error == "fetch failed"


def before_load_response(name: str) -> list[dict[str, Any]]:
    messages = sent(name)
    response = next(i for i, m in enumerate(messages) if m.get("id") == 2)
    return messages[:response]


def test_replayed_after_a_load_that_replays_history() -> None:
    assert fed_translation(*before_load_response("resume-second.jsonl")).replayed


def test_not_replayed_after_a_load_of_an_unknown_session() -> None:
    assert not fed_translation(*before_load_response("unknown-session.jsonl")).replayed


def session_new_result(name: str) -> dict[str, Any]:
    result: dict[str, Any] = next(m["result"] for m in sent(name) if m.get("id") == 2)
    return result


def model_option(result: dict[str, Any]) -> dict[str, Any]:
    option: dict[str, Any] = next(o for o in result["configOptions"] if o["id"] == "model")
    return option


def test_note_session_gives_the_results_model_and_whether_it_takes_effort() -> None:
    result = session_new_result("plain.jsonl")
    option = model_option(result)
    entry = next(e for e in option["options"] if e["value"] == option["currentValue"])
    translation = KiroAcpTranslation("t")
    translation.note_session(result)

    assert translation.model == option["currentValue"]
    assert translation.ignores_effort is (entry["_meta"]["kiro"]["hasEffort"] is False)


def is_config_update(message: dict[str, Any]) -> bool:
    return message.get("method") == "session/update" and (
        message["params"]["update"]["sessionUpdate"] == "config_option_update"
    )


def test_config_option_update_changes_the_model() -> None:
    messages = sent("resume-second.jsonl")
    last_update = [m for m in messages if is_config_update(m)][-1]
    translation = KiroAcpTranslation("t")
    translation.note_session(session_new_result("resume-second.jsonl"))
    first = translation.model
    for message in messages:
        translation.feed(message)

    assert first != translation.model
    assert translation.model == model_option(last_update["params"]["update"])["currentValue"]


def models(current: object, *entries: dict[str, Any]) -> dict[str, Any]:
    option = {"id": "model", "currentValue": current, "options": list(entries)}
    return {"configOptions": [{"id": "mode", "currentValue": "vibe"}, option]}


def entry(value: str, **kiro: Any) -> dict[str, Any]:
    return {"value": value, "_meta": {"kiro": kiro}}


@pytest.mark.parametrize(
    ("result", "model", "ignores"),
    [
        (models("a", entry("a", hasEffort=False)), "a", True),
        (models("a", entry("a", hasEffort=True)), "a", False),
        (models("a", entry("b", hasEffort=False), entry("a")), "a", False),
        (models("a", {"value": "a"}), "a", False),
        (models(7, entry("a", hasEffort=False)), None, False),
        ({"configOptions": [{"id": "mode"}]}, None, False),
        ({"configOptions": "model"}, None, False),
        ({}, None, False),
    ],
)
def test_model_and_effort_are_read_only_from_what_kiro_says(
    result: dict[str, Any], model: str | None, ignores: bool
) -> None:
    translation = KiroAcpTranslation("t")
    translation.note_session(result)

    assert translation.model == model
    assert translation.ignores_effort is ignores


def test_options_without_a_model_option_keep_the_model() -> None:
    translation = KiroAcpTranslation("t")
    translation.note_session(models("a", entry("a", hasEffort=False)))
    translation.feed(update("config_option_update", configOptions=[{"id": "mode"}]))

    assert translation.model == "a"
    assert translation.ignores_effort


def test_a_turn_ending_unfinished_has_the_credits_and_duration_reported_so_far() -> None:
    translation = fed_translation(
        completion(("credit", 0.25)), completion(("credit", 0.5), elapsedTime=1140)
    )

    assert translation.read_uncounted_usage() == Usage(credits=0.75, duration_ms=1140)


def test_a_turn_ending_unfinished_before_any_summary_has_no_usage() -> None:
    translation = fed_translation(chunk("agent_message_chunk", "Half"))

    assert translation.read_uncounted_usage() is None


def test_a_summary_without_credits_still_reports_its_duration() -> None:
    translation = fed_translation(completion(("token", 100), elapsedTime=300))

    assert translation.read_uncounted_usage() == Usage(credits=0, duration_ms=300)


def test_a_finished_turn_has_no_usage_left_uncounted() -> None:
    translation = fed_translation(completion(("credit", 0.5)))
    translation.finish({"stopReason": "end_turn"}, ELAPSED)

    assert translation.read_uncounted_usage() is None


def test_a_failed_turn_has_no_usage_left_uncounted() -> None:
    translation = fed_translation(completion(("credit", 0.5)))
    translation.fail(AcpError(-32000, "Boom", {}))

    assert translation.read_uncounted_usage() is None
