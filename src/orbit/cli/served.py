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
    name_orbit,
    read_available_memory,
)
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
    make = build_maker(flags, user, runtime, pick_session=False)
    configuring = Configuring(user.directory, worktree=True, runtime=flags.runtime)
    cloner = Cloner(clone_dir)
    source = ServedWorkspaces(store, make, cloner, configuring=configuring, runtime=runtime)
    stack.callback(source.drop_clones)
    stack.callback(source.let_go)
    return source


type Added = Path | str


@dataclass(frozen=True)
class _Serving:
    build: Callable[[Browsing], ControlPlane]
    workspaces: tuple[ServedWorkspace, ...]
    served: ServedWorkspaces


@contextmanager
def serve_workspaces(
    flags: Backend, added: Sequence[Added], state: Path, user_config: Path, clone_dir: Path
) -> Iterator[_Serving]:
    """Run the block serving the ``added`` workspaces and those flagged before, holding each one's
    workspace lock if no other orbit does; yields what's served, then lets the locks go and closes
    the store. Exits with status 2 if an ``added`` workspace can't be cloned, registered, locked,
    opened or flagged, leaving each flagged as it was and removing the clones it made, and first
    with status 1 if no runner answers."""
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
    if isinstance(added, Path):
        root, managed = added, False
    else:
        root, managed = _cloned(source, added), True
    with exit_on(WorkspaceUnavailable):
        return source.served(root, managed=managed)


def _cloned(source: ServedWorkspaces, url: str) -> Path:
    typer.echo(f"Cloning {url}…")
    with exit_on(CloneFailed):
        root = Path(source.cloned(url))
    typer.echo(f"Cloned {url} into {root}.")
    return root


def _restore_earlier(
    source: ServedWorkspaces,
) -> list[tuple[ServedWorkspace, Callable[[], WorkspaceHost]]]:
    with exit_on(WorkspaceUnavailable):
        restored = source.flag_and_restore()
    for warning in restored.warnings:
        typer.echo(f"Warning: {warning}", err=True)
    return list(restored.served)
