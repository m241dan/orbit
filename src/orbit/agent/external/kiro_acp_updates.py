import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal

from orbit.agent.domain.json_shapes import describe_json_shape
from orbit.agent.external.acp_client import AcpError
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

STOP_REASONS: dict[str, TurnEndReason] = {
    "end_turn": "completed",
    "cancelled": "cancelled",
    "max_tokens": "max_steps",
    "max_turn_requests": "max_steps",
}
PURPOSE_ARGUMENT = "__tool_use_purpose"
TOOL_ID_KEY = "tool_id"
ENDED_STATUSES = ("completed", "failed")
FAILED_STATUS = "failed"
CREDIT = "credit"
TURN_COMPLETION = "turn_completion"
THOUGHT_CHUNK = "agent_thought_chunk"
UPDATE_METHOD = "session/update"
MCP_STATUS_METHOD = "_kiro/mcp/status"
ORBIT_SERVER = "orbit"
MCP_CONNECTION_ERROR = "mcp_connection_error"
CONNECT_FAILURE = "failed to connect:"
MODEL_OPTION = "model"
ERROR_TYPE_KEYS = ("errorType", "retryErrorType")

type McpState = Literal["unknown", "connecting", "connected", "failed"]
type TurnEnding = Literal["open", "finished"]

MCP_STATES: tuple[McpState, ...] = ("unknown", "connecting", "connected", "failed")


class UnexpectedOutput(RuntimeError):
    """Raised when Kiro sends a message that can't be read; it names the message's shape, never
    its values."""


@dataclass(frozen=True)
class _Chunk:
    kind: str
    text: str


class KiroAcpTranslation:
    def __init__(self, turn_id: str) -> None:
        self.turn_id = turn_id
        self.stop_reason: str | None = None
        self.mcp_state: McpState = "unknown"
        self.mcp_error: str | None = None
        self.replayed = False
        self._joining: _Chunk | None = None
        self._ending: TurnEnding = "open"
        self._credits: float | None = None
        self._kiro_duration_ms: int | None = None
        self._model_config_option: dict[str, Any] = {}

    @property
    def model(self) -> str | None:
        current = self._model_config_option.get("currentValue")
        return current if isinstance(current, str) else None

    @property
    def ignores_effort(self) -> bool:
        entries = self._model_config_option.get("options")
        return any(
            isinstance(entry, dict)
            and entry.get("value") == self.model
            and _read_kiro_meta(entry).get("hasEffort") is False
            for entry in (entries if isinstance(entries, list) else [])
        )

    def note_session(self, result: dict[str, Any]) -> None:
        self._note_config(result.get("configOptions"))

    def feed(self, message: dict[str, Any]) -> list[Event]:
        """The events Kiro's ``message`` completes. Raises :class:`UnexpectedOutput`, naming the
        message's shape, when a known message is missing what it should hold."""
        try:
            pieces = self._pieces(message)
        except KeyError, TypeError, AttributeError, ValueError:
            raise UnexpectedOutput(
                f"Unexpected output from kiro-cli: {describe_json_shape(message)}"
            ) from None
        return [event for piece in pieces for event in self._joined(piece)]

    def finish(self, result: dict[str, Any], elapsed: timedelta) -> list[Event]:
        stop_reason = result.get("stopReason")
        self.stop_reason = stop_reason if isinstance(stop_reason, str) else None
        reason = STOP_REASONS.get(self.stop_reason or "", "completed")
        duration_ms = (
            self._kiro_duration_ms
            if self._kiro_duration_ms is not None
            else int(elapsed / timedelta(milliseconds=1))
        )
        self._ending = "finished"
        usage = Usage(credits=self._credits or 0.0, duration_ms=duration_ms)
        return [*self._release(), TurnFinished(turn_id=self.turn_id, reason=reason, usage=usage)]

    def fail(self, error: AcpError) -> list[Event]:
        self._ending = "finished"
        usage = self._count_reported()
        return [
            *self._release(),
            ErrorOccurred(turn_id=self.turn_id, code=AGENT_FAILED, message=describe_error(error)),
            TurnFinished(turn_id=self.turn_id, reason="error", usage=usage),
        ]

    def read_uncounted_usage(self) -> Usage | None:
        """The credits and duration Kiro reported for a turn that ends without its prompt's
        result; none when it reported none, or the turn already finished."""
        if self._ending == "finished" or self._credits is None:
            return None
        return self._count_reported()

    def _count_reported(self) -> Usage:
        return Usage(credits=self._credits or 0.0, duration_ms=self._kiro_duration_ms or 0)

    def _joined(self, piece: Event | _Chunk) -> list[Event]:
        if isinstance(piece, _Chunk) and self._joining and piece.kind == self._joining.kind:
            self._joining = _Chunk(piece.kind, self._joining.text + piece.text)
            return []
        released = self._release()
        if isinstance(piece, _Chunk):
            self._joining = piece
            return released
        return [*released, piece]

    def _release(self) -> list[Event]:
        held, self._joining = self._joining, None
        if held is None:
            return []
        if held.kind == THOUGHT_CHUNK:
            return [ReasoningMessage(turn_id=self.turn_id, text=held.text)]
        return [AssistantMessage(turn_id=self.turn_id, text=held.text)]

    def _pieces(self, message: dict[str, Any]) -> Sequence[Event | _Chunk]:
        if message.get("method") == MCP_STATUS_METHOD:
            self._note_mcp_status((message.get("params") or {}).get("servers"))
            return []
        if message.get("method") != UPDATE_METHOD:
            return []
        return self._update_pieces(message["params"]["update"])

    def _update_pieces(self, update: dict[str, Any]) -> Sequence[Event | _Chunk]:
        meta = _read_kiro_meta(update)
        if meta.get("replay") is True:
            self.replayed = True
            return []
        match update["sessionUpdate"]:
            case "session_info_update":
                self._note_summary(meta)
                self._note_display_error(meta)
                return []
            case "config_option_update":
                self._note_config(update["configOptions"])
                return []
            case _:
                return _translate_update(self.turn_id, update)

    def _note_mcp_status(self, servers: object) -> None:
        report = next(
            (
                server
                for server in _list_orbit_servers(servers)
                if server.get("status") in MCP_STATES
            ),
            None,
        )
        if report is None:
            return
        self.mcp_state = report["status"]
        self.mcp_error = (
            _read_error_message(report, self.mcp_error) if self.mcp_state == FAILED_STATUS else None
        )

    def _note_display_error(self, meta: dict[str, Any]) -> None:
        error = meta.get("displayError") or {}
        message = str(error.get("message", ""))
        if error.get("errorType") == MCP_CONNECTION_ERROR and f'"{ORBIT_SERVER}"' in message:
            self.mcp_state = "failed"
            self.mcp_error = message.partition(CONNECT_FAILURE)[2].strip() or self.mcp_error

    def _note_config(self, options: object) -> None:
        found = [
            option
            for option in (options if isinstance(options, list) else [])
            if isinstance(option, dict) and option.get("id") == MODEL_OPTION
        ]
        if found:
            self._model_config_option = found[0]

    def _note_summary(self, meta: dict[str, Any]) -> None:
        if meta.get("kind") != TURN_COMPLETION:
            return
        summaries = meta["promptTurnSummaries"]
        self._credits = (self._credits or 0.0) + sum(
            _parse_credits(summary["usage"])
            for summary in summaries
            if summary.get("unit") == CREDIT
        )
        duration_ms = _parse_milliseconds(meta.get("elapsedTime"))
        if duration_ms is not None:
            self._kiro_duration_ms = duration_ms


def _list_orbit_servers(servers: object) -> list[dict[str, Any]]:
    return [
        server
        for server in (servers if isinstance(servers, list) else [])
        if isinstance(server, dict) and server.get("name") == ORBIT_SERVER
    ]


def _read_error_message(report: dict[str, Any], kept: str | None) -> str | None:
    message = report.get("errorMessage")
    return message if isinstance(message, str) and message.strip() else kept


def describe_error(error: AcpError) -> str:
    types = [error.data.get(key) for key in ERROR_TYPE_KEYS]
    named = [kind for kind in types if isinstance(kind, str) and kind]
    return f"{error.message} ({', '.join(named)})" if named else error.message


def _read_kiro_meta(update: dict[str, Any]) -> dict[str, Any]:
    meta: dict[str, Any] = (update.get("_meta") or {}).get("kiro") or {}
    return meta


def _parse_milliseconds(elapsed: object) -> int | None:
    if isinstance(elapsed, bool) or not isinstance(elapsed, int) or elapsed < 0:
        return None
    return elapsed


def _parse_credits(usage: object) -> float:
    if isinstance(usage, bool) or not isinstance(usage, int | float):
        raise ValueError("credits are not a number")
    if not math.isfinite(usage) or usage < 0:
        raise ValueError("credits are out of range")
    return float(usage)


def _translate_update(turn_id: str, update: dict[str, Any]) -> Sequence[Event | _Chunk]:
    match kind := update["sessionUpdate"]:
        case "agent_message_chunk" | "agent_thought_chunk":
            text = update["content"].get("text", "")
            return [_Chunk(kind, text)] if text else []
        case "tool_call":
            return [_start_call(turn_id, update)]
        case "tool_call_update":
            return _end_call(turn_id, update)
        case _:
            return []


def _start_call(turn_id: str, update: dict[str, Any]) -> ToolCallStarted:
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
    wrapped = raw_input.get("arguments")
    if TOOL_ID_KEY in raw_input and isinstance(wrapped, dict):
        return wrapped
    return raw_input


def _end_call(turn_id: str, update: dict[str, Any]) -> list[Event]:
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


def _tool_output(raw: object) -> str:
    match raw:
        case None:
            return ""
        case str():
            return raw
        case dict():
            return _read_object_output(raw)
        case _:
            return json.dumps(raw)


def _read_object_output(raw: dict[str, Any]) -> str:
    message = raw.get("message")
    if isinstance(message, str):
        return message
    texts = [text for value in _list_results(raw) for text in _extract_texts(value)]
    return "\n".join(texts) if texts else json.dumps(raw)


def _list_results(raw: dict[str, Any]) -> list[object]:
    items = raw.get("items")
    if not isinstance(items, list):
        return [raw]
    return [item.get("Json", item) if isinstance(item, dict) else item for item in items]


def _extract_texts(value: object) -> list[str]:
    if not isinstance(value, dict):
        return []
    if isinstance(value.get("Text"), str):
        return [value["Text"]]
    content = value.get("content")
    if not isinstance(content, list):
        return []
    return [part["text"] for part in content if _is_text_part(part)]


def _is_text_part(part: object) -> bool:
    return (
        isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str)
    )


def _reports_error(raw: object) -> bool:
    return any(
        isinstance(value, dict) and value.get("isError") is True
        for value in _list_error_holders(raw)
    )


def _list_error_holders(raw: object) -> list[object]:
    match raw:
        case dict():
            return _list_results(raw)
        case list():
            return raw
        case _:
            return []
