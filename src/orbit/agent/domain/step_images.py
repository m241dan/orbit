"""Where verification steps run: on the host while habitats are off, else each in a fresh
container from a proven habitat's slice digest, or nowhere while there's none; and the
environment check reuse records for each."""

from dataclasses import dataclass, replace
from typing import assert_never

from orbit.agent.domain.check_reuse import HOST_ENVIRONMENT
from orbit.agent.domain.containers import BindMount, ContainerSpec
from orbit.agent.domain.habitat_proofs import ProofMounts, StepRun, build_proof_spec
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
    """Steps run each in a fresh container from the slice image ``digest``, mounting ``binds``
    beside their checkout, such as a paired task's contract."""

    digest: str
    binds: tuple[BindMount, ...] = ()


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


def add_step_binds(image: StepImage, binds: tuple[BindMount, ...]) -> StepImage:
    """``image``, its containers also mounting ``binds``, when its steps run from a digest;
    as it is otherwise."""
    if not isinstance(image, DigestSteps) or not binds:
        return image
    return replace(image, binds=(*image.binds, *binds))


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
    run: StepRun, digest: str, mounts: ProofMounts, binds: tuple[BindMount, ...] = ()
) -> ContainerSpec:
    """The container a verification step of ``run``'s workspace runs in: from the slice
    ``digest``, as the mapped user, with ``mounts``' checkout mounted as they say, as an
    overlay but for a set-up step, and their mirror read-only, each at its own path, then
    ``binds``, on the workspace's run network alone, with ``run``'s variables and at most its
    memory when set, labelled as a run of its orbit and with the workspace."""
    spec = build_proof_spec(run, digest, mounts)
    return replace(spec, identity="mapped", binds=(*spec.binds, *binds))
