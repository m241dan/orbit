"""What a container the runner starts holds: its image, user, binds, environment, network,
limits and labels."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

MountMode = Literal["read-only", "writable", "overlay"]
"""How a bind is mounted: read-only, writable, or as an overlay whose writes stay in the
container."""

NetworkPolicy = Literal["open", "none"]
"""The network a container joins: Podman's default network, or none."""

RUNNER_LABEL = "orbit.runner"
"""The label every container a runner starts carries, its value the runner's id."""


@dataclass(frozen=True)
class BindMount:
    """A host directory ``source`` mounted at ``target`` in the container, as ``mode`` says."""

    source: str
    target: str
    mode: MountMode


@dataclass(frozen=True)
class ContainerSpec:
    """A container running ``image`` as ``user``, with ``binds``, the variables ``env``, the
    ``network``, at most ``memory_mb`` megabytes of memory and ``cpus`` CPUs when set, and
    ``labels`` beside the runner's own."""

    image: str
    user: str
    binds: tuple[BindMount, ...]
    env: Mapping[str, str]
    network: NetworkPolicy
    memory_mb: int | None
    cpus: float | None
    labels: Mapping[str, str]
