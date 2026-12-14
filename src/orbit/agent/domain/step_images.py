"""Where verification steps run: on the host while habitats are off, else each in a fresh
container from a proven habitat's slice digest, or nowhere while there's none; and the
environment check reuse records for each."""

from dataclasses import dataclass, replace
from typing import assert_never

from orbit.agent.domain.check_reuse import HOST_ENVIRONMENT
from orbit.agent.domain.containers import ContainerSpec
from orbit.agent.domain.habitat_proofs import ProofMounts, build_proof_spec
from orbit.agent.domain.habitats import HabitatRecord, find_proven_slice
from orbit.protocol import habitats

NOT_READY_MESSAGE = habitats.word_work_refusal(habitats.HABITAT_NOT_READY)
"""What a step says when it can't run, as habitats are on and the repository has no proven
habitat."""

REFUSED_ENVIRONMENT = "refused"
"""The environment of a step refused for want of a proven habitat, in which nothing passes."""


@dataclass(frozen=True)
class HostSteps:
    """Steps run on the host, as habitats are off."""


@dataclass(frozen=True)
class DigestSteps:
    """Steps run each in a fresh container from the slice image ``digest``."""

    digest: str


@dataclass(frozen=True)
class StepsRefused:
    """Steps that don't run, each failing with ``message``."""

    message: str


StepImage = HostSteps | DigestSteps | StepsRefused
"""Where verification steps run."""


def choose_step_image(record: HabitatRecord | None) -> DigestSteps | StepsRefused:
    """Where steps run with habitats on: from the slice digest ``record``'s habitat was last
    proven on, even while it's rebuilt; refused when there's no record or it was never
    proven."""
    proven_slice = find_proven_slice(record)
    if proven_slice is None:
        return StepsRefused(NOT_READY_MESSAGE)
    return DigestSteps(proven_slice)


def find_environment(image: StepImage) -> str:
    """The environment check reuse records for a step run as ``image`` says: the host's, the
    slice's digest as ``digest:<id>``, or :data:`REFUSED_ENVIRONMENT`."""
    match image:
        case HostSteps():
            return HOST_ENVIRONMENT
        case DigestSteps(digest=digest):
            return f"digest:{digest}"
        case StepsRefused():
            return REFUSED_ENVIRONMENT
        case unexpected:
            assert_never(unexpected)


def build_step_spec(
    workspace_id: str, digest: str, mounts: ProofMounts, memory_mb: int | None, orbit_id: str
) -> ContainerSpec:
    """The container a verification step of the workspace ``workspace_id`` runs in: from the
    slice ``digest``, as the mapped user, with ``mounts``' checkout mounted as they say, as an
    overlay but for a set-up step, and their mirror read-only, each at its own path, on the
    open network, with at most ``memory_mb`` MB of memory when set, labelled as a run of the
    orbit ``orbit_id`` and with the workspace."""
    spec = build_proof_spec(workspace_id, digest, mounts, memory_mb, orbit_id)
    return replace(spec, identity="mapped")
