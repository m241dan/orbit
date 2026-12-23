from collections.abc import Sequence
from typing import Final, Literal

from orbit.protocol.codes import BUSY, INVALID, NOT_CONFIGURED
from orbit.wording import join_in_words

HabitatRefusal = Literal["no_dockerfile", "build_running"]

NO_HABITAT_DOCKERFILE: Final = "no_dockerfile"
HABITAT_BUILD_RUNNING: Final = "build_running"

_REFUSAL_WORDS: dict[HabitatRefusal, str] = {
    NO_HABITAT_DOCKERFILE: "This repository has no habitat Dockerfile yet.",
    HABITAT_BUILD_RUNNING: "This habitat is already being built.",
}

_REFUSAL_CODES: dict[HabitatRefusal, str] = {
    NO_HABITAT_DOCKERFILE: NOT_CONFIGURED,
    HABITAT_BUILD_RUNNING: BUSY,
}


def word_habitat_refusal(reason: HabitatRefusal) -> str:
    return _REFUSAL_WORDS[reason]


def find_habitat_refusal_code(reason: HabitatRefusal) -> str:
    return _REFUSAL_CODES[reason]


ConfirmRefusal = Literal["nothing_awaiting", "confirmation_differs"]

NOTHING_AWAITING: Final = "nothing_awaiting"
CONFIRMATION_DIFFERS: Final = "confirmation_differs"

_CONFIRM_WORDS: dict[ConfirmRefusal, str] = {
    NOTHING_AWAITING: "No habitat change is waiting for confirmation.",
    CONFIRMATION_DIFFERS: "What you confirmed differs from the waiting change; look at it again.",
}

_CONFIRM_CODES: dict[ConfirmRefusal, str] = {
    NOTHING_AWAITING: INVALID,
    CONFIRMATION_DIFFERS: INVALID,
}


def word_confirm_refusal(reason: ConfirmRefusal) -> str:
    return _CONFIRM_WORDS[reason]


def find_confirm_refusal_code(reason: ConfirmRefusal) -> str:
    return _CONFIRM_CODES[reason]


WorkRefusal = Literal["habitat_not_ready", "not_a_repository"]

HABITAT_NOT_READY: Final = "habitat_not_ready"
NOT_A_REPOSITORY: Final = "not_a_repository"

_WORK_WORDS: dict[WorkRefusal, str] = {
    HABITAT_NOT_READY: "This repository has no proven habitat yet; build one first.",
    NOT_A_REPOSITORY: "Orbit runs agents only in git repositories; run git init here.",
}

_WORK_CODES: dict[WorkRefusal, str] = {
    HABITAT_NOT_READY: NOT_CONFIGURED,
    NOT_A_REPOSITORY: NOT_CONFIGURED,
}


def word_work_refusal(reason: WorkRefusal) -> str:
    return _WORK_WORDS[reason]


def find_work_refusal_code(reason: WorkRefusal) -> str:
    return _WORK_CODES[reason]


def word_habitat_pause(needs: Sequence[str]) -> str:
    return f"Run paused: waiting for the habitat to gain {join_in_words(needs)}"
