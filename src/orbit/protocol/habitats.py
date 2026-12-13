"""The rules of a habitat's build that a server and its frontends both follow: why a build asked
for with ``BuildHabitat`` is refused, the code it's refused with, and how that's said."""

from typing import Final, Literal

from orbit.protocol.codes import BUSY, NOT_CONFIGURED

HabitatRefusal = Literal["habitats_off", "no_dockerfile", "build_running"]
"""Why a habitat's build asked for is refused: habitats aren't enabled on the orbit, the
repository has no habitat Dockerfile, or a build of it runs already."""

HABITATS_OFF: Final = "habitats_off"
NO_HABITAT_DOCKERFILE: Final = "no_dockerfile"
HABITAT_BUILD_RUNNING: Final = "build_running"
"""The reasons a habitat's build asked for is refused."""

_REFUSAL_WORDS: dict[HabitatRefusal, str] = {
    HABITATS_OFF: (
        "Habitats aren't enabled on this orbit; set [habitats] enabled = true and restart orbit"
        " serve."
    ),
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
