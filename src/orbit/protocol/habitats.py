"""The rules of a habitat's build that a server and its frontends both follow: why a build asked
for with ``BuildHabitat``, or a proposal confirmed with ``ConfirmHabitat``, is refused, the code
it's refused with, and how that's said; why a command that would start a role's work is refused
for want of a proven habitat; and how a run waiting for the habitat to gain what a coder needs is
said."""

from collections.abc import Sequence
from typing import Final, Literal

from orbit.protocol.codes import BUSY, INVALID, NOT_CONFIGURED
from orbit.wording import join_in_words

HabitatRefusal = Literal["habitats_off", "no_dockerfile", "build_running"]
"""Why a habitat's build asked for is refused: habitats aren't enabled on the orbit, the
repository has no habitat Dockerfile, or a build of it runs already."""

HABITATS_OFF: Final = "habitats_off"
NO_HABITAT_DOCKERFILE: Final = "no_dockerfile"
HABITAT_BUILD_RUNNING: Final = "build_running"
"""The reasons a habitat's build asked for is refused."""

_HABITATS_OFF_WORDS = (
    "Habitats aren't enabled on this orbit; set [habitats] enabled = true and restart orbit serve."
)

_REFUSAL_WORDS: dict[HabitatRefusal, str] = {
    HABITATS_OFF: _HABITATS_OFF_WORDS,
    NO_HABITAT_DOCKERFILE: "This repository has no habitat Dockerfile yet.",
    HABITAT_BUILD_RUNNING: "This habitat is already being built.",
}

_REFUSAL_CODES: dict[HabitatRefusal, str] = {
    HABITATS_OFF: NOT_CONFIGURED,
    NO_HABITAT_DOCKERFILE: NOT_CONFIGURED,
    HABITAT_BUILD_RUNNING: BUSY,
}


def word_habitat_refusal(reason: HabitatRefusal) -> str:
    """What says a habitat's build was refused for ``reason``."""
    return _REFUSAL_WORDS[reason]


def find_habitat_refusal_code(reason: HabitatRefusal) -> str:
    """The code a habitat's build refused for ``reason`` is refused with."""
    return _REFUSAL_CODES[reason]


ConfirmRefusal = Literal["habitats_off", "nothing_awaiting", "confirmation_differs"]
"""Why a habitat proposal's confirmation is refused: habitats aren't enabled on the orbit, no
proposal awaits the owner, or the steps and hosts confirmed differ from those that await."""

NOTHING_AWAITING: Final = "nothing_awaiting"
CONFIRMATION_DIFFERS: Final = "confirmation_differs"
"""The reasons a habitat proposal's confirmation is refused, beside :data:`HABITATS_OFF`."""

_CONFIRM_WORDS: dict[ConfirmRefusal, str] = {
    HABITATS_OFF: _HABITATS_OFF_WORDS,
    NOTHING_AWAITING: "No habitat change is waiting for confirmation.",
    CONFIRMATION_DIFFERS: "What you confirmed differs from the waiting change; look at it again.",
}

_CONFIRM_CODES: dict[ConfirmRefusal, str] = {
    HABITATS_OFF: NOT_CONFIGURED,
    NOTHING_AWAITING: INVALID,
    CONFIRMATION_DIFFERS: INVALID,
}


def word_confirm_refusal(reason: ConfirmRefusal) -> str:
    """What says a habitat proposal's confirmation was refused for ``reason``."""
    return _CONFIRM_WORDS[reason]


def find_confirm_refusal_code(reason: ConfirmRefusal) -> str:
    """The code a habitat proposal's confirmation refused for ``reason`` is refused with."""
    return _CONFIRM_CODES[reason]


WorkRefusal = Literal["habitat-not-ready"]
"""Why a command that would start a role's work is refused for the habitat: habitats are on and
the repository has no proven habitat yet."""

HABITAT_NOT_READY: Final = "habitat-not-ready"
"""The reason a command that would start a role's work is refused for the habitat."""

_WORK_WORDS: dict[WorkRefusal, str] = {
    HABITAT_NOT_READY: "This repository has no proven habitat yet; build one first.",
}

_WORK_CODES: dict[WorkRefusal, str] = {HABITAT_NOT_READY: NOT_CONFIGURED}


def word_work_refusal(reason: WorkRefusal) -> str:
    """What says a command that would start a role's work was refused for ``reason``."""
    return _WORK_WORDS[reason]


def find_work_refusal_code(reason: WorkRefusal) -> str:
    """The code a command that would start a role's work, refused for ``reason``, is refused
    with."""
    return _WORK_CODES[reason]


def word_habitat_pause(needs: Sequence[str]) -> str:
    """What says a run is paused until the habitat gains ``needs``: ``Run paused: waiting for
    the habitat to gain protoc and postgres``."""
    return f"Run paused: waiting for the habitat to gain {join_in_words(needs)}"
