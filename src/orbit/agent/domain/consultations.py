from collections.abc import Mapping
from typing import Any

from orbit.agent.domain.runtimes import Failure
from orbit.agent.domain.tool_arguments import read_text

CANCELLED = "it was cancelled"
SWITCHED = "the session was switched"
RESTARTED = "orbit restarted"
DECLINED = "you declined it"
EXPIRED = "it expired waiting for approval"


def read_consultation(arguments: Mapping[str, Any]) -> tuple[str, str]:
    return read_text(arguments, "role"), read_text(arguments, "message")


def failed(error: str, failure: Failure | None, name: str) -> str:
    if failure is None:
        return f"it failed: {error}"
    if failure.kind == "usage_limit":
        return f"{name}'s usage limit was reached"
    return f"{name}'s API wasn't answering"


def interrupted_message(consultant: str, title: str, why: str) -> str:
    return f"The {consultant}'s consultation '{title}' was interrupted: {why}."
