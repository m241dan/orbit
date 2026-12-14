"""Habitat proofs: the steps that prove a habitat, their containers, and each run's record."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from orbit.agent.domain.checks import Setup, setup_step
from orbit.agent.domain.containers import (
    WORKSPACE_LABEL,
    BindMount,
    ContainerSpec,
    MountMode,
    label_run,
)
from orbit.agent.domain.habitats import cut_failure
from orbit.agent.domain.verification import VerificationStep


@dataclass(frozen=True)
class ProofSteps:
    """The ``steps`` that prove a habitat, in the order they run."""

    steps: tuple[VerificationStep, ...]


@dataclass(frozen=True)
class NoProofSteps:
    """Why nothing can prove a habitat: its ``message``."""

    message: str


NO_TASK_CHECKS = (
    "No task checks are configured to prove this habitat; add verification steps to"
    " .orbit/config.toml."
)
"""What's said when a habitat can't be proven for want of task checks."""


def choose_proof_steps(
    setup: Setup | None,
    task_checks: Sequence[VerificationStep],
    verify: Sequence[VerificationStep] = (),
) -> ProofSteps | NoProofSteps:
    """The steps that prove a habitat: ``setup``'s command as the step ``setup``, if there is
    one, then the ``task_checks``, else, while there are none, the ``verify`` steps the owner
    confirmed for it; none, saying why, without either."""
    checks = task_checks or verify
    if not checks:
        return NoProofSteps(NO_TASK_CHECKS)
    setup_steps = () if setup is None else (setup_step(setup),)
    return ProofSteps((*setup_steps, *checks))


def choose_checkout_modes(proof: ProofSteps, setup: Setup | None) -> tuple[MountMode, ...]:
    """How each of ``proof``'s steps, as :func:`choose_proof_steps` chose them for ``setup``,
    mounts the proof checkout: setup's, first, writable, so what it installs stays for the
    checks; each check's as an overlay, so no check sees another's writes."""
    setups = 0 if setup is None else 1
    return tuple("writable" if index < setups else "overlay" for index in range(len(proof.steps)))


PROOF_USER = "0:0"
"""The user proof containers run as: the image's root, so what setup writes in the checkout
stays orbit's, until user namespaces map another."""


@dataclass(frozen=True)
class ProofMounts:
    """What a proof container mounts: the proof ``checkout``, as ``mode`` says, and the
    ``mirror`` its objects come from, read-only, each at its own path."""

    checkout: str
    mirror: str
    mode: MountMode


def build_proof_spec(
    workspace_id: str, image: str, mounts: ProofMounts, memory_mb: int | None, orbit_id: str
) -> ContainerSpec:
    """The container a step proving the workspace ``workspace_id``'s slice ``image`` runs in:
    as :data:`PROOF_USER`, with ``mounts``, on the open network, with only the image's own
    environment, at most ``memory_mb`` MB of memory when set, labelled as a run of the orbit
    ``orbit_id``, as :func:`label_run` says, and with the workspace."""
    return ContainerSpec(
        image=image,
        user=PROOF_USER,
        binds=(
            BindMount(mounts.checkout, mounts.checkout, mounts.mode),
            BindMount(mounts.mirror, mounts.mirror, "read-only"),
        ),
        env={},
        network="open",
        memory_mb=memory_mb,
        cpus=None,
        labels={WORKSPACE_LABEL: workspace_id, **label_run(orbit_id)},
    )


ProofOutcome = Literal["passed", "failed"]
"""How a habitat's proof came out."""


@dataclass(frozen=True)
class ProofStart:
    """A habitat's proof starting on the slice image ``digest``, built at ``commit``, at
    ``started``."""

    digest: str
    commit: str
    started: datetime


@dataclass(frozen=True)
class HabitatProof:
    """A run of a habitat's proof on the slice image ``digest``, built at ``commit``, from
    ``started`` to ``finished``, how it came out (``outcome``) and its ``output``: why it
    failed, its end kept as a record's failure is."""

    digest: str
    commit: str
    started: datetime
    finished: datetime
    outcome: ProofOutcome
    output: str


PROOFS_KEPT = 20
"""How many of a workspace's habitat proofs are kept: storing one more drops the oldest."""


def end_proof(start: ProofStart, finished: datetime, failure: str | None) -> HabitatProof:
    """The proof ``start`` began, ended at ``finished``: passed without ``failure``, else
    failed with it, the end of it kept within :data:`LAST_FAILURE_LIMIT`."""
    return HabitatProof(
        digest=start.digest,
        commit=start.commit,
        started=start.started,
        finished=finished,
        outcome="passed" if failure is None else "failed",
        output="" if failure is None else cut_failure(failure),
    )
