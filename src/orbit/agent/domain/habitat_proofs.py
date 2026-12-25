from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from orbit.agent.domain.checks import Setup, setup_step
from orbit.agent.domain.containers import (
    WORKSPACE_LABEL,
    BindMount,
    ContainerSpec,
    MountMode,
    RunNetwork,
    TestAccess,
    label_run,
)
from orbit.agent.domain.habitat_settings import HabitatConfig
from orbit.agent.domain.habitats import cut_failure
from orbit.agent.domain.memory import Memory, convert_megabytes
from orbit.agent.domain.verification import VerificationStep


@dataclass(frozen=True)
class ProofSteps:
    steps: tuple[VerificationStep, ...]


@dataclass(frozen=True)
class NoProofSteps:
    message: str


NO_TASK_CHECKS = (
    "No task checks are configured to prove this habitat; add verification steps to"
    " .orbit/config.toml."
)


def choose_proof_steps(
    setup: Setup | None,
    task_checks: Sequence[VerificationStep],
    verify: Sequence[VerificationStep] = (),
) -> ProofSteps | NoProofSteps:
    checks = task_checks or verify
    if not checks:
        return NoProofSteps(NO_TASK_CHECKS)
    setup_steps = () if setup is None else (setup_step(setup),)
    return ProofSteps((*setup_steps, *checks))


def choose_checkout_modes(proof: ProofSteps, setup: Setup | None) -> tuple[MountMode, ...]:
    """How each of ``proof``'s steps mounts the proof checkout, for ``proof`` as
    :func:`choose_proof_steps` chose it with the same ``setup``."""
    setups = 0 if setup is None else 1
    return tuple("writable" if index < setups else "overlay" for index in range(len(proof.steps)))


@dataclass(frozen=True)
class ProofMounts:
    checkout: str
    mirror: str
    mode: MountMode


@dataclass(frozen=True)
class StepRun:
    workspace_id: str
    orbit_id: str
    memory: Memory | None
    env: Mapping[str, str] = field(default_factory=dict)
    test_access: TestAccess = "none"
    tmp_size: Memory | None = None


def choose_test_access(config: HabitatConfig | None) -> TestAccess:
    return "test-podman" if config is not None and config.test_podman else "none"


def choose_tmp_size(config: HabitatConfig | None) -> Memory | None:
    tmp_mb = None if config is None else config.check_tmp_mb
    return None if tmp_mb is None else convert_megabytes(tmp_mb)


def build_proof_spec(run: StepRun, image: str, mounts: ProofMounts) -> ContainerSpec:
    return ContainerSpec(
        image=image,
        user="0:0",
        binds=(
            BindMount(mounts.checkout, mounts.checkout, mounts.mode),
            BindMount(mounts.mirror, mounts.mirror, "read-only"),
        ),
        env=dict(run.env),
        network=RunNetwork(run.workspace_id),
        memory=run.memory,
        labels={WORKSPACE_LABEL: run.workspace_id, **label_run(run.orbit_id)},
        identity="mapped",
        kind="check",
        test_access=run.test_access,
        tmp_size=run.tmp_size,
    )


ProofOutcome = Literal["passed", "failed"]


@dataclass(frozen=True)
class ProofStart:
    digest: str
    commit: str
    started: datetime


@dataclass(frozen=True)
class HabitatProof:
    digest: str
    commit: str
    started: datetime
    finished: datetime
    outcome: ProofOutcome
    output: str


PROOFS_KEPT = 20


def end_proof(start: ProofStart, finished: datetime, failure: str | None) -> HabitatProof:
    return HabitatProof(
        digest=start.digest,
        commit=start.commit,
        started=start.started,
        finished=finished,
        outcome="passed" if failure is None else "failed",
        output="" if failure is None else cut_failure(failure),
    )
