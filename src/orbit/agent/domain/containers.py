import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from orbit.agent.domain.memory import Memory

MountMode = Literal["read-only", "writable", "overlay"]

NetworkPolicy = Literal["open", "none"]

Identity = Literal["mapped", "image"]

ContainerKind = Literal["check", "turn", "other"]

TestAccess = Literal["none", "test-podman"]

ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

RUNNER_LABEL = "orbit.runner"

WORKSPACE_LABEL = "orbit.workspace"

PAIR_LABEL = "orbit.pair"

STARTED_BY_LABEL = "orbit.started-by"

OrbitKind = Literal["serve", "chat"]

UNNAMED_ORBIT = "orbit"


def name_orbit(kind: OrbitKind, state_dir: str, scope: str | None = None) -> str:
    """The id of the orbit of ``kind`` keeping its state in ``state_dir``, within ``scope`` if
    given: the same each time it starts, and fit for a label value."""
    named = state_dir if scope is None else f"{state_dir}\0{scope}"
    digest = hashlib.sha256(named.encode()).hexdigest()
    return f"{kind}-{digest[:16]}"


def is_orbit_of(kind: OrbitKind, orbit_id: str) -> bool:
    return orbit_id.startswith(f"{kind}-")


def label_run(orbit_id: str) -> dict[str, str]:
    return {STARTED_BY_LABEL: orbit_id}


@dataclass(frozen=True)
class RunNetwork:
    """The run network of the workspace ``workspace_id``: internal, with no route out, reaching
    only the runner's gateway and the workspace's other runs."""

    workspace_id: str


Network = NetworkPolicy | RunNetwork

ContainerNetwork = Literal["none"] | RunNetwork


@dataclass(frozen=True)
class BindMount:
    source: str
    target: str
    mode: MountMode


@dataclass(frozen=True)
class ContainerSpec:
    """A container the runner starts. The runner writes ``home_files``, paths relative to its
    user's home and their text, as that user before it answers that it started."""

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
    tmp_size: Memory | None = None


@dataclass(frozen=True)
class BuildSpec:
    context: str
    dockerfile: str
    target: str | None
    labels: Mapping[str, str]
    network: Network = "open"
    build_args: Mapping[str, str] = field(default_factory=dict)
