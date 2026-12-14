"""The variables of orbit's environment an agent's or a step's process inherits: those it may
have, less those it must not, and none of them in a container."""

from collections.abc import Collection, Mapping
from enum import Enum

from orbit.agent.domain.mounts import AGENT_HOME


class InheritedVariables(Enum):
    """A choice of every variable, where a collection would name some."""

    EVERY_VARIABLE = "every variable"


def inherit_variables(
    environ: Mapping[str, str],
    allowed: Collection[str] | InheritedVariables,
    dropped: Collection[str],
) -> dict[str, str]:
    """The variables of ``environ`` that ``allowed`` names, or all of them for
    ``EVERY_VARIABLE``, minus those in ``dropped``."""
    return {
        name: value
        for name, value in environ.items()
        if (allowed is InheritedVariables.EVERY_VARIABLE or name in allowed) and name not in dropped
    }


def build_agent_env(own: Mapping[str, str]) -> dict[str, str]:
    """The environment an agent's runtime runs with in a container: the variables its launch
    sets, ``own``, its token among them, and ``HOME``, the container's home; nothing of orbit's
    own environment, so ``PATH`` is the image's, with the agent slice's tools on it."""
    return {**own, "HOME": AGENT_HOME}


PODMAN_DROPPED_VARIABLES = frozenset({"PODMAN_USERNS", "CONTAINER_HOST"})
"""The variables of orbit's environment Podman never gets: a client inheriting keep-id asks the
server for it and every run then fails, and the server is always given by the command."""


class StepPlaceKind(Enum):
    """Where a step's process runs: on orbit's own host, or in a container."""

    HOST = "host"
    CONTAINER = "container"


# Steps' output is quoted to agents, so colour codes are noise: NO_COLOR (no-color.org) asks
# tools to leave them out.
STEP_ENV = {"NO_COLOR": "1"}


def choose_step_env(environ: Mapping[str, str], place_kind: StepPlaceKind) -> dict[str, str]:
    """The environment a step runs with where ``place_kind`` says: ``environ``, orbit's own,
    with colour turned off on the host; only colour turned off in a container, beside the
    image's own environment, so none of orbit's variables reach the image."""
    return {**environ, **STEP_ENV} if place_kind is StepPlaceKind.HOST else dict(STEP_ENV)
