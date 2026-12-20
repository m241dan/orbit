"""Habitats, the trees and containers agents' work runs in: the record kept of each
workspace's habitat, as detected when it opens, its transitions as it's built, proven and goes
stale, the refusal of a build and of a coder's change to its Dockerfile or the config that
picks it, and how its failures are worded."""

import posixpath
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Literal

from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.habitat_settings import HabitatConfig, HabitatTable, read_habitat_table
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.verification import VerificationStep
from orbit.protocol import (
    HabitatAwaiting,
    HabitatChanged,
    HabitatPhase,
    HabitatSource,
    HabitatState,
)
from orbit.protocol.habitats import (
    HABITAT_BUILD_RUNNING,
    NO_HABITAT_DOCKERFILE,
    ConfirmRefusal,
    HabitatRefusal,
    find_confirm_refusal_code,
    find_habitat_refusal_code,
    word_confirm_refusal,
    word_habitat_refusal,
)
from orbit.wording import keep_tail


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


def list_dockerfile_candidates(configured: Iterable[str | None]) -> frozenset[str]:
    """The paths :func:`find_dockerfile` may find under each of ``configured``, the Dockerfiles
    configs name, none for one naming none: each named one, normalized, and
    :data:`ROOT_DOCKERFILES`; its verdict among only those tracked is the same as among every
    file tracked."""
    named = (posixpath.normpath(path) for path in configured if path is not None)
    return frozenset((*ROOT_DOCKERFILES, *named))


def detect_habitat(
    workspace_id: str,
    config: HabitatConfig | None,
    files: Collection[str],
    stored: HabitatRecord | None,
) -> HabitatRecord:
    """The record of the workspace ``workspace_id``'s habitat, as the project's ``[habitat]``
    table, ``config``, and ``files``, those tracked at the base commit, say: ``stored`` if it
    comes from the same origin, so its digests and proofs stand, with the hosts ``config`` adds;
    else a fresh one, saying so if the configured Dockerfile isn't tracked."""
    config_found = config or HabitatConfig()
    origin = _find_origin(config_found, files)
    if stored is not None and _is_same_origin(stored, origin):
        return _add_hosts(stored, config_found.allowed_hosts)
    failure = _word_missing_dockerfile(config_found.dockerfile, origin)
    return start_habitat(workspace_id, origin, config_found.allowed_hosts, failure)


def _add_hosts(record: HabitatRecord, hosts: Iterable[str]) -> HabitatRecord:
    """``record`` with those of ``hosts`` it doesn't allow yet allowed too, after its own;
    ``record`` itself when it allows them all."""
    new = tuple(host for host in hosts if host not in record.allowed_hosts)
    return replace(record, allowed_hosts=(*record.allowed_hosts, *new)) if new else record


def _find_origin(config: HabitatConfig, files: Collection[str]) -> HabitatOrigin:
    """Where the habitat ``config`` describes comes from, among ``files``, those tracked at
    the base commit."""
    return HabitatOrigin(
        source="repository" if config.dockerfile is None else "configured",
        dockerfile_path=find_dockerfile(files, config.dockerfile),
        target=config.target,
    )


def _is_same_origin(record: HabitatRecord, origin: HabitatOrigin) -> bool:
    """Whether ``record``'s habitat comes from ``origin``: the same source, Dockerfile and
    target; or, for a habitat the builder landed, the same Dockerfile and target whatever
    source detection names, since the builder's proposal is landed with the config that
    finds them."""
    found = _read_origin(record)
    if record.source == "builder":
        return replace(found, source=origin.source) == origin
    return found == origin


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


@dataclass(frozen=True)
class ProvenBuild:
    """A build its proof passed on: the ``habitat_digest`` and ``slice_digest`` of its images,
    the ``commit`` it was built at, the ``inputs`` it was built from (repository path to blob
    id), and the ``verify`` steps the owner confirmed, which prove it while the repository
    configures no task checks."""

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
    return replace(record, state="broken", last_failure=cut_failure(failure))


def cut_failure(failure: str) -> str:
    """``failure`` whole if it's within :data:`LAST_FAILURE_LIMIT`, else its end, after a
    marker, within it."""
    return keep_tail(failure, LAST_FAILURE_LIMIT, _CUT_MARKER)


def word_failure(name: str, output: str) -> str:
    """What a habitat's record says of the phase or step ``name`` that failed, printing
    ``output``."""
    return f"{name} failed:\n{output}" if output else f"{name} failed."


def word_save_failure(error: str) -> str:
    """What a habitat's record says of a build whose record or proof couldn't be saved, as
    ``error`` says."""
    return f"The habitat's build couldn't be saved: {error}"


def word_record_save_failure(error: str) -> str:
    """What's recorded of a habitat's record that couldn't be saved, as ``error`` says."""
    return f"The habitat's record couldn't be saved: {error}"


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


@dataclass(frozen=True)
class NoBuilder:
    """Nothing can build the workspace's habitat: no runtime, or no tree."""


@dataclass(frozen=True)
class BuilderReady:
    """A builder stands ready to build the habitat whose ``record`` it detected, if any yet."""

    record: HabitatRecord | None


type HabitatMode = NoBuilder | BuilderReady
"""Whether a workspace's habitat can be built: no builder, or a builder ready."""


def check_build(mode: HabitatMode, activity: BuildActivity) -> HabitatRecord | BuildBlocked:
    """The habitat's record to build in ``mode`` while ``activity``, or the build blocked, in
    this order: there's no builder, one runs already, or there's no Dockerfile to build."""
    if isinstance(mode, NoBuilder):
        return BuildBlocked(NO_HABITAT_DOCKERFILE)
    if activity == "building":
        return BuildBlocked(HABITAT_BUILD_RUNNING)
    if mode.record is None or mode.record.dockerfile_path is None:
        return BuildBlocked(NO_HABITAT_DOCKERFILE)
    return mode.record


def refuse_build(reason: HabitatRefusal) -> Refused:
    """The refusal of a habitat's build asked for, for ``reason``, coded and worded as
    :mod:`orbit.protocol.habitats` says."""
    return Refused(find_habitat_refusal_code(reason), word_habitat_refusal(reason))


def refuse_confirmation(reason: ConfirmRefusal) -> Refused:
    """The refusal of a habitat proposal's confirmation, for ``reason``, coded and worded as
    :mod:`orbit.protocol.habitats` says."""
    return Refused(find_confirm_refusal_code(reason), word_confirm_refusal(reason))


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


HABITAT_DOCKERFILE_REFUSAL = (
    "Only the habitat builder changes the habitat Dockerfile; ask for what you need with "
    "needs_habitat."
)
"""Why a coder's landing that changes the habitat's Dockerfile is refused."""


HABITAT_CONFIG_REFUSAL = (
    f"Only the habitat builder changes [habitat]'s dockerfile, target and allowed_hosts in "
    f"{CONFIG_PATH}; ask for what you need with needs_habitat."
)
"""Why a coder's landing that changes which Dockerfile, stage or hosts the habitat uses is
refused."""

HABITAT_CONFIG_KEYS = ("dockerfile", "target", "allowed_hosts")
"""The keys of a project's ``[habitat]`` table only the habitat builder changes."""


@dataclass(frozen=True)
class DetectionView:
    """What habitat detection sees at a commit: the ``files`` tracked there, and the Dockerfile
    its config's ``[habitat]`` table names, ``configured``, if any."""

    files: frozenset[str] = frozenset()
    configured: str | None = None


@dataclass(frozen=True)
class LandingChange:
    """What a coder's landing changed: the files ``changed``, and the project's config as it
    was at the landing's start, ``config_before``, and is at its head, ``config_after``, each
    TOML text, or none for no config or one the landing didn't change; and what detection sees
    at its ``start`` and its ``head``."""

    changed: tuple[str, ...]
    config_before: str | None = None
    config_after: str | None = None
    start: DetectionView = DetectionView()
    head: DetectionView = DetectionView()


def refuse_habitat_change(
    change: LandingChange, record: HabitatRecord | None, configured: str | None = None
) -> str | None:
    """Why a coder's landing that made ``change`` is refused, if its own commits chose the
    Dockerfile of the habitat ``record`` keeps: by changing the :data:`HABITAT_CONFIG_KEYS` of
    the config's ``[habitat]`` table, by changing its Dockerfile, or by changing which one
    detection finds, under the config committed or the Dockerfile the config the record was
    detected with names, ``configured``, if any; none if they didn't, or there's no habitat."""
    if record is None:
        return None
    before = _read_habitat_keys(change.config_before)
    if before != _read_habitat_keys(change.config_after):
        return HABITAT_CONFIG_REFUSAL
    if _has_dockerfile_change(change, record.dockerfile_path, configured):
        return HABITAT_DOCKERFILE_REFUSAL
    return None


def _has_dockerfile_change(
    change: LandingChange, dockerfile_path: str | None, configured: str | None
) -> bool:
    """Whether ``change`` changed the habitat's Dockerfile, ``dockerfile_path``, or which one
    :func:`find_dockerfile` finds between its start and head, under the configs committed
    there or under ``configured``, if any."""
    if dockerfile_path is not None and dockerfile_path in change.changed:
        return True
    start, head = change.start, change.head
    if find_dockerfile(start.files, start.configured) != find_dockerfile(
        head.files, head.configured
    ):
        return True
    return configured is not None and (
        find_dockerfile(start.files, configured) != find_dockerfile(head.files, configured)
    )


def read_configured_dockerfile(config: str | None) -> str | None:
    """The Dockerfile ``config``'s ``[habitat]`` table names, TOML text or none for no
    config; none if it names none, or isn't TOML with a ``habitat`` table naming one."""
    keys = _read_habitat_keys(config)
    dockerfile = None if keys is None else keys[HABITAT_CONFIG_KEYS.index("dockerfile")]
    return dockerfile if isinstance(dockerfile, str) else None


def _read_habitat_keys(config: str | None) -> tuple[object, ...] | None:
    """The values of :data:`HABITAT_CONFIG_KEYS` in ``config``'s ``[habitat]`` table, TOML
    text or none for no config, each none if unset; none if it isn't TOML or its ``habitat``
    isn't a table, so a change to or from such a config counts as one."""
    habitat = read_habitat_table(config)
    if not isinstance(habitat, HabitatTable):
        return None
    return tuple(habitat.table.get(key) for key in HABITAT_CONFIG_KEYS)


_BUILT_ON_OPEN: frozenset[HabitatState] = frozenset({"none", "stale", "building", "proving"})
"""The states a habitat is built and proven in as its workspace opens: never built, stale, or
left mid-build by a stopped orbit."""


def is_built_on_open(record: HabitatRecord) -> bool:
    """Whether ``record``'s habitat is built and proven as its workspace opens: it has a
    Dockerfile and is in one of :data:`_BUILT_ON_OPEN`'s states; a broken one waits for a
    change of its inputs or a rebuild asked for."""
    return record.dockerfile_path is not None and record.state in _BUILT_ON_OPEN


def find_proven_slice(record: HabitatRecord | None) -> str | None:
    """The digest of the slice the habitat ``record`` keeps was last proven on, while it's
    rebuilt, broken or stale even; none if there's no record yet or it was never proven."""
    return None if record is None else record.slice_digest


def show_habitat(record: HabitatRecord, awaiting: HabitatAwaiting | None = None) -> HabitatChanged:
    """The event that sends ``record`` to frontends, carrying the digest of the slice runs
    use, and the proposal ``awaiting`` the owner's confirmation, if any."""
    return HabitatChanged(
        workspace_id=record.workspace_id,
        state=record.state,
        source=record.source,
        dockerfile_path=record.dockerfile_path,
        target=record.target,
        digest=record.slice_digest,
        proven_at=record.proven_at,
        failure=record.last_failure,
        awaiting=awaiting,
    )
