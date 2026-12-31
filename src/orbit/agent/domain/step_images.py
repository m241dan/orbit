import posixpath
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Literal, assert_never

from orbit.agent.domain.containers import BindMount, ContainerSpec, TestAccess
from orbit.agent.domain.habitat_proofs import ProofMounts, StepRun, build_proof_spec
from orbit.agent.domain.habitats import HabitatRecord, find_proven_slice
from orbit.agent.domain.memory import Memory
from orbit.agent.domain.mounts import HIDDEN_FOLDER
from orbit.protocol import habitats

REFUSED_ENVIRONMENT = "refused"

StepIsolation = Literal["shared", "sealed"]


@dataclass(frozen=True)
class DigestSteps:
    """Steps run from the image ``digest`` with ``binds`` beside the checkout; ``sealed`` ones get
    no network, no test Podman and none of the run's variables, their ``variables`` being their
    only ones."""

    digest: str
    binds: tuple[BindMount, ...] = ()
    isolation: StepIsolation = "shared"
    variables: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class StepsRefused:
    message: str


StepImage = DigestSteps | StepsRefused


@dataclass(frozen=True)
class PodAccess:
    """What a step's container reaches beyond its checkout: the test Podman, as ``test_access``
    says, and an in-memory /tmp of ``tmp_size``."""

    test_access: TestAccess
    tmp_size: Memory | None


def strip_command_access(access: PodAccess) -> PodAccess:
    """The access an agent's command gets in a pod whose checks get ``access``: no test Podman and
    no in-memory /tmp."""
    return replace(access, test_access="none", tmp_size=None)


def choose_step_image(record: HabitatRecord | None) -> DigestSteps | StepsRefused:
    proven_slice = find_proven_slice(record)
    if proven_slice is None:
        return StepsRefused(habitats.word_work_refusal(habitats.HABITAT_NOT_READY))
    return DigestSteps(proven_slice)


def find_setup_mark(work: StepImage, own: StepImage) -> str | None:
    """The image a setup's stamp records: the work's digest where it isn't the workspace's
    ``own`` image, none where it is or the work is refused."""
    if not isinstance(work, DigestSteps) or work == own:
        return None
    return work.digest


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


def build_image_spec(run: StepRun, image: DigestSteps, mounts: ProofMounts) -> ContainerSpec:
    """The spec of a step's container from ``image``, with its binds, and sealed as it says, with
    only the image's own variables."""
    spec = build_step_spec(run, image.digest, mounts, image.binds)
    if image.isolation == "shared":
        return spec
    return replace(spec, network="none", test_access="none", env=dict(image.variables))


def build_variant_image(image: DigestSteps, checkout: str, folder: str, copy: str) -> DigestSteps:
    """``image`` sealed, with the directory ``copy`` bound read-only over the spec ``folder`` of
    the checkout at ``checkout`` in place of any bind already there, and none of its writable
    binds, such as the kept directory, whose files outlast the run."""
    target = posixpath.join(checkout, folder)
    carried = tuple(
        bind for bind in image.binds if bind.target != target and bind.mode != "writable"
    )
    return DigestSteps(image.digest, (*carried, BindMount(copy, target, "read-only")), "sealed")


def build_hidden_image(image: DigestSteps, checkout: str, directory: str) -> DigestSteps:
    """``image`` sealed, with the hidden set's ``directory`` bound read-only over the hidden
    folder of the checkout at ``checkout`` in place of any bind already there."""
    return build_variant_image(image, checkout, HIDDEN_FOLDER, directory)


def find_variant_source(image: DigestSteps, checkout: str, folder: str) -> str:
    """The directory whose files the spec ``folder`` of the checkout at ``checkout`` holds in a
    container of ``image``: the one bound over it, else the checkout's own."""
    target = posixpath.join(checkout, folder)
    return next((bind.source for bind in image.binds if bind.target == target), target)
