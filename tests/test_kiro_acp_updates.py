"""Kiro's ACP notifications, on its V3 engine, translated into orbit's events: from the captured
transcripts, and from messages made up for what they don't show."""

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from orbit.agent.external.kiro_acp_updates import KiroAcpTranslation
from orbit.protocol import (
    AssistantMessage,
    Event,
    ToolCallFinished,
    ToolCallStarted,
    TurnEndReason,
    TurnFinished,
    Usage,
)

ACP = Path(__file__).parent / "fixtures" / "kiro" / "acp"
ELAPSED = timedelta(seconds=2)


def sent(name: str) -> list[dict[str, Any]]:
    """The messages Kiro sent in the ACP fixture ``name``, in order."""
    lines = [json.loads(line) for line in (ACP / name).read_text().splitlines()]
    return [line["message"] for line in lines if line["direction"] == "out"]


def last_prompt_result(messages: list[dict[str, Any]]) -> dict[str, Any]:
    """The result of the last ``session/prompt`` among ``messages``."""
    results = [m["result"] for m in messages if "stopReason" in (m.get("result") or {})]
    result: dict[str, Any] = results[-1]
    return result


def turn_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The ``messages`` Kiro sent after the last ``session/prompt`` result but one."""
    ends = [i for i, m in enumerate(messages) if "stopReason" in (m.get("result") or {})]
    start = ends[-2] + 1 if len(ends) > 1 else 0
    return messages[start : ends[-1]]


def translated(name: str) -> list[Event]:
    """The events of the last turn in the ACP fixture ``name``, as turn ``t``."""
    messages = sent(name)
    translation = KiroAcpTranslation("t")
    fed = [event for message in turn_messages(messages) for event in translation.feed(message)]
    return [*fed, *translation.finish(last_prompt_result(messages), ELAPSED)]


def completions(name: str) -> list[dict[str, Any]]:
    """What Kiro adds under ``_meta.kiro`` to the unreplayed ``turn_completion`` summaries in
    the fixture ``name``."""
    metas = [kiro_meta(m) for m in sent(name) if m.get("method") == "session/update"]
    return [m for m in metas if m.get("kind") == "turn_completion" and not m.get("replay")]


def kiro_meta(notification: dict[str, Any]) -> dict[str, Any]:
    """What Kiro adds under ``_meta.kiro`` to the update a ``notification`` carries."""
    meta: dict[str, Any] = notification["params"]["update"].get("_meta", {}).get("kiro", {})
    return meta


def summed_credits(name: str) -> float:
    """The credits of the unreplayed ``turn_completion`` summaries in the fixture ``name``."""
    summaries = [summary for meta in completions(name) for summary in meta["promptTurnSummaries"]]
    return float(sum(summary["usage"] for summary in summaries if summary["unit"] == "credit"))


def update(kind: str, **fields: Any) -> dict[str, Any]:
    """A ``session/update`` notification of an update of kind ``kind`` with ``fields``."""
    return {
        "jsonrpc": "2.0",
        "method": "session/update",
        "params": {"sessionId": "s", "update": {"sessionUpdate": kind, **fields}},
    }


def chunk(kind: str, text: str, **fields: Any) -> dict[str, Any]:
    """A ``kind`` chunk of ``text``, with ``fields``."""
    return update(kind, content={"type": "text", "text": text}, **fields)


def summary(**kiro: Any) -> dict[str, Any]:
    """Session info carrying ``kiro`` under ``_meta.kiro``."""
    return update("session_info_update", _meta={"kiro": kiro})


def completion(*usages: tuple[str, float], **kiro: Any) -> dict[str, Any]:
    """A ``turn_completion`` summary charging each of ``usages``, in its unit."""
    summaries = [{"unit": unit, "usage": usage} for unit, usage in usages]
    return summary(kind="turn_completion", promptTurnSummaries=summaries, **kiro)


def tool_call(**fields: Any) -> dict[str, Any]:
    """The start of call ``c``, titled ``Reading``, with ``fields``."""
    return update("tool_call", **{"toolCallId": "c", "title": "Reading", **fields})


def call_update(**fields: Any) -> dict[str, Any]:
    """An update of call ``c`` with ``fields``."""
    return update("tool_call_update", **{"toolCallId": "c", **fields})


def fed(*messages: dict[str, Any]) -> list[Event]:
    """The events ``messages`` give, as turn ``t``, before its prompt's result."""
    translation = KiroAcpTranslation("t")
    return [event for message in messages for event in translation.feed(message)]


def finished(*messages: dict[str, Any], result: dict[str, Any] | None = None) -> list[Event]:
    """The events ``messages`` and the prompt's ``result`` give, as turn ``t``."""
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
    """Each tool call started in ``orbit-tools.jsonl``, with its end."""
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


def test_thoughts_then_an_answer_give_two_messages_in_order() -> None:
    assert finished(
        chunk("agent_thought_chunk", "Let me "),
        chunk("agent_thought_chunk", "think."),
        chunk("agent_message_chunk", "Done."),
    )[:-1] == [
        AssistantMessage(turn_id="t", text="Let me think."),
        AssistantMessage(turn_id="t", text="Done."),
    ]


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
