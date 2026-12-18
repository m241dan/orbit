"""What a run's container mounts, before anything is made for it: checkouts of the workspace's
mirror, an identity's runtime state, the planner's uploads, chosen from its role's workspace,
and a paired task's contract; and, once they're made, the binds and working directory they give
the container; and how an identity's runtime state is laid out, seeded and bound."""

import posixpath
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from orbit.agent.domain.containers import BindMount, MountMode
from orbit.agent.domain.pairs import Contract
from orbit.agent.domain.roles import Workspace
from orbit.agent.domain.runtimes import CLAUDE, KIRO

UPLOADS_TARGET = "/work/.orbit-uploads"
"""Where the planner's container mounts the repository's uploads folder."""

CONTRACT_TARGET = "/work/.orbit-contract"
"""Where a paired task's containers mount its pair's contract's files."""

NO_CHECKOUT_WORKDIR = "/work"
"""The working directory, inside the container, of a run that mounts no checkout."""

CODER = "coder"
"""The target of the coder's own checkout, kept between tasks; every other checkout is a run's
own, made for it and dropped after it."""

MountsFor = Literal["conversational-planner", "other-run"]
"""Whose run the mounts are for: the planner's conversation, which also reads the uploads, or
any other."""

_CHECKOUT_MODES: Mapping[Workspace, MountMode] = {
    "worktree": "writable",
    "snapshot": "read-only",
    "copy": "writable",
    "checkout": "read-only",
}
"""How each kind of workspace with a checkout mounts it; ``none`` has none."""


@dataclass(frozen=True)
class CheckoutMount:
    """A checkout of the workspace ``workspace_id``'s mirror at ``commit``, mounted as ``mode``
    says: the coder's own when ``target`` is :data:`CODER`, else a run's own, named for
    ``target``, the workspace kind it's made for."""

    workspace_id: str
    commit: str
    target: str
    mode: MountMode


@dataclass(frozen=True)
class RuntimeStateMount:
    """The state the runtime ``runtime`` keeps for the identity ``identity``."""

    identity: str
    runtime: str


@dataclass(frozen=True)
class UploadsMount:
    """The workspace ``workspace_id``'s uploads folder, mounted read-only at ``target``."""

    workspace_id: str
    target: str


@dataclass(frozen=True)
class ContractMount:
    """The files of ``contract``, the version a paired task works to, mounted read-only at
    ``target``."""

    contract: Contract
    target: str


Mount = CheckoutMount | RuntimeStateMount | UploadsMount | ContractMount
"""Something a run's container mounts."""


def choose_mounts(
    kind: Workspace,
    commit: str,
    workspace_id: str,
    conversational_planner: MountsFor,
    contract: Contract | None = None,
) -> tuple[Mount, ...]:
    """The mounts of a run whose role works in ``kind``, in the workspace ``workspace_id`` at
    ``commit``: the coder's checkout writable for ``worktree``; a checkout at ``commit``
    read-only for ``snapshot`` and ``checkout``, and writable, thrown away after the run, for
    ``copy``; none for ``none``. The planner's conversation also gets the uploads folder at
    :data:`UPLOADS_TARGET`, and a paired task's run its ``contract``'s files at
    :data:`CONTRACT_TARGET`."""
    checkouts = _choose_checkouts(kind, commit, workspace_id)
    uploads = (
        (UploadsMount(workspace_id, UPLOADS_TARGET),)
        if conversational_planner == "conversational-planner"
        else ()
    )
    contracts = () if contract is None else (ContractMount(contract, CONTRACT_TARGET),)
    return (*checkouts, *uploads, *contracts)


def _choose_checkouts(kind: Workspace, commit: str, workspace_id: str) -> tuple[Mount, ...]:
    """The checkout a run whose role works in ``kind`` mounts, as :func:`choose_mounts` says."""
    mode = _CHECKOUT_MODES.get(kind)
    if mode is None:
        return ()
    target = CODER if kind == "worktree" else kind
    return (CheckoutMount(workspace_id, commit, target, mode),)


@dataclass(frozen=True)
class MountPaths:
    """Where a run's mounts were made on the host: ``checkouts``, the path of each checkout
    mount's checkout, in the mounts' order; ``mirror``, the workspace's mirror; ``uploads``,
    the uploads folder, or none when it isn't found; ``workroom``, the temporary directory
    made for a run with no checkout, or none for a run with one; and ``contract``, the
    directory of its contract's files, or none for a run with no contract mount."""

    checkouts: tuple[str, ...]
    mirror: str
    uploads: str | None
    workroom: str | None
    contract: str | None = None


@dataclass(frozen=True)
class MountPlace:
    """Where a run works in its container: in ``workdir``, with ``binds`` mounted."""

    workdir: str
    binds: tuple[BindMount, ...]


def place_mounts(mounts: Sequence[Mount], paths: MountPaths) -> MountPlace:
    """The place a run with ``mounts``, made at ``paths``, works in its container: its
    temporary directory bound writable at :data:`NO_CHECKOUT_WORKDIR` when it has one, each
    checkout bound at its own path in its mount's mode, the mirror read-only beside them when
    there's one, as their alternates need it, and the uploads folder read-only at each uploads
    mount's target when it's found, after the temporary directory it's nested in, and the
    contract's directory read-only at each contract mount's target when it's made. It works in
    its first checkout, or in :data:`NO_CHECKOUT_WORKDIR` without one."""
    workroom = (
        (BindMount(paths.workroom, NO_CHECKOUT_WORKDIR, "writable"),)
        if paths.workroom is not None
        else ()
    )
    checkouts = _bind_checkouts(mounts, paths.checkouts)
    mirror = (BindMount(paths.mirror, paths.mirror, "read-only"),) if checkouts else ()
    uploads = _bind_uploads(mounts, paths.uploads)
    contracts = bind_contract(mounts, paths.contract)
    workdir = paths.checkouts[0] if paths.checkouts else NO_CHECKOUT_WORKDIR
    return MountPlace(workdir, (*workroom, *checkouts, *mirror, *uploads, *contracts))


def _bind_checkouts(mounts: Sequence[Mount], paths: Sequence[str]) -> tuple[BindMount, ...]:
    """The binds of the checkouts ``mounts`` name, made at ``paths``, each at its own path in
    its mount's mode."""
    checkouts = [mount for mount in mounts if isinstance(mount, CheckoutMount)]
    return tuple(
        BindMount(path, path, mount.mode) for mount, path in zip(checkouts, paths, strict=True)
    )


def _bind_uploads(mounts: Sequence[Mount], folder: str | None) -> tuple[BindMount, ...]:
    """The binds of the uploads ``folder``, read-only at each uploads mount's target in
    ``mounts``; none when it isn't found."""
    if folder is None:
        return ()
    return tuple(
        BindMount(folder, mount.target, "read-only")
        for mount in mounts
        if isinstance(mount, UploadsMount)
    )


def bind_contract(mounts: Sequence[Mount], directory: str | None) -> tuple[BindMount, ...]:
    """The binds of the contract's ``directory``, read-only at each contract mount's target in
    ``mounts``; none when it isn't made."""
    if directory is None:
        return ()
    return tuple(
        BindMount(directory, mount.target, "read-only")
        for mount in mounts
        if isinstance(mount, ContractMount)
    )


def find_contract_binds(binds: Sequence[BindMount]) -> tuple[BindMount, ...]:
    """Those of a run's ``binds`` mounting its contract, at :data:`CONTRACT_TARGET`, which its
    step containers mount too."""
    return tuple(bind for bind in binds if bind.target == CONTRACT_TARGET)


WORKROOM = "workroom"
"""What a run with no checkout's workroom, the empty directory among the checkouts it works in,
is named for, as :func:`name_checkout` numbers it: ``workroom-3``."""


def name_checkout(target: str, number: int) -> str:
    """The name of a run's own checkout for ``target``, the ``number``th run's: ``snapshot-3``."""
    return f"{target}-{number}"


AGENT_IDENTITY = "orbit-agent"
"""The identity every agent's container runs as, for now."""

AGENT_HOME = "/home/orbit-agent"
"""The home of the user an agent's container runs as: its ``HOME``, where its runtime's state is
bound and its home files are written."""

HOMES_DIRECTORY = "homes"
"""The directory of orbit's state directory that holds each identity's runtime state."""

KIRO_DATABASE_DIRECTORY = ".local/share/kiro-cli"
"""Where in a home Kiro keeps its database, beside a ``node`` and packages it runs, so the
directory is never bound whole."""

KIRO_DATABASE_FILES = ("data.sqlite3", "data.sqlite3-wal", "data.sqlite3-shm")
"""Kiro's database, its login and state, with the write-ahead log and shared memory SQLite
keeps beside it."""

KIRO_DATABASE = "kiro-cli-db"
"""The directory of Kiro's state holding its database files."""


@dataclass(frozen=True)
class StatePath:
    """The file or directory ``source``, relative to an identity's runtime state, bound at
    ``target``, relative to the container user's home."""

    source: str
    target: str


SeedForm = Literal["file", "sqlite"]
"""How a seed is copied: as a ``file``, byte for byte, or as an ``sqlite`` database, from one
moment of it and its write-ahead log, into the target alone."""


@dataclass(frozen=True)
class StateSeed:
    """The file ``source``, relative to orbit's own user's home, copied as ``form`` says to
    ``target``, relative to an identity's runtime state."""

    source: str
    target: str
    form: SeedForm


@dataclass(frozen=True)
class StateLayout:
    """What a runtime keeps for an identity: the ``directories`` and the ``placeholders``, empty
    files, made so their binds have a source, the login's among them; the ``binds`` into the
    container's home; the ``seeds`` copied from orbit's own user's home, in order, until the
    state is seeded; and the ``login`` file, the last seed: while orbit's user hasn't its
    source, nothing is copied."""

    directories: tuple[str, ...]
    placeholders: tuple[str, ...]
    binds: tuple[StatePath, ...]
    seeds: tuple[StateSeed, ...]
    login: str


STATE_LAYOUTS: Mapping[str, StateLayout] = {
    CLAUDE: StateLayout(
        directories=("projects",),
        placeholders=(".credentials.json",),
        binds=(
            StatePath(".credentials.json", ".claude/.credentials.json"),
            StatePath("projects", ".claude/projects"),
        ),
        seeds=(StateSeed(".claude/.credentials.json", ".credentials.json", "file"),),
        login=".credentials.json",
    ),
    # Kiro reads its database from KIRO_DATABASE_DIRECTORY alone, so each file is bound there.
    # The database is copied whole from one moment, its log folded in, so it's the only seed.
    KIRO: StateLayout(
        directories=(KIRO_DATABASE, "sessions", "session-index"),
        placeholders=tuple(f"{KIRO_DATABASE}/{name}" for name in KIRO_DATABASE_FILES),
        binds=(
            *(
                StatePath(f"{KIRO_DATABASE}/{name}", f"{KIRO_DATABASE_DIRECTORY}/{name}")
                for name in KIRO_DATABASE_FILES
            ),
            StatePath("sessions", ".kiro/sessions"),
            StatePath("session-index", ".kiro/session-index"),
        ),
        seeds=(
            StateSeed(
                f"{KIRO_DATABASE_DIRECTORY}/{KIRO_DATABASE_FILES[0]}",
                f"{KIRO_DATABASE}/{KIRO_DATABASE_FILES[0]}",
                "sqlite",
            ),
        ),
        login=f"{KIRO_DATABASE}/{KIRO_DATABASE_FILES[0]}",
    ),
}
"""What each runtime keeps for an identity: Claude Code its login and conversations, Kiro its
database and sessions; nothing else of the home, which is written fresh each turn."""

NO_STATE = StateLayout((), (), (), (), "")
"""The layout of a runtime orbit keeps nothing for."""


def find_state_layout(runtime: str) -> StateLayout:
    """The layout of what ``runtime`` keeps for an identity; :data:`NO_STATE` for one orbit
    doesn't know."""
    return STATE_LAYOUTS.get(runtime, NO_STATE)


def find_identity_root(state_dir: str, identity: str) -> str:
    """Where ``identity``'s runtime state lives in orbit's state directory ``state_dir``:
    ``<state>/homes/<identity>``."""
    return posixpath.join(state_dir, HOMES_DIRECTORY, identity)


def choose_state_binds(
    identity_root: str, runtime: str, container_home: str
) -> tuple[BindMount, ...]:
    """The writable binds of what ``runtime`` keeps under ``identity_root``, each from
    ``<root>/<runtime>/`` to its place under ``container_home``: for Claude Code its login and
    ``projects``; for Kiro its three database files, one by one, and its sessions; none for a
    runtime orbit doesn't know."""
    state = posixpath.join(identity_root, runtime)
    return tuple(
        BindMount(
            posixpath.join(state, path.source),
            posixpath.join(container_home, path.target),
            "writable",
        )
        for path in find_state_layout(runtime).binds
    )
