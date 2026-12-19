"""The container an agent's turn runs in while habitats are on: from its run image, as the mapped
user, with its place's binds and its runtime's state, its home files written fresh, its traffic
sent through the gateway's proxy, on its workspace's run network alone, labelled as a run's,
with its workspace, task, role and turn."""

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
"""The label a turn's container carries, its value the id of the task the turn works on."""

ROLE_LABEL = "orbit.role"
"""The label a turn's container carries, its value the role of the agent whose turn it is."""

TURN_LABEL = "orbit.turn"
"""The label a turn's container carries, its value the turn's id."""

TURN_USER = "1000:1000"
"""The user a turn's container names, the mapped user's ids, which the mapped identity runs it
as anyway."""


@dataclass(frozen=True)
class TurnFacts:
    """Whose turn a container runs: turn ``turn_id`` of an agent in ``role`` working on task
    ``task_id`` in the workspace ``workspace_id``, started by the orbit ``orbit_id``."""

    workspace_id: str
    task_id: str
    role: str
    turn_id: str
    orbit_id: str


@dataclass(frozen=True)
class TurnSpecParts:
    """What a turn's container is made of: the ``image`` it starts from, its ``binds``, its
    place's and its runtime's state, and the ``home_files`` written into its home, for the
    turn ``turn``, with at most ``memory`` of memory when set, and the variables ``env``,
    those sending its traffic through the gateway's proxy and keeping its runtime quiet."""

    image: str
    binds: tuple[BindMount, ...]
    home_files: Mapping[str, str]
    turn: TurnFacts
    memory: Memory | None
    env: Mapping[str, str] = field(default_factory=dict)


def label_turn(turn: TurnFacts) -> dict[str, str]:
    """The labels of ``turn``'s container: a run's of its orbit, as :func:`label_run` says, and
    its workspace, task, role and turn."""
    return {
        **label_run(turn.orbit_id),
        WORKSPACE_LABEL: turn.workspace_id,
        TASK_LABEL: turn.task_id,
        ROLE_LABEL: turn.role,
        TURN_LABEL: turn.turn_id,
    }


def build_turn_spec(parts: TurnSpecParts) -> ContainerSpec:
    """The container of ``parts``' turn: a turn's, never reaching the test Podman, from their
    image, as the mapped user, with their variables and ``HOME`` :data:`AGENT_HOME`, their binds
    and home files, on the turn's workspace's run network alone, labelled as :func:`label_turn`
    says, limited to their memory and no CPUs."""
    return ContainerSpec(
        image=parts.image,
        user=TURN_USER,
        binds=parts.binds,
        env={**parts.env, "HOME": AGENT_HOME},
        network=RunNetwork(parts.turn.workspace_id),
        memory=parts.memory,
        cpus=None,
        labels=label_turn(parts.turn),
        identity="mapped",
        home_files=dict(parts.home_files),
        kind="turn",
    )
