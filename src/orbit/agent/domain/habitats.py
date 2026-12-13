"""Habitats, the trees and containers agents' work runs in: the user's habitat settings, a
project's ``[habitat]`` table, and the record kept of each workspace's habitat, as detected
when it opens."""

import posixpath
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from orbit.agent.domain.checks import Setup, check_relative_paths, setup_step
from orbit.agent.domain.config_errors import ConfigError, validation_problems
from orbit.agent.domain.containers import WORKSPACE_LABEL, BindMount, ContainerSpec, MountMode
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import HabitatChanged, HabitatPhase, HabitatSource, HabitatState
from orbit.protocol.habitats import (
    HABITAT_BUILD_RUNNING,
    NO_HABITAT_DOCKERFILE,
    HabitatRefusal,
    find_habitat_refusal_code,
    word_habitat_refusal,
)

_SEGMENT = re.compile(r"[A-Za-z0-9._-]+")
_HOST = re.compile(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*")
_UNIX_SCHEME = "unix://"


class HabitatSettings(BaseModel):
    """The user config's ``[habitats]``: ``enabled``, whether agents' work runs in trees made
    from a mirror of each repository, the first step towards running it in containers, off by
    default and experimental; the ``runner`` socket ``orbit serve`` reaches ``orbit runner`` at;
    and the ``tools_image`` the agent slice copies the agents' runtimes from."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    enabled: bool = Field(
        default=False,
        description="Run agents' work in trees made from a mirror of each repository, towards"
        " containers. Experimental.",
    )
    runner: str = Field(
        default="unix:///run/orbit/runner.sock",
        description="Where orbit serve reaches orbit runner, a unix:// socket URL.",
    )
    tools_image: str = Field(
        default="localhost/orbit-tools:latest",
        min_length=1,
        description="The image the agent slice copies Claude Code, Kiro and uv from: the"
        " orbit-tools stage.",
    )

    @field_validator("runner")
    @classmethod
    def _check_runner(cls, runner: str) -> str:
        if not runner.startswith(_UNIX_SCHEME) or not find_runner_socket(runner).startswith("/"):
            raise ValueError(f"{runner!r} isn't a unix:// URL with an absolute socket path")
        return runner

    @field_validator("tools_image")
    @classmethod
    def _check_tools_image(cls, image: str) -> str:
        if image.startswith("-"):
            raise ValueError(f"{image!r} isn't an image name: it starts with '-'")
        return image


def find_runner_socket(runner: str) -> str:
    """The socket path of ``runner``, a ``unix://`` URL such as ``[habitats] runner``."""
    return runner.removeprefix(_UNIX_SCHEME)


class HabitatConfig(BaseModel):
    """A project's ``[habitat]`` table: its habitat's ``dockerfile`` and build stage,
    ``target``, the ``inputs`` whose changes mean a rebuild, and the ``allowed_hosts`` its
    builds and runs may reach."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    dockerfile: str | None = Field(
        default=None,
        description="The habitat's Dockerfile, in the repository; by default a root Containerfile,"
        " then Dockerfile.",
    )
    target: str | None = Field(
        default=None, min_length=1, description="The build stage to use; by default the last."
    )
    inputs: tuple[str, ...] = Field(
        default=(),
        description="More paths whose changes rebuild the habitat, beside lockfiles, its"
        " Dockerfile and tool versions.",
    )
    allowed_hosts: tuple[str, ...] = Field(
        default=(),
        description="Hosts its builds and runs may reach beyond the public registries; each needs"
        " the owner's approval.",
    )

    @field_validator("dockerfile")
    @classmethod
    def _check_dockerfile(cls, dockerfile: str | None) -> str | None:
        return None if dockerfile is None else check_relative_paths((dockerfile,))[0]

    @field_validator("inputs")
    @classmethod
    def _check_inputs(cls, inputs: tuple[str, ...]) -> tuple[str, ...]:
        return check_relative_paths(inputs)

    @field_validator("allowed_hosts")
    @classmethod
    def _check_hosts(cls, hosts: tuple[str, ...]) -> tuple[str, ...]:
        for host in hosts:
            if _HOST.fullmatch(host) is None:
                raise ValueError(f"{host!r} isn't a host name, without a scheme, port or path")
        return hosts


@dataclass(frozen=True)
class HabitatOrigin:
    """Where a habitat comes from: its ``source``, its Dockerfile, ``dockerfile_path``, if one
    was found, and its build stage, ``target``, by default the last."""

    source: HabitatSource
    dockerfile_path: str | None
    target: str | None


@dataclass(frozen=True)
class HabitatRecord:
    """The record of the workspace ``workspace_id``'s habitat: where it comes from
    (``source``, ``dockerfile_path`` and ``target``), the digests of its base image, its image
    and its slice, the ``inputs`` it was built from (repository path to blob id), its ``verify``
    steps, the ``allowed_hosts`` its builds and runs may reach, its ``state``, the commit it was
    built at, when it was last proven, and why it last failed."""

    workspace_id: str
    source: HabitatSource
    dockerfile_path: str | None
    target: str | None
    base_digest: str | None
    habitat_digest: str | None
    slice_digest: str | None
    inputs: Mapping[str, str] = field(hash=False)
    verify: tuple[VerificationStep, ...]
    allowed_hosts: tuple[str, ...]
    state: HabitatState
    built_at_commit: str | None
    proven_at: datetime | None
    last_failure: str | None


def start_habitat(
    workspace_id: str,
    origin: HabitatOrigin,
    allowed_hosts: tuple[str, ...],
    last_failure: str | None = None,
) -> HabitatRecord:
    """The fresh record of the workspace ``workspace_id``'s habitat from ``origin``, reaching
    ``allowed_hosts``: not built, with no digests, inputs, steps or proofs, and
    ``last_failure``, if any."""
    return HabitatRecord(
        workspace_id=workspace_id,
        source=origin.source,
        dockerfile_path=origin.dockerfile_path,
        target=origin.target,
        base_digest=None,
        habitat_digest=None,
        slice_digest=None,
        inputs={},
        verify=(),
        allowed_hosts=allowed_hosts,
        state="none",
        built_at_commit=None,
        proven_at=None,
        last_failure=last_failure,
    )


ROOT_DOCKERFILES = ("Containerfile", "Dockerfile")
"""The Dockerfiles a repository's root may hold its habitat in, in the order they're looked for."""


def find_dockerfile(files: Collection[str], configured: str | None) -> str | None:
    """The habitat's Dockerfile among ``files``, those tracked at the base commit: the
    ``configured`` one by its git path, normalized, if set and tracked; else, unless one is
    configured, the first of :data:`ROOT_DOCKERFILES` tracked at the root; none if none is."""
    if configured is not None:
        path = posixpath.normpath(configured)
        return path if path in files else None
    return next((name for name in ROOT_DOCKERFILES if name in files), None)


def detect_habitat(
    workspace_id: str,
    config: HabitatConfig | None,
    files: Collection[str],
    stored: HabitatRecord | None,
) -> HabitatRecord:
    """The record of the workspace ``workspace_id``'s habitat, as the project's ``[habitat]``
    table, ``config``, and ``files``, those tracked at the base commit, say: ``stored`` itself
    if it comes from the same source, Dockerfile and target, so its digests and proofs stand;
    else a fresh one, saying so if the configured Dockerfile isn't tracked."""
    config_found = config or HabitatConfig()
    origin = _find_origin(config_found, files)
    if stored is not None and _read_origin(stored) == origin:
        return stored
    failure = _word_missing_dockerfile(config_found.dockerfile, origin)
    return start_habitat(workspace_id, origin, config_found.allowed_hosts, failure)


def _find_origin(config: HabitatConfig, files: Collection[str]) -> HabitatOrigin:
    """Where the habitat ``config`` describes comes from, among ``files``, those tracked at
    the base commit."""
    return HabitatOrigin(
        source="repository" if config.dockerfile is None else "configured",
        dockerfile_path=find_dockerfile(files, config.dockerfile),
        target=config.target,
    )


def _read_origin(record: HabitatRecord) -> HabitatOrigin:
    """Where ``record``'s habitat comes from."""
    return HabitatOrigin(record.source, record.dockerfile_path, record.target)


def _word_missing_dockerfile(configured: str | None, origin: HabitatOrigin) -> str | None:
    """Why the habitat from ``origin`` has no Dockerfile, if the ``configured`` one isn't
    tracked; none otherwise."""
    if configured is None or origin.dockerfile_path is not None:
        return None
    return (
        f"The configured habitat Dockerfile {configured} isn't in the repository at the base"
        " commit."
    )


HABITAT_INPUT_NAMES: frozenset[str] = frozenset(
    (
        "uv.lock",
        "poetry.lock",
        "Pipfile.lock",
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "Cargo.lock",
        "go.sum",
        "Gemfile.lock",
        "composer.lock",
        ".tool-versions",
        "mise.toml",
        "rust-toolchain",
        "rust-toolchain.toml",
        ".python-version",
        ".nvmrc",
        "Containerfile",
        "Dockerfile",
    )
)
"""The names of the lockfiles, tool versions and Dockerfiles, at any depth, whose changes mean
a habitat's rebuild, beside the ``requirements*.txt`` files."""

_REQUIREMENTS_PREFIX = "requirements"
_REQUIREMENTS_SUFFIX = ".txt"

_DOCKERIGNORE = ".dockerignore"


def find_habitat_inputs(
    files: Collection[str],
    dockerfile_path: str | None,
    config: HabitatConfig | None,
    setup: Setup | None,
) -> frozenset[str]:
    """The habitat's inputs among ``files``, those tracked at the base commit: its Dockerfile,
    ``dockerfile_path``, the ``.dockerignore`` at the root and beside it, ``config``'s
    ``inputs``, ``setup``'s ``watch`` paths, and every file named as :func:`_is_input_name` says.
    Configured paths are normalized first, so ``./tools/x.sh`` names the git path
    ``tools/x.sh``."""
    named = {
        posixpath.normpath(path)
        for path in (
            _DOCKERIGNORE,
            *_find_dockerfile_paths(dockerfile_path),
            *_find_configured_inputs(config, setup),
        )
    }
    return frozenset(
        path for path in files if path in named or _is_input_name(posixpath.basename(path))
    )


def _find_configured_inputs(config: HabitatConfig | None, setup: Setup | None) -> tuple[str, ...]:
    """The paths, as configured, of ``config``'s ``inputs`` and ``setup``'s ``watch``."""
    return (
        *(config.inputs if config is not None else ()),
        *(setup.watch if setup is not None else ()),
    )


def _find_dockerfile_paths(dockerfile_path: str | None) -> tuple[str, ...]:
    """The Dockerfile ``dockerfile_path`` and the ``.dockerignore`` beside it, if there is
    one."""
    if dockerfile_path is None:
        return ()
    return (dockerfile_path, posixpath.join(posixpath.dirname(dockerfile_path), _DOCKERIGNORE))


def _is_input_name(name: str) -> bool:
    """Whether a file called ``name`` is a habitat input wherever it is: one of
    :data:`HABITAT_INPUT_NAMES`, or a ``requirements*.txt``."""
    return name in HABITAT_INPUT_NAMES or (
        name.startswith(_REQUIREMENTS_PREFIX) and name.endswith(_REQUIREMENTS_SUFFIX)
    )


InputBaseline = Literal["proven", "landing"]
"""What a landing's inputs are compared with to tell whether a habitat went stale: the inputs it
was ``proven`` from, or those at the base before the ``landing``, the landing's own change."""

_PROVEN_FROM_INPUTS: frozenset[HabitatState] = frozenset({"proven", "stale"})
"""The states of a habitat whose record's inputs are those it was proven from and runs on."""


def choose_input_baseline(record: HabitatRecord) -> InputBaseline:
    """What a landing's inputs are compared with for ``record``: the inputs it was proven from
    while it's proven or stale; else, as a broken, never built or mid-build habitat isn't
    running on its record's inputs, the inputs before the landing, so only the landing's own
    change of them counts."""
    return "proven" if record.state in _PROVEN_FROM_INPUTS else "landing"


def find_stale_inputs(
    record: HabitatRecord, before: Mapping[str, str], current: Mapping[str, str]
) -> tuple[str, ...]:
    """The input paths, sorted, that make ``record``'s habitat stale after a landing: those
    whose blob id in ``current``, the inputs at the new base by path, differs from the one
    :func:`choose_input_baseline` chooses, ``record``'s own or ``before``'s, the inputs before
    the landing, those added or removed included. ``before`` is unused, and may be left empty,
    when ``record``'s own are chosen."""
    baseline = record.inputs if choose_input_baseline(record) == "proven" else before
    paths = baseline.keys() | current.keys()
    return tuple(sorted(path for path in paths if baseline.get(path) != current.get(path)))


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
    setup: Setup | None, task_checks: Sequence[VerificationStep]
) -> ProofSteps | NoProofSteps:
    """The steps that prove a habitat: ``setup``'s command as the step ``setup``, if there is
    one, then the ``task_checks``; none, saying why, without task checks."""
    if not task_checks:
        return NoProofSteps(NO_TASK_CHECKS)
    setup_steps = () if setup is None else (setup_step(setup),)
    return ProofSteps((*setup_steps, *task_checks))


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


def build_proof_spec(workspace_id: str, image: str, mounts: ProofMounts) -> ContainerSpec:
    """The container a step proving the workspace ``workspace_id``'s slice ``image`` runs in:
    as :data:`PROOF_USER`, with ``mounts``, on the open network, with only the image's own
    environment, labelled with the workspace."""
    return ContainerSpec(
        image=image,
        user=PROOF_USER,
        binds=(
            BindMount(mounts.checkout, mounts.checkout, mounts.mode),
            BindMount(mounts.mirror, mounts.mirror, "read-only"),
        ),
        env={},
        network="open",
        memory_mb=None,
        cpus=None,
        labels={WORKSPACE_LABEL: workspace_id},
    )


@dataclass(frozen=True)
class ProvenBuild:
    """A build its proof passed on: the ``habitat_digest`` and ``slice_digest`` of its images,
    the ``commit`` it was built at, the ``inputs`` it was built from (repository path to blob
    id), and the ``verify`` steps that proved it."""

    habitat_digest: str
    slice_digest: str
    commit: str
    inputs: Mapping[str, str] = field(hash=False)
    verify: tuple[VerificationStep, ...]


LAST_FAILURE_LIMIT = 4_000
"""How many characters of a failure a habitat's record keeps, from its end."""

_CUT_MARKER = "… "


def start_building(record: HabitatRecord) -> HabitatRecord:
    """``record`` being built, its last proven digests kept."""
    return replace(record, state="building")


def start_proving(record: HabitatRecord) -> HabitatRecord:
    """``record`` being proven, its last proven digests kept."""
    return replace(record, state="proving")


def prove(record: HabitatRecord, build: ProvenBuild, now: datetime) -> HabitatRecord:
    """``record`` proven ``now`` on ``build``, with its digests, commit, inputs and steps, and
    no failure."""
    return replace(
        record,
        habitat_digest=build.habitat_digest,
        slice_digest=build.slice_digest,
        built_at_commit=build.commit,
        inputs=build.inputs,
        verify=build.verify,
        state="proven",
        proven_at=now,
        last_failure=None,
    )


def break_habitat(record: HabitatRecord, failure: str) -> HabitatRecord:
    """``record`` broken by ``failure``, the end of it kept, within
    :data:`LAST_FAILURE_LIMIT`, and its last proven digests kept."""
    return replace(record, state="broken", last_failure=_cut_failure(failure))


def _cut_failure(failure: str) -> str:
    """``failure`` whole if it's within :data:`LAST_FAILURE_LIMIT`, else its end, after a
    marker, within it."""
    if len(failure) <= LAST_FAILURE_LIMIT:
        return failure
    return _CUT_MARKER + failure[len(failure) - LAST_FAILURE_LIMIT + len(_CUT_MARKER) :]


def word_failure(name: str, output: str) -> str:
    """What a habitat's record says of the phase or step ``name`` that failed, printing
    ``output``."""
    return f"{name} failed:\n{output}" if output else f"{name} failed."


PHASE_NAMES: dict[HabitatPhase, str] = {"build": "Build", "slice": "Slice", "prove": "Proof"}
"""What a habitat's record calls each phase that fails."""


def word_phase_failure(phase: HabitatPhase, output: str) -> str:
    """What a habitat's record says of the ``phase`` that failed, printing ``output``."""
    return word_failure(PHASE_NAMES[phase], output)


BuildActivity = Literal["building", "idle"]
"""Whether a workspace's habitat is being built now."""


@dataclass(frozen=True)
class BuildBlocked:
    """A habitat's build that may not start, for ``reason``."""

    reason: HabitatRefusal


def check_build(
    record: HabitatRecord | None, activity: BuildActivity
) -> HabitatRecord | BuildBlocked:
    """The habitat's ``record`` to build while ``activity``, or the build blocked: one runs
    already, or there's no Dockerfile to build."""
    if activity == "building":
        return BuildBlocked(HABITAT_BUILD_RUNNING)
    if record is None or record.dockerfile_path is None:
        return BuildBlocked(NO_HABITAT_DOCKERFILE)
    return record


def refuse_build(reason: HabitatRefusal) -> Refused:
    """The refusal of a habitat's build asked for, for ``reason``, coded and worded as
    :mod:`orbit.protocol.habitats` says."""
    return Refused(find_habitat_refusal_code(reason), word_habitat_refusal(reason))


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
        output="" if failure is None else _cut_failure(failure),
    )


def mark_stale(record: HabitatRecord) -> HabitatRecord:
    """``record`` gone stale, its last proven digests kept until a rebuild is proven."""
    return replace(record, state="stale")


@dataclass(frozen=True)
class StartRebuild:
    """Save the habitat's ``record``, gone stale, and start its rebuild."""

    record: HabitatRecord


@dataclass(frozen=True)
class QueueRebuild:
    """Only queue a rebuild behind the build that runs, leaving the habitat's record as it is."""


type RebuildStep = StartRebuild | QueueRebuild
"""What a change of a habitat's inputs does: mark it stale and rebuild it, or queue a build."""


def choose_rebuild(record: HabitatRecord, activity: BuildActivity) -> RebuildStep:
    """What a change of the inputs of ``record``'s habitat does while its builder is
    ``activity``: only queue a build behind the one that runs, whatever the record says yet,
    else mark it stale and start one."""
    if activity == "building":
        return QueueRebuild()
    return StartRebuild(mark_stale(record))


def word_rebuild_reason(paths: Sequence[str]) -> str:
    """Why a habitat is rebuilt after a landing changed its inputs ``paths``."""
    return f"inputs changed: {', '.join(paths)}"


_BUILT_ON_OPEN: frozenset[HabitatState] = frozenset({"none", "stale", "building", "proving"})
"""The states a habitat is built and proven in as its workspace opens: never built, stale, or
left mid-build by a stopped orbit."""


def is_built_on_open(record: HabitatRecord) -> bool:
    """Whether ``record``'s habitat is built and proven as its workspace opens: it has a
    Dockerfile and is in one of :data:`_BUILT_ON_OPEN`'s states; a broken one waits for a
    change of its inputs or a rebuild asked for."""
    return record.dockerfile_path is not None and record.state in _BUILT_ON_OPEN


def show_habitat(record: HabitatRecord) -> HabitatChanged:
    """The event that sends ``record`` to frontends, carrying the digest of the slice runs
    use."""
    return HabitatChanged(
        workspace_id=record.workspace_id,
        state=record.state,
        source=record.source,
        dockerfile_path=record.dockerfile_path,
        target=record.target,
        digest=record.slice_digest,
        proven_at=record.proven_at,
        failure=record.last_failure,
    )


class _UserConfig(BaseModel):
    """The parts of the user config orbit reads; the rest is left for later orbits."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    habitats: HabitatSettings = HabitatSettings()


def load_habitats(data: dict[str, Any]) -> HabitatSettings:
    """The habitat settings in ``data``, a user config file's contents, over the defaults; its
    tables but ``[habitats]`` are ignored.

    Raises :class:`ConfigError` naming the key if ``[habitats]`` is invalid.
    """
    try:
        return _UserConfig.model_validate(data).habitats
    except ValidationError as exc:
        raise ConfigError(validation_problems(exc)) from None


def is_path_segment(name: str) -> bool:
    """Whether ``name``, such as a workspace id or a checkout's name, can be one segment of a
    path and of a git ref: letters, digits, ``.``, ``_`` and ``-`` only, and not ``.`` or
    ``..``."""
    return _SEGMENT.fullmatch(name) is not None and name not in (".", "..")
