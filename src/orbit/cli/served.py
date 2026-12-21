"""The workspaces ``orbit serve`` serves: those added with ``--add``, by their paths or cloned
from their URLs, and those flagged served by an earlier run, each opened with its lock held
while it's served."""

import asyncio
from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, replace
from pathlib import Path

import typer

from orbit.agent.api import (
    Browsing,
    CloneFailed,
    Cloner,
    Configuring,
    ControlPlane,
    HabitatRuntime,
    LockHold,
    PlaneParts,
    ServedWorkspace,
    ServedWorkspaces,
    SqliteStore,
    WorkspaceHost,
    WorkspaceUnavailable,
    read_available_memory,
)
from orbit.agent.domain.containers import name_orbit
from orbit.cli.backend import (
    Backend,
    UserConfig,
    build_habitat_runtime,
    build_maker,
    build_usage_source,
    check_runner,
    choose_habitat_parts,
    load_user_config,
    open_store,
)
from orbit.cli.errors import exit_on


def _workspaces(
    # #lizard forgives(parameter_count): Entry wires the workspaces from each of these.
    stack: ExitStack,
    flags: Backend,
    store: SqliteStore,
    user: UserConfig,
    runtime: HabitatRuntime,
    clone_dir: Path,
) -> ServedWorkspaces:
    """The workspaces ``orbit serve`` serves from the ``store``, each configured over the
    ``user`` config, with its host made as ``flags`` ask, its processes starting in
    ``runtime``'s containers, keeping its sessions as the ``user``
    config says, and its lock held until it's removed or ``stack`` closes, those added by URL
    cloned into ``clone_dir`` and, unless they're kept, removed when ``stack`` closes, and
    those purged removed from the habitat runtime too."""
    make = build_maker(flags, user, runtime, pick_session=False)
    configuring = Configuring(user.directory, worktree=True, runtime=flags.runtime)
    cloner = Cloner(clone_dir)
    source = ServedWorkspaces(store, make, cloner, configuring=configuring, runtime=runtime)
    stack.callback(source.drop_clones)
    stack.callback(source.let_go)
    return source


type Added = Path | str
"""A workspace added with ``--add``: the directory it's at, or the URL it's cloned from."""


@dataclass(frozen=True)
class _Serving:
    """What ``orbit serve`` serves: what ``build``s its control plane, letting frontends browse
    as it's given, the ``workspaces`` it starts serving, and what's ``served`` as frontends add
    and remove workspaces."""

    build: Callable[[Browsing], ControlPlane]
    workspaces: tuple[ServedWorkspace, ...]
    served: ServedWorkspaces


@contextmanager
def serve_workspaces(
    flags: Backend, added: Sequence[Added], state: Path, user_config: Path, clone_dir: Path
) -> Iterator[_Serving]:
    """Run the block serving the ``added`` workspaces, those added by URL cloned first into
    ``clone_dir`` and marked managed, flagged as served in the store in ``state`` once every one
    is found to be servable, and those flagged before, with the backend ``flags`` ask for and
    the user config in ``user_config``, holding each one's workspace lock if no other orbit
    does, its run containers labelled with the id of the orbit keeping its state in ``state``,
    which removes those its previous run left as it starts; yields what's served, then lets the
    locks go and closes the store. A workspace
    flagged before whose directory is gone, or that can't be served, is skipped, with a
    warning.

    Exits with status 2 if the store can't be opened or the workspaces flagged before can't be
    read, a clone fails, or an ``added`` workspace can't be registered, locked, opened or
    flagged, git has no identity for its repository with the coder committing there, or its
    configuration is invalid, leaving each flagged as it was and removing the clones it made;
    and with status 1, before any of that, if no runner answers, as :func:`check_runner` says.
    """
    orbit_id = name_orbit("serve", str(state))
    user = load_user_config(user_config)
    runtime = build_habitat_runtime(user.habitats)
    check_runner(runtime, user.habitats)
    usage_source = build_usage_source(flags)
    with ExitStack() as stack:
        store = open_store(state)
        stack.callback(lambda: asyncio.run(store.close()))
        source = _workspaces(
            stack, replace(flags, orbit_id=orbit_id), store, user, runtime, clone_dir
        )
        # Those added are served first, so restoring flags them and doesn't serve them twice.
        served = [_added(source, root) for root in dict.fromkeys(added)] + _restore_earlier(source)
        workspaces = tuple(workspace for workspace, _ in served)
        makers = [make for _, make in served]

        def build(browsing: Browsing) -> ControlPlane:
            hosts = [make() for make in makers]
            habitat = choose_habitat_parts(runtime, user, LockHold.HELD)
            parts = PlaneParts(
                mark=store,
                ledger=store,
                batches=store,
                pairs=store,
                free_memory=read_available_memory,
                container_capacity=habitat.container_capacity,
                prune_containers=habitat.prune_containers,
                configure_registries=habitat.configure_registries,
                orbit_id=orbit_id,
                telemetry=flags.telemetry,
                gauges=flags.gauges,
            )
            return ControlPlane(hosts, usage_source, source, browsing, parts)

        source.keep_clones()
        yield _Serving(build, workspaces, source)


def _added(
    source: ServedWorkspaces, added: Added
) -> tuple[ServedWorkspace, Callable[[], WorkspaceHost]]:
    """The workspace ``added`` with ``--add``, at its directory or cloned from its URL by
    ``source`` and marked managed, served by ``source``, not yet flagged served.

    Exits with status 2 if the clone fails or it can't be served.
    """
    if isinstance(added, Path):
        root, managed = added, False
    else:
        root, managed = _cloned(source, added), True
    with exit_on(WorkspaceUnavailable):
        return source.served(root, managed=managed)


def _cloned(source: ServedWorkspaces, url: str) -> Path:
    """The directory ``source`` cloned the repository at ``url`` into, saying so.

    Exits with status 2, with git's message, if the clone fails.
    """
    typer.echo(f"Cloning {url}…")
    with exit_on(CloneFailed):
        root = Path(source.cloned(url))
    typer.echo(f"Cloned {url} into {root}.")
    return root


def _restore_earlier(
    source: ServedWorkspaces,
) -> list[tuple[ServedWorkspace, Callable[[], WorkspaceHost]]]:
    """The workspaces flagged as served by an earlier run that ``source`` doesn't serve yet,
    served by it once it has flagged those it serves, but for those that are gone or can't be
    served, warning of each.

    Exits with status 2 if the store fails as the flags are read or set.
    """
    with exit_on(WorkspaceUnavailable):
        restored = source.flag_and_restore()
    for warning in restored.warnings:
        typer.echo(f"Warning: {warning}", err=True)
    return list(restored.served)
