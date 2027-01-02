import posixpath
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from orbit.agent.domain.containers import BindMount, MountMode, is_orbit_of
from orbit.agent.domain.pairs import Contract
from orbit.agent.domain.path_segments import is_path_segment
from orbit.agent.domain.roles import Role, Workspace
from orbit.agent.domain.runtimes import CLAUDE, KIRO
from orbit.agent.domain.spec_folder import (
    SpecExclusion,
    TrackedFile,
    build_spec_excludes,
    find_base_files,
    select_carried_files,
)
from orbit.protocol import EXPERIMENTER, PROVER

UPLOADS_TARGET = "/work/.orbit-uploads"

CONTRACT_TARGET = "/work/.orbit-contract"

HANDED_TARGETS = frozenset({UPLOADS_TARGET, CONTRACT_TARGET})

KEPT_TARGET = "/work/.orbit-kept"

HIDDEN_FOLDER = ".orbit-hidden"

NO_CHECKOUT_WORKDIR = "/work"

CODER = "coder"

MountsFor = Literal["conversational-planner", "other-run"]

RunShape = Literal["conversation", "task-run"]

THROWAWAY_COPY_ROLES = frozenset({PROVER, EXPERIMENTER})

_CHECKOUT_MODES: Mapping[Workspace, MountMode] = {
    "worktree": "writable",
    "snapshot": "read-only",
    "copy": "writable",
    "checkout": "read-only",
}


@dataclass(frozen=True)
class CheckoutMount:
    workspace_id: str
    commit: str
    target: str
    mode: MountMode


@dataclass(frozen=True)
class RuntimeStateMount:
    identity: str
    runtime: str


@dataclass(frozen=True)
class UploadsMount:
    workspace_id: str
    target: str


@dataclass(frozen=True)
class ContractMount:
    contract: Contract
    target: str


@dataclass(frozen=True)
class SpecMount:
    """Orbit's copy of the project's spec ``folder``, mounted read-only over the folder in the run's
    checkout: the ``base``'s files under it, as git tracks them, with the carried proofs' text
    ``files`` beside them, each by its path from the project's top level, ``None`` naming one of
    the base's the copy leaves out; its ``exclusion`` says whether git in the checkout is to
    ignore the folder."""

    folder: str
    files: Mapping[str, str | None]
    exclusion: SpecExclusion
    base: tuple[TrackedFile, ...] = ()


Mount = CheckoutMount | RuntimeStateMount | UploadsMount | ContractMount | SpecMount


@dataclass(frozen=True)
class SpecCopy:
    """Orbit's copy of the spec ``folder`` for a run in ``role``: the carried proofs' text
    ``files``, lying over the ``base``'s files of the same paths, each by its path from the
    project's top level, ``None`` for one the copy deletes; its ``exclusion`` says whether git in
    a checkout is to ignore the folder."""

    role: str
    folder: str
    files: Mapping[str, str | None]
    exclusion: SpecExclusion
    base: tuple[TrackedFile, ...] = ()


@dataclass(frozen=True)
class Handed:
    """What a run is handed beside its checkouts: a pair's ``contract`` and Orbit's copy of the
    ``spec`` folder."""

    contract: Contract | None = None
    spec: SpecCopy | None = None


NO_HANDED = Handed()


def choose_mounts(
    kind: Workspace,
    commit: str,
    workspace_id: str,
    conversational_planner: MountsFor,
    handed: Handed = NO_HANDED,
) -> tuple[Mount, ...]:
    checkouts = _choose_checkouts(kind, commit, workspace_id)
    uploads = (
        (UploadsMount(workspace_id, UPLOADS_TARGET),)
        if conversational_planner == "conversational-planner"
        else ()
    )
    contract = handed.contract
    contracts = () if contract is None else (ContractMount(contract, CONTRACT_TARGET),)
    return (*checkouts, *uploads, *contracts, *choose_spec_mounts(kind, handed.spec))


def is_spec_mounted(kind: Workspace, role: str) -> bool:
    return _CHECKOUT_MODES.get(kind) == "writable" and role not in THROWAWAY_COPY_ROLES


def choose_spec_mounts(kind: Workspace, spec: SpecCopy | None) -> tuple[SpecMount, ...]:
    if spec is None or not is_spec_mounted(kind, spec.role):
        return ()
    files = select_carried_files(spec.folder, spec.files)
    base = find_base_files(spec.folder, spec.base, files)
    mount = SpecMount(spec.folder, files, spec.exclusion, base)
    return (mount,) if files or base else ()


def find_leftover_excludes(mounts: Sequence[Mount], configured: str | None) -> tuple[str, ...]:
    """The lines an earlier run's copy of the spec folder, ``configured`` or found, may have left
    under Orbit's header in the exclude file of the coder's checkout, kept between tasks, when
    ``mounts`` mount it; none for a run's own checkout, made afresh."""
    is_kept = any(isinstance(mount, CheckoutMount) and mount.target == CODER for mount in mounts)
    return build_spec_excludes(configured) if is_kept else ()


def is_following_coder(kind: Workspace, shape: RunShape) -> bool:
    """Whether a run's checkout of kind ``kind``, in a run of shape ``shape``, follows the
    coder's committed work, started at it and moved to it before each later turn: only a
    conversation's read-only ``checkout``, the planner's or another role's; a writable ``copy``
    keeps its own changes between turns, and a task run starts at the base."""
    return kind == "checkout" and shape == "conversation"


def word_stale_checkout(role: str, reason: str) -> str:
    return (
        f"The {role}'s files may be out of date: its checkout couldn't be brought up to the"
        f" latest commit, so this turn reads it as it was, and the next tries again. {reason}"
    )


def choose_review_checkout(workspace: Workspace) -> Workspace:
    return "copy" if workspace == "copy" else "snapshot"


def _choose_checkouts(kind: Workspace, commit: str, workspace_id: str) -> tuple[Mount, ...]:
    mode = _CHECKOUT_MODES.get(kind)
    if mode is None:
        return ()
    target = CODER if kind == "worktree" else kind
    return (CheckoutMount(workspace_id, commit, target, mode),)


@dataclass(frozen=True)
class MountPaths:
    """Where a run's mounts were made on the host, ``checkouts`` in the order of the checkout
    mounts."""

    checkouts: tuple[str, ...]
    mirror: str
    uploads: str | None
    workroom: str | None
    contract: str | None = None
    spec: str | None = None


@dataclass(frozen=True)
class MountPlace:
    workdir: str
    binds: tuple[BindMount, ...]


def place_mounts(mounts: Sequence[Mount], paths: MountPaths) -> MountPlace:
    workroom = (
        (BindMount(paths.workroom, NO_CHECKOUT_WORKDIR, "writable"),)
        if paths.workroom is not None
        else ()
    )
    checkouts = _bind_checkouts(mounts, paths.checkouts)
    mirror = (BindMount(paths.mirror, paths.mirror, "read-only"),) if checkouts else ()
    uploads = _bind_uploads(mounts, paths.uploads)
    contracts = bind_contract(mounts, paths.contract)
    specs = _bind_spec(mounts, paths)
    workdir = paths.checkouts[0] if paths.checkouts else NO_CHECKOUT_WORKDIR
    return MountPlace(workdir, (*workroom, *checkouts, *mirror, *uploads, *contracts, *specs))


def _bind_checkouts(mounts: Sequence[Mount], paths: Sequence[str]) -> tuple[BindMount, ...]:
    checkouts = [mount for mount in mounts if isinstance(mount, CheckoutMount)]
    return tuple(
        BindMount(path, path, mount.mode) for mount, path in zip(checkouts, paths, strict=True)
    )


def _bind_uploads(mounts: Sequence[Mount], folder: str | None) -> tuple[BindMount, ...]:
    if folder is None:
        return ()
    return tuple(
        BindMount(folder, mount.target, "read-only")
        for mount in mounts
        if isinstance(mount, UploadsMount)
    )


def bind_contract(mounts: Sequence[Mount], directory: str | None) -> tuple[BindMount, ...]:
    if directory is None:
        return ()
    return tuple(
        BindMount(directory, mount.target, "read-only")
        for mount in mounts
        if isinstance(mount, ContractMount)
    )


def _bind_spec(mounts: Sequence[Mount], paths: MountPaths) -> tuple[BindMount, ...]:
    if paths.spec is None or not paths.checkouts:
        return ()
    checkout = paths.checkouts[0]
    return tuple(
        BindMount(paths.spec, posixpath.join(checkout, mount.folder), "read-only")
        for mount in mounts
        if isinstance(mount, SpecMount)
    )


def find_contract_binds(binds: Sequence[BindMount]) -> tuple[BindMount, ...]:
    return tuple(bind for bind in binds if bind.target == CONTRACT_TARGET)


def find_spec_binds(binds: Sequence[BindMount]) -> tuple[BindMount, ...]:
    """The binds of Orbit's copy of the spec folder: each lies over a folder at the top of a
    checkout, a bind whose source is its target."""
    checkouts = frozenset(bind.target for bind in binds if bind.source == bind.target)
    return tuple(
        bind
        for bind in binds
        if bind.source != bind.target and posixpath.dirname(bind.target) in checkouts
    )


def find_check_binds(binds: Sequence[BindMount]) -> tuple[BindMount, ...]:
    return (*find_contract_binds(binds), *find_spec_binds(binds))


def find_handed_folders(binds: Sequence[BindMount]) -> tuple[str, ...]:
    return tuple(bind.target for bind in binds if bind.target in HANDED_TARGETS)


WORKROOM = "workroom"


def name_checkout(target: str, number: int) -> str:
    return f"{target}-{number}"


AGENT_IDENTITY = "orbit-agent"

AGENT_HOME = "/home/orbit-agent"

HOMES_DIRECTORY = "homes"

KIRO_DATABASE_DIRECTORY = ".local/share/kiro-cli"

KIRO_DATABASE_FILES = ("data.sqlite3", "data.sqlite3-wal", "data.sqlite3-shm")

KIRO_DATABASE = "kiro-cli-db"


@dataclass(frozen=True)
class StatePath:
    source: str
    target: str


SeedForm = Literal["file", "sqlite"]


@dataclass(frozen=True)
class StateSeed:
    source: str
    target: str
    form: SeedForm
    left_out_tables: tuple[str, ...] = ()


@dataclass(frozen=True)
class StateLayout:
    """The ``logins`` are bound from the runtime's state for every turn, the ``conversations``
    from a conversational role's own folder or the run's; ``directories`` are made in the
    runtime's state. The ``seeds`` are copied in order, ``login`` last, each ``"sqlite"`` seed
    without the rows of its ``left_out_tables``; while orbit's user lacks its source, nothing is
    copied."""

    directories: tuple[str, ...]
    placeholders: tuple[str, ...]
    logins: tuple[StatePath, ...]
    conversations: tuple[StatePath, ...]
    seeds: tuple[StateSeed, ...]
    login: str


STATE_LAYOUTS: Mapping[str, StateLayout] = {
    CLAUDE: StateLayout(
        directories=(),
        placeholders=(".credentials.json",),
        logins=(StatePath(".credentials.json", ".claude/.credentials.json"),),
        conversations=(StatePath("projects", ".claude/projects"),),
        seeds=(StateSeed(".claude/.credentials.json", ".credentials.json", "file"),),
        login=".credentials.json",
    ),
    KIRO: StateLayout(
        directories=(KIRO_DATABASE,),
        placeholders=tuple(f"{KIRO_DATABASE}/{name}" for name in KIRO_DATABASE_FILES),
        logins=tuple(
            StatePath(f"{KIRO_DATABASE}/{name}", f"{KIRO_DATABASE_DIRECTORY}/{name}")
            for name in KIRO_DATABASE_FILES
        ),
        conversations=(
            StatePath("sessions", ".kiro/sessions"),
            StatePath("session-index", ".kiro/session-index"),
        ),
        seeds=(
            StateSeed(
                f"{KIRO_DATABASE_DIRECTORY}/{KIRO_DATABASE_FILES[0]}",
                f"{KIRO_DATABASE}/{KIRO_DATABASE_FILES[0]}",
                "sqlite",
                left_out_tables=("history", "conversations", "conversations_v2"),
            ),
        ),
        login=f"{KIRO_DATABASE}/{KIRO_DATABASE_FILES[0]}",
    ),
}

NO_STATE = StateLayout((), (), (), (), (), "")

CONVERSATIONS_DIRECTORY = "conversations"

RUNS_DIRECTORY = "runs"

RUN_HOLDS_DIRECTORY = "run-holds"

RunHolding = Literal["held", "free"]

ConversationKeeping = Literal["kept", "run"]


def find_state_layout(runtime: str) -> StateLayout:
    return STATE_LAYOUTS.get(runtime, NO_STATE)


def find_identity_root(state_dir: str, identity: str) -> str:
    return posixpath.join(state_dir, HOMES_DIRECTORY, identity)


def find_workspace_conversations(identity_root: str, workspace_id: str) -> str:
    return posixpath.join(identity_root, CONVERSATIONS_DIRECTORY, workspace_id)


def find_conversation_root(identity_root: str, workspace_id: str, role: str, runtime: str) -> str:
    return posixpath.join(find_workspace_conversations(identity_root, workspace_id), role, runtime)


@dataclass(frozen=True)
class RunKey:
    orbit_id: str
    workspace_id: str
    run_id: str


def is_run_key_valid(run: RunKey) -> bool:
    return all(is_path_segment(each) for each in (run.orbit_id, run.workspace_id, run.run_id))


def find_runs(identity_root: str) -> str:
    return posixpath.join(identity_root, RUNS_DIRECTORY)


def find_run_conversations(identity_root: str, orbit_id: str) -> str:
    return posixpath.join(find_runs(identity_root), orbit_id)


def find_run_holds(identity_root: str) -> str:
    return posixpath.join(identity_root, RUN_HOLDS_DIRECTORY)


def find_run_hold(identity_root: str, orbit_id: str) -> str:
    return posixpath.join(find_run_holds(identity_root), orbit_id)


def is_reclaimable_orbit(orbit_id: str) -> bool:
    return is_path_segment(orbit_id) and is_orbit_of("chat", orbit_id)


def choose_dead_orbits(holdings: Mapping[str, RunHolding]) -> tuple[str, ...]:
    return tuple(
        sorted(
            orbit_id
            for orbit_id, holding in holdings.items()
            if holding == "free" and is_reclaimable_orbit(orbit_id)
        )
    )


def find_run_folder(identity_root: str, run: RunKey) -> str:
    return posixpath.join(
        find_run_conversations(identity_root, run.orbit_id), run.workspace_id, run.run_id
    )


def find_run_conversation_root(identity_root: str, run: RunKey, runtime: str) -> str:
    return posixpath.join(find_run_folder(identity_root, run), runtime)


def find_conversation_keeping(role: Role) -> ConversationKeeping:
    return "kept" if role.conversation else "run"


def choose_state_binds(
    identity_root: str, runtime: str, container_home: str
) -> tuple[BindMount, ...]:
    state = posixpath.join(identity_root, runtime)
    return _bind_paths(state, find_state_layout(runtime).logins, container_home)


def choose_conversation_binds(
    conversation_root: str, runtime: str, container_home: str
) -> tuple[BindMount, ...]:
    return _bind_paths(conversation_root, find_state_layout(runtime).conversations, container_home)


def choose_turn_binds(
    place_binds: Sequence[BindMount],
    identity_root: str,
    runtime: str,
    conversation_root: str,
) -> tuple[BindMount, ...]:
    logins = choose_state_binds(identity_root, runtime, AGENT_HOME)
    conversations = choose_conversation_binds(conversation_root, runtime, AGENT_HOME)
    return (*place_binds, *logins, *conversations)


def _bind_paths(
    root: str, paths: Sequence[StatePath], container_home: str
) -> tuple[BindMount, ...]:
    return tuple(
        BindMount(
            posixpath.join(root, path.source),
            posixpath.join(container_home, path.target),
            "writable",
        )
        for path in paths
    )
