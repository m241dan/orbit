import posixpath
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Literal

from orbit.agent.domain.changed_files import ChangedFiles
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
from orbit.wording import TAIL_CUT_MARK, keep_tail


@dataclass(frozen=True)
class HabitatOrigin:
    source: HabitatSource
    dockerfile_path: str | None
    target: str | None


@dataclass(frozen=True)
class HabitatRecord:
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


def find_dockerfile(files: Collection[str], configured: str | None) -> str | None:
    if configured is not None:
        path = posixpath.normpath(configured)
        return path if path in files else None
    return next((name for name in ROOT_DOCKERFILES if name in files), None)


def list_dockerfile_candidates(configured: Iterable[str | None]) -> frozenset[str]:
    """The paths :func:`find_dockerfile` may find under each of ``configured``: its verdict among
    only those tracked is the same as among every file tracked."""
    named = (posixpath.normpath(path) for path in configured if path is not None)
    return frozenset((*ROOT_DOCKERFILES, *named))


def detect_habitat(
    workspace_id: str,
    config: HabitatConfig | None,
    files: Collection[str],
    stored: HabitatRecord | None,
) -> HabitatRecord:
    config_found = config or HabitatConfig()
    origin = _find_origin(config_found, files)
    if stored is not None and _is_same_origin(stored, origin):
        return _add_hosts(stored, config_found.allowed_hosts)
    failure = _word_missing_dockerfile(config_found.dockerfile, origin)
    return start_habitat(workspace_id, origin, config_found.allowed_hosts, failure)


def _add_hosts(record: HabitatRecord, hosts: Iterable[str]) -> HabitatRecord:
    new = tuple(host for host in hosts if host not in record.allowed_hosts)
    return replace(record, allowed_hosts=(*record.allowed_hosts, *new)) if new else record


def _find_origin(config: HabitatConfig, files: Collection[str]) -> HabitatOrigin:
    return HabitatOrigin(
        source="repository" if config.dockerfile is None else "configured",
        dockerfile_path=find_dockerfile(files, config.dockerfile),
        target=config.target,
    )


def _is_same_origin(record: HabitatRecord, origin: HabitatOrigin) -> bool:
    found = _read_origin(record)
    if record.source == "builder":
        return replace(found, source=origin.source) == origin
    return found == origin


def _read_origin(record: HabitatRecord) -> HabitatOrigin:
    return HabitatOrigin(record.source, record.dockerfile_path, record.target)


def _word_missing_dockerfile(configured: str | None, origin: HabitatOrigin) -> str | None:
    if configured is None or origin.dockerfile_path is not None:
        return None
    return (
        f"The configured habitat Dockerfile {configured} isn't in the repository at the base"
        " commit."
    )


@dataclass(frozen=True)
class ProvenBuild:
    habitat_digest: str
    slice_digest: str
    commit: str
    inputs: Mapping[str, str] = field(hash=False)
    verify: tuple[VerificationStep, ...]
    proof_id: int | None = None


MAX_LAST_FAILURE_CHARACTERS = 4_000


def start_building(record: HabitatRecord) -> HabitatRecord:
    return replace(record, state="building")


def start_proving(record: HabitatRecord) -> HabitatRecord:
    return replace(record, state="proving")


def prove(record: HabitatRecord, build: ProvenBuild, now: datetime) -> HabitatRecord:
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
    return replace(record, state="broken", last_failure=cut_failure(failure))


def cut_failure(failure: str) -> str:
    return keep_tail(failure, MAX_LAST_FAILURE_CHARACTERS, TAIL_CUT_MARK)


def word_failure(name: str, output: str) -> str:
    return f"{name} failed:\n{output}" if output else f"{name} failed."


def word_save_failure(error: str) -> str:
    return f"The habitat's build couldn't be saved: {error}"


def word_record_save_failure(error: str) -> str:
    return f"The habitat's record couldn't be saved: {error}"


PHASE_NAMES: dict[HabitatPhase, str] = {"build": "Build", "slice": "Slice", "prove": "Proof"}


def word_phase_failure(phase: HabitatPhase, output: str) -> str:
    return word_failure(PHASE_NAMES[phase], output)


BuildActivity = Literal["building", "idle"]


@dataclass(frozen=True)
class BuildBlocked:
    reason: HabitatRefusal


def check_build(
    record: HabitatRecord | None, activity: BuildActivity
) -> HabitatRecord | BuildBlocked:
    if activity == "building":
        return BuildBlocked(HABITAT_BUILD_RUNNING)
    if record is None or record.dockerfile_path is None:
        return BuildBlocked(NO_HABITAT_DOCKERFILE)
    return record


def refuse_build(reason: HabitatRefusal) -> Refused:
    return Refused(find_habitat_refusal_code(reason), word_habitat_refusal(reason))


def refuse_confirmation(reason: ConfirmRefusal) -> Refused:
    return Refused(find_confirm_refusal_code(reason), word_confirm_refusal(reason))


def mark_stale(record: HabitatRecord) -> HabitatRecord:
    return replace(record, state="stale")


def can_start_rebuild(activity: BuildActivity) -> bool:
    return activity == "idle"


def word_rebuild_reason(paths: Sequence[str]) -> str:
    return f"inputs changed: {', '.join(paths)}"


HABITAT_DOCKERFILE_REFUSAL = (
    "Only the habitat builder changes the habitat Dockerfile; ask for what you need with "
    "needs_habitat."
)


HABITAT_CONFIG_REFUSAL = (
    f"Only the habitat builder changes [habitat]'s dockerfile, target and allowed_hosts in "
    f"{CONFIG_PATH}; ask for what you need with needs_habitat."
)

HABITAT_CONFIG_KEYS = ("dockerfile", "target", "allowed_hosts")


@dataclass(frozen=True)
class DetectionView:
    files: frozenset[str] = frozenset()
    configured: str | None = None


@dataclass(frozen=True)
class LandingChange:
    """The ``files`` a landing changed, with the Dockerfiles found at its ``start`` and ``head``,
    and the name of the habitat recipe at its head, ``recipe``, read only when Orbit proved one
    for the work landing."""

    files: ChangedFiles
    start: DetectionView = DetectionView()
    head: DetectionView = DetectionView()
    recipe: str | None = None


def refuse_habitat_change(
    change: LandingChange,
    record: HabitatRecord | None,
    configured: str | None = None,
    proven: Collection[str] = frozenset(),
) -> str | None:
    """Why ``change`` may not land over ``record``'s habitat; none if it may. A change whose
    recipe is one of those ``proven`` for the work landing may change the recipe, but not
    ``allowed_hosts``."""
    if record is None:
        return None
    before = _read_habitat_keys(change.files.config_before)
    after = _read_habitat_keys(change.files.config_after)
    if change.recipe is not None and change.recipe in proven:
        return _refuse_hosts_change(before, after)
    if before != after:
        return HABITAT_CONFIG_REFUSAL
    if _has_dockerfile_change(change, record.dockerfile_path, configured):
        return HABITAT_DOCKERFILE_REFUSAL
    return None


def _has_dockerfile_change(
    change: LandingChange, dockerfile_path: str | None, configured: str | None
) -> bool:
    if dockerfile_path is not None and dockerfile_path in change.files.changed:
        return True
    start, head = change.start, change.head
    if find_dockerfile(start.files, start.configured) != find_dockerfile(
        head.files, head.configured
    ):
        return True
    return configured is not None and (
        find_dockerfile(start.files, configured) != find_dockerfile(head.files, configured)
    )


def _refuse_hosts_change(
    before: tuple[object, ...] | None, after: tuple[object, ...] | None
) -> str | None:
    return None if _read_hosts(before) == _read_hosts(after) else HABITAT_CONFIG_REFUSAL


def _read_hosts(keys: tuple[object, ...] | None) -> object:
    return None if keys is None else keys[HABITAT_CONFIG_KEYS.index("allowed_hosts")]


def read_configured_dockerfile(config: str | None) -> str | None:
    keys = _read_habitat_keys(config)
    dockerfile = None if keys is None else keys[HABITAT_CONFIG_KEYS.index("dockerfile")]
    return dockerfile if isinstance(dockerfile, str) else None


def _read_habitat_keys(config: str | None) -> tuple[object, ...] | None:
    habitat = read_habitat_table(config)
    if not isinstance(habitat, HabitatTable):
        return None
    return tuple(habitat.table.get(key) for key in HABITAT_CONFIG_KEYS)


_BUILT_ON_OPEN: frozenset[HabitatState] = frozenset({"none", "stale", "building", "proving"})


def is_built_on_open(record: HabitatRecord) -> bool:
    return record.dockerfile_path is not None and record.state in _BUILT_ON_OPEN


def find_proven_slice(record: HabitatRecord | None) -> str | None:
    """The digest of the slice the habitat was last proven on, kept while it's rebuilt, broken or
    stale."""
    return None if record is None else record.slice_digest


def show_habitat(record: HabitatRecord, awaiting: HabitatAwaiting | None = None) -> HabitatChanged:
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
