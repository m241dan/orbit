from collections.abc import Sequence
from dataclasses import dataclass

from orbit.protocol import UNKNOWN
from orbit.wording import join_in_words

STOPPING = "Orbit is stopping."


@dataclass(frozen=True)
class ArgumentsRefused:
    text: str


class Refused(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def unknown(problem: str, listing: str, choices: Sequence[str]) -> Refused:
    if not choices:
        return Refused(UNKNOWN, f"{problem}; there are none.")
    return Refused(UNKNOWN, f"{problem}; {listing} {join_in_words(choices)}.")


def reason(error: BaseException) -> str:
    return str(error) or type(error).__name__


def failed_to(what: str, error: BaseException) -> str:
    return f"Orbit failed to {what}: {reason(error)}"


def stopped_on(what: str, error: BaseException) -> str:
    return f"{what} stopped on an unexpected error: {reason(error)}"
