"""What a container the runner starts holds: its image, user, binds, environment, network,
limits and labels; and what an image it builds is built from."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal

MountMode = Literal["read-only", "writable", "overlay"]
"""How a bind is mounted: read-only, writable, or as an overlay whose writes stay in the
container."""

NetworkPolicy = Literal["open", "none"]
"""A network a container joins that no workspace names: Podman's default network, or none."""

Identity = Literal["mapped", "image"]
"""Whom a container runs as: the mapped user, uid and gid 1000 mapped to the owner of the
runner's roots, or the spec's own user with no maps."""

RUNNER_LABEL = "orbit.runner"
"""The label every container a runner starts carries, its value the runner's id."""

WORKSPACE_LABEL = "orbit.workspace"
"""The label the images and containers a habitat's build makes carry, its value the
workspace's id."""

STARTED_BY_LABEL = "orbit.started-by"
"""The label every container orbit starts for a run carries: a turn's, a verification or check
step's and a proof step's, never the gateway's; a restarted orbit removes those carrying
:data:`RUN_LABELS`."""

RUN_LABELS: Mapping[str, str] = MappingProxyType({STARTED_BY_LABEL: "serve"})
"""The labels every container orbit starts for a run carries beside its own, by which a
restarted orbit finds and removes those its predecessor left."""


@dataclass(frozen=True)
class RunNetwork:
    """The run network of the workspace ``workspace_id``: internal, with no route out, reaching
    only the runner's gateway and the workspace's other runs."""

    workspace_id: str


Network = NetworkPolicy | RunNetwork
"""The network a container joins: Podman's default one, none, or a workspace's run network
alone."""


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
    ``labels`` beside the runner's own; with the ``identity`` ``"mapped"``, it runs as the
    mapped user instead of ``user``. ``home_files`` maps paths relative to its user's home to
    the text the runner writes there, as that user, before it answers that it started."""

    image: str
    user: str
    binds: tuple[BindMount, ...]
    env: Mapping[str, str]
    network: Network
    memory_mb: int | None
    cpus: float | None
    labels: Mapping[str, str]
    identity: Identity = "image"
    home_files: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class BuildSpec:
    """An image built from the directory ``context`` with the Dockerfile at ``dockerfile``,
    relative to it, up to the stage ``target`` when given, carrying ``labels`` beside the
    runner's own."""

    context: str
    dockerfile: str
    target: str | None
    labels: Mapping[str, str]
