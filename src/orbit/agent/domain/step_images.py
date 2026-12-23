from dataclasses import dataclass, replace
from typing import assert_never

from orbit.agent.domain.containers import BindMount, ContainerSpec
from orbit.agent.domain.habitat_proofs import ProofMounts, StepRun, build_proof_spec
from orbit.agent.domain.habitats import HabitatRecord, find_proven_slice
from orbit.protocol import habitats

REFUSED_ENVIRONMENT = "refused"


@dataclass(frozen=True)
class DigestSteps:
    digest: str
    binds: tuple[BindMount, ...] = ()


@dataclass(frozen=True)
class StepsRefused:
    message: str


StepImage = DigestSteps | StepsRefused


def choose_step_image(record: HabitatRecord | None) -> DigestSteps | StepsRefused:
    proven_slice = find_proven_slice(record)
    if proven_slice is None:
        return StepsRefused(habitats.word_work_refusal(habitats.HABITAT_NOT_READY))
    return DigestSteps(proven_slice)


def add_step_binds(image: StepImage, binds: tuple[BindMount, ...]) -> StepImage:
    if not isinstance(image, DigestSteps) or not binds:
        return image
    return replace(image, binds=(*image.binds, *binds))


def find_environment(image: StepImage) -> str:
    match image:
        case DigestSteps(digest=digest):
            return f"digest:{digest}"
        case StepsRefused():
            return REFUSED_ENVIRONMENT
        case unexpected:
            assert_never(unexpected)


def build_step_spec(
    run: StepRun, digest: str, mounts: ProofMounts, binds: tuple[BindMount, ...] = ()
) -> ContainerSpec:
    spec = build_proof_spec(run, digest, mounts)
    return replace(spec, binds=(*spec.binds, *binds))
