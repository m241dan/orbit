import json
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).parent / "fixtures" / "kiro" / "acp"
PLANTED = "planted-secret-/home/someone/.kiro"
UNREADABLE_SHAPE = (
    '{"jsonrpc": string, "method": string, "params": {"sessionId": string, "update":'
    ' {"sessionUpdate": string, "title": string, "status": string, "rawOutput": string}}}'
)


def build_unreadable_failed_call() -> dict[str, Any]:
    """A failed ``tool_call_update`` without its ``toolCallId``, its values planted with
    :data:`PLANTED`, its ``rawOutput`` past the first 200 characters."""
    update = {
        "sessionUpdate": "tool_call_update",
        "title": "x" * 300,
        "status": "failed",
        "rawOutput": PLANTED,
    }
    return {
        "jsonrpc": "2.0",
        "method": "session/update",
        "params": {"sessionId": PLANTED, "update": update},
    }


def read_opened_then_unreadable() -> list[dict[str, Any]]:
    """The lines of ``plain.jsonl`` up to its ``session/new`` response, then Kiro sending
    :func:`build_unreadable_failed_call`'s message."""
    text = (FIXTURES / "plain.jsonl").read_text()
    lines = [json.loads(line) for line in text.splitlines() if line.strip()]
    opened = next(
        index
        for index, line in enumerate(lines)
        if line["direction"] == "out" and line["message"].get("id") == 2
    )
    return [*lines[: opened + 1], {"direction": "out", "message": build_unreadable_failed_call()}]
