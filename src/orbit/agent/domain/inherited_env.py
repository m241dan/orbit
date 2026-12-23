from collections.abc import Collection, Mapping
from enum import Enum

from orbit.agent.domain.mounts import AGENT_HOME


class InheritedVariables(Enum):
    EVERY_VARIABLE = "every variable"


def inherit_variables(
    environ: Mapping[str, str],
    allowed: Collection[str] | InheritedVariables,
    dropped: Collection[str],
) -> dict[str, str]:
    return {
        name: value
        for name, value in environ.items()
        if (allowed is InheritedVariables.EVERY_VARIABLE or name in allowed) and name not in dropped
    }


def build_agent_env(own: Mapping[str, str]) -> dict[str, str]:
    return {**own, "HOME": AGENT_HOME}


PODMAN_DROPPED_VARIABLES = frozenset({"PODMAN_USERNS", "CONTAINER_HOST"})


STEP_ENV = {"NO_COLOR": "1"}
