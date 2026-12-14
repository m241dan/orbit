"""Consultations that couldn't produce a reply: why each was interrupted, as its asking role
hears it in place of a reply."""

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
    """The role a consultation asked for with ``arguments`` is of, and the message it sends;
    each empty when they give none."""
    return read_text(arguments, "role"), read_text(arguments, "message")


def failed(error: str, failure: Failure | None, name: str) -> str:
    """Why a consultation whose turn failed with ``error`` was interrupted: the usage limit or
    the outage ``failure`` says ``error`` is, of the runtime the notes call ``name``, else the
    error itself."""
    if failure is None:
        return f"it failed: {error}"
    if failure.kind == "usage_limit":
        return f"{name}'s usage limit was reached"
    return f"{name}'s API wasn't answering"


def interrupted_message(consultant: str, title: str, why: str) -> str:
    """The message telling the asking role that ``consultant``'s consultation ``title`` was
    interrupted, for ``why``."""
    return f"The {consultant}'s consultation '{title}' was interrupted: {why}."
