"""Consultations that couldn't produce a reply: why each was interrupted, as its asking role
hears it in place of a reply."""

from orbit.agent.domain.runtimes import Failure

CANCELLED = "it was cancelled"
SWITCHED = "the session was switched"
RESTARTED = "orbit restarted"
DECLINED = "you declined it"
EXPIRED = "it expired waiting for approval"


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
