"""What a container the runner starts holds: its image, user, binds, environment, network,
limits and labels; and what an image it builds is built from."""

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from orbit.agent.domain.memory import Memory

MountMode = Literal["read-only", "writable", "overlay"]
"""How a bind is mounted: read-only, writable, or as an overlay whose writes stay in the
container."""

NetworkPolicy = Literal["open", "none"]
"""A network no workspace names: Podman's default network, or none."""

Identity = Literal["mapped", "image"]
"""Whom a container runs as: the mapped user, uid and gid 1000 mapped to the owner of the
runner's roots, or the spec's own user with no maps."""

ContainerKind = Literal["check", "turn", "other"]
"""What a container orbit starts is for: a check's step (a verification step, ``run_check`` or a
proof step), an agent's turn, or anything else."""

TestAccess = Literal["none", "test-podman"]
"""What a container may reach of the runner's test Podman: nothing, or its socket and scratch,
which the runner gives only a check's container."""

ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
"""What an environment variable's name may be."""

RUNNER_LABEL = "orbit.runner"
"""The label every container a runner starts carries, its value the runner's id."""

WORKSPACE_LABEL = "orbit.workspace"
"""The label the images and containers a habitat's build makes carry, its value the
workspace's id."""

PAIR_LABEL = "orbit.pair"
"""The label of a pair's integration check's pod, its value the pair's id."""

STARTED_BY_LABEL = "orbit.started-by"
"""The label every container orbit starts for a run carries: a turn's, a verification or check
step's and a proof step's, never the gateway's; its value the id of the orbit that started it,
as :func:`name_orbit` gives it, so a restarted orbit removes only its own."""

OrbitKind = Literal["serve", "chat"]
"""What kind of orbit starts run containers: ``orbit serve``, or a backend in the frontend's own
process, as ``orbit-tui chat`` and ``orbit overview`` run."""

UNNAMED_ORBIT = "orbit"
"""The id of an orbit no state directory names, as in tests that name none."""


def name_orbit(kind: OrbitKind, state_dir: str, scope: str | None = None) -> str:
    """The id of the orbit of ``kind`` keeping its state in ``state_dir``, within ``scope`` if
    given, which labels the run containers it starts: its kind and the first 16 hex digits of
    the SHA-256 of the directory, and of the scope after it, the same each time it starts, and
    only lowercase letters, digits and a hyphen, which any label value takes."""
    named = state_dir if scope is None else f"{state_dir}\0{scope}"
    digest = hashlib.sha256(named.encode()).hexdigest()
    return f"{kind}-{digest[:16]}"


def label_run(orbit_id: str) -> dict[str, str]:
    """The labels every container the orbit ``orbit_id`` starts for a run carries beside its
    own, by which, restarted, it finds and removes those it left."""
    return {STARTED_BY_LABEL: orbit_id}


@dataclass(frozen=True)
class RunNetwork:
    """The run network of the workspace ``workspace_id``: internal, with no route out, reaching
    only the runner's gateway and the workspace's other runs."""

    workspace_id: str


Network = NetworkPolicy | RunNetwork
"""The network a build's steps run on: Podman's default one, none, or a workspace's run network
alone."""

ContainerNetwork = Literal["none"] | RunNetwork
"""The network a container joins: none, or a workspace's run network alone."""


@dataclass(frozen=True)
class BindMount:
    """A host directory ``source`` mounted at ``target`` in the container, as ``mode`` says."""

    source: str
    target: str
    mode: MountMode


@dataclass(frozen=True)
class ContainerSpec:
    """A container running ``image`` as ``user``, with ``binds``, the variables ``env``, the
    ``network``, at most ``memory`` of memory when set, and ``labels`` beside the runner's own;
    with the ``identity`` ``"mapped"``, it runs as the mapped user instead of ``user``.
    ``home_files`` maps paths relative to its user's home to the text the runner writes there,
    as that user, before it answers that it started. Its ``kind`` says what it's for, and
    ``test_access`` what of the runner's test Podman it asks for, which the runner gives only a
    check's container."""

    image: str
    user: str
    binds: tuple[BindMount, ...]
    env: Mapping[str, str]
    network: ContainerNetwork
    memory: Memory | None
    labels: Mapping[str, str]
    identity: Identity = "image"
    home_files: Mapping[str, str] = field(default_factory=dict)
    kind: ContainerKind = "other"
    test_access: TestAccess = "none"


@dataclass(frozen=True)
class BuildSpec:
    """An image built from the directory ``context`` with the Dockerfile at ``dockerfile``,
    relative to it, up to the stage ``target`` when given, carrying ``labels`` beside the
    runner's own, its steps run on ``network`` with the build arguments ``build_args``."""

    context: str
    dockerfile: str
    target: str | None
    labels: Mapping[str, str]
    network: Network = "open"
    build_args: Mapping[str, str] = field(default_factory=dict)
