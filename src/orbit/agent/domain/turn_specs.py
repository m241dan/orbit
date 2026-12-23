from collections.abc import Mapping
from dataclasses import dataclass, field

from orbit.agent.domain.containers import (
    WORKSPACE_LABEL,
    BindMount,
    ContainerSpec,
    RunNetwork,
    label_run,
)
from orbit.agent.domain.memory import Memory
from orbit.agent.domain.mounts import AGENT_HOME

TASK_LABEL = "orbit.task"

ROLE_LABEL = "orbit.role"

TURN_LABEL = "orbit.turn"

TURN_USER = "1000:1000"


@dataclass(frozen=True)
class TurnFacts:
    workspace_id: str
    task_id: str
    role: str
    turn_id: str
    orbit_id: str


@dataclass(frozen=True)
class TurnSpecParts:
    image: str
    binds: tuple[BindMount, ...]
    home_files: Mapping[str, str]
    turn: TurnFacts
    memory: Memory | None
    env: Mapping[str, str] = field(default_factory=dict)


def label_turn(turn: TurnFacts) -> dict[str, str]:
    return {
        **label_run(turn.orbit_id),
        WORKSPACE_LABEL: turn.workspace_id,
        TASK_LABEL: turn.task_id,
        ROLE_LABEL: turn.role,
        TURN_LABEL: turn.turn_id,
    }


def build_turn_spec(parts: TurnSpecParts) -> ContainerSpec:
    return ContainerSpec(
        image=parts.image,
        user=TURN_USER,
        binds=parts.binds,
        env={**parts.env, "HOME": AGENT_HOME},
        network=RunNetwork(parts.turn.workspace_id),
        memory=parts.memory,
        labels=label_turn(parts.turn),
        identity="mapped",
        home_files=dict(parts.home_files),
        kind="turn",
    )
