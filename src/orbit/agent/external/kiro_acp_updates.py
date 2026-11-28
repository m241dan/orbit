"""Kiro's ACP notifications, on its V3 engine, translated into orbit's events.

``kiro-cli acp --agent-engine v3`` reports a turn in ``session/update`` notifications. Kiro
streams the agent's answers, and its thoughts, in chunks, which are joined into whole messages;
wraps each MCP call's arguments with the tool's id; replays a resumed session's history, marked as
such, which is no part of the turn; and charges for a turn in credits, which its ``turn_completion``
summary reports. The ``session/prompt`` result ends the turn, with Kiro's reason for stopping.
"""

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from orbit.protocol import (
    AssistantMessage,
    Event,
    ToolCallFinished,
    ToolCallStarted,
    TurnEndReason,
    TurnFinished,
    Usage,
)

# How each of Kiro's stop reasons ends a turn; any other completes it, new ones being harmless.
STOP_REASONS: dict[str, TurnEndReason] = {
    "end_turn": "completed",
    "cancelled": "cancelled",
    "max_tokens": "max_steps",
    "max_turn_requests": "max_steps",
}
# The argument Kiro adds to every tool call, saying why the model makes it.
PURPOSE_ARGUMENT = "__tool_use_purpose"
# The key V3 wraps an MCP call's arguments with, beside the ``arguments`` themselves.
TOOL_ID_KEY = "tool_id"
# The statuses of a tool call that has ended, and the one of a call that failed.
ENDED_STATUSES = ("completed", "failed")
FAILED_STATUS = "failed"
CREDIT = "credit"
TURN_COMPLETION = "turn_completion"
UPDATE_METHOD = "session/update"


@dataclass(frozen=True)
class _Chunk:
    """A piece of the agent's answer, or of its thoughts, as the update ``kind`` says."""

    kind: str
    text: str


class KiroAcpTranslation:
    """Turn ``turn_id``'s events from the notifications Kiro sends during a ``session/prompt``,
    fed one at a time, and from the prompt's result, keeping Kiro's reason for stopping."""

    def __init__(self, turn_id: str) -> None:
        self.turn_id = turn_id
        self.stop_reason: str | None = None
        self._held: _Chunk | None = None  # The message being joined, until another event.
        self._credits = 0.0
        self._duration_ms: int | None = None  # Kiro's, when its summary gives one.

    def feed(self, message: dict[str, Any]) -> list[Event]:
        """The events Kiro's ``message`` completes: none for a notification, or an update, of a
        kind not known here, or for a replayed update. A known message missing what it should
        hold raises RuntimeError."""
        try:
            pieces = self._pieces(message)
        except KeyError, TypeError, AttributeError, ValueError:
            raise RuntimeError(
                f"Unexpected output from kiro-cli: {json.dumps(message)[:200]}"
            ) from None
        return [event for piece in pieces for event in self._joined(piece)]

    def finish(self, result: dict[str, Any], elapsed: timedelta) -> list[Event]:
        """The events the ``session/prompt`` ``result`` completes: the message held, if any,
        then the turn's end, by Kiro's stop reason, costing the credits Kiro reported and taking
        Kiro's duration, or else ``elapsed``."""
        stop_reason = result.get("stopReason")
        self.stop_reason = stop_reason if isinstance(stop_reason, str) else None
        reason = STOP_REASONS.get(self.stop_reason or "", "completed")
        duration_ms = (
            self._duration_ms
            if self._duration_ms is not None
            else int(elapsed / timedelta(milliseconds=1))
        )
        usage = Usage(credits=self._credits, duration_ms=duration_ms)
        return [*self._release(), TurnFinished(turn_id=self.turn_id, reason=reason, usage=usage)]

    def _joined(self, piece: Event | _Chunk) -> list[Event]:
        """The events ``piece`` completes: none for a chunk continuing the message held, which
        joins it; otherwise the message held, if any, then ``piece``, held if it's a chunk."""
        if isinstance(piece, _Chunk) and self._held and piece.kind == self._held.kind:
            self._held = _Chunk(piece.kind, self._held.text + piece.text)
            return []
        released = self._release()
        if isinstance(piece, _Chunk):
            self._held = piece
            return released
        return [*released, piece]

    def _release(self) -> list[Event]:
        """The message held, if any, which is no longer held."""
        held, self._held = self._held, None
        return [] if held is None else [AssistantMessage(turn_id=self.turn_id, text=held.text)]

    def _pieces(self, message: dict[str, Any]) -> Sequence[Event | _Chunk]:
        """The events and chunks of Kiro's ``message``, noting the credits it reports: none of a
        method other than ``session/update``."""
        if message.get("method") != UPDATE_METHOD:
            return []
        update = message["params"]["update"]
        meta = _read_kiro_meta(update)
        if meta.get("replay") is True:
            return []
        if update["sessionUpdate"] == "session_info_update":
            self._note_summary(meta)
            return []
        return _update_pieces(self.turn_id, update)

    def _note_summary(self, meta: dict[str, Any]) -> None:
        """Note the credits, and the duration if given, of a ``turn_completion`` summary's
        ``meta``; nothing of another kind of session info."""
        if meta.get("kind") != TURN_COMPLETION:
            return
        summaries = meta["promptTurnSummaries"]
        self._credits += sum(
            _parse_credits(summary["usage"])
            for summary in summaries
            if summary.get("unit") == CREDIT
        )
        duration_ms = _parse_milliseconds(meta.get("elapsedTime"))
        if duration_ms is not None:
            self._duration_ms = duration_ms


def _read_kiro_meta(update: dict[str, Any]) -> dict[str, Any]:
    """What Kiro adds to ``update`` under ``_meta.kiro``, if anything."""
    meta: dict[str, Any] = (update.get("_meta") or {}).get("kiro") or {}
    return meta


def _parse_milliseconds(elapsed: object) -> int | None:
    """The milliseconds a summary's ``elapsed`` time counts, if it is a count of them."""
    if isinstance(elapsed, bool) or not isinstance(elapsed, int) or elapsed < 0:
        return None
    return elapsed


def _parse_credits(usage: object) -> float:
    """The credits a summary's ``usage`` counts; a ValueError unless a finite, non-negative
    number."""
    if isinstance(usage, bool) or not isinstance(usage, int | float):
        raise ValueError("credits are not a number")
    if not math.isfinite(usage) or usage < 0:
        raise ValueError("credits are out of range")
    return float(usage)


def _update_pieces(turn_id: str, update: dict[str, Any]) -> Sequence[Event | _Chunk]:
    """The events and chunks of a session ``update``: none of a kind not known here, or for a
    chunk with no text."""
    match kind := update["sessionUpdate"]:
        case "agent_message_chunk" | "agent_thought_chunk":
            text = update["content"].get("text", "")
            return [_Chunk(kind, text)] if text else []
        case "tool_call":
            return [_call_started(turn_id, update)]
        case "tool_call_update":
            return _call_ended(turn_id, update)
        case _:
            return []


def _call_started(turn_id: str, update: dict[str, Any]) -> ToolCallStarted:
    """The start of the tool call ``update`` announces, under Kiro's name for the tool (or the
    call's title when it gives none), with the arguments the model chose."""
    name = _read_kiro_meta(update).get("toolName") or update["title"]
    arguments = {
        key: value
        for key, value in _extract_arguments(update.get("rawInput") or {}).items()
        if key != PURPOSE_ARGUMENT
    }
    return ToolCallStarted(
        turn_id=turn_id, call_id=update["toolCallId"], name=name, arguments=arguments
    )


def _extract_arguments(raw_input: dict[str, Any]) -> dict[str, Any]:
    """The arguments in a call's ``raw_input``: those V3 wraps with an MCP tool's id, or else
    the raw input itself."""
    wrapped = raw_input.get("arguments")
    if TOOL_ID_KEY in raw_input and isinstance(wrapped, dict):
        return wrapped
    return raw_input


def _call_ended(turn_id: str, update: dict[str, Any]) -> list[Event]:
    """The end of the tool call ``update`` reports, if it ended: completed or failed."""
    status = update.get("status")
    if status not in ENDED_STATUSES:
        return []
    raw = update.get("rawOutput")
    return [
        ToolCallFinished(
            turn_id=turn_id,
            call_id=update["toolCallId"],
            output=_tool_output(raw),
            is_error=status == FAILED_STATUS or _reports_error(raw),
        )
    ]


def _tool_output(raw: dict[str, Any] | None) -> str:
    """A tool's ``raw`` output as text: V3's ``message``, or else its ``Text`` items and the text
    parts of its MCP results, a line each in order, or else its JSON; none when there is none."""
    if raw is None:
        return ""
    message = raw.get("message")
    if isinstance(message, str):
        return message
    texts = [text for value in _list_results(raw) for text in _extract_texts(value)]
    return "\n".join(texts) if texts else json.dumps(raw)


def _list_results(raw: dict[str, Any]) -> list[object]:
    """The results in a tool's ``raw`` output: each item's (a ``Text`` item as ``{"Text":
    ...}``, a ``Json`` one as its MCP result), or else the output as one MCP result."""
    items = raw.get("items")
    if not isinstance(items, list):
        return [raw]
    return [item.get("Json", item) if isinstance(item, dict) else item for item in items]


def _extract_texts(value: object) -> list[str]:
    """The texts of the result ``value``: a ``Text`` item's text, or an MCP result's text parts."""
    if not isinstance(value, dict):
        return []
    if isinstance(value.get("Text"), str):
        return [value["Text"]]
    content = value.get("content")
    if not isinstance(content, list):
        return []
    return [part["text"] for part in content if _is_text_part(part)]


def _is_text_part(part: object) -> bool:
    """Whether ``part`` of an MCP result's content is a text part with string text."""
    return (
        isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str)
    )


def _reports_error(raw: dict[str, Any] | None) -> bool:
    """Whether any MCP result in the tool's ``raw`` output is marked as an error."""
    values = _list_results(raw) if raw is not None else []
    return any(isinstance(value, dict) and value.get("isError") is True for value in values)
