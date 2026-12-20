"""Wiring the backend's external adapters into its ports, building the hosts chat and serve
share."""

import asyncio
import secrets
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Protocol

import typer

from orbit.agent import (
    CONTRACTS_DIR,
    AddressingRuntime,
    Agents,
    BootstrapSlices,
    CheckoutCoderTree,
    ConfigError,
    Configuring,
    ContainerSpawner,
    ContractFiles,
    ControlPlane,
    CredentialsFile,
    DirectoryCopies,
    EnvironmentCredentials,
    FileUploads,
    GatewayLink,
    GatewayPolicy,
    GitCheckouts,
    GitCoderTree,
    GitMirror,
    HabitatCheckouts,
    HabitatParts,
    HabitatRuntime,
    HabitatSettings,
    HostMaker,
    HostParts,
    HttpConnector,
    HttpxPageFetcher,
    IdentityHomes,
    ImageSettings,
    LayeredCredentials,
    LocalZone,
    LockHold,
    McpHost,
    McpProxying,
    OpenedStore,
    OpenedWorkspace,
    Opening,
    OrbitConfig,
    PageFetching,
    PlaneParts,
    PypdfReader,
    RefusalReports,
    Role,
    RunAddresses,
    RunMounts,
    RunnerClient,
    RuntimeFailed,
    ScheduleClock,
    ServedWorkspace,
    Spawner,
    SqliteStore,
    StdioConnector,
    StorageSettings,
    StoreError,
    SystemTempDirs,
    TransportConnector,
    TreeCopies,
    TurnContainers,
    UsageApi,
    Verification,
    WorkspaceHost,
    WorkspaceLock,
    WorkspaceOwner,
    WorkspaceUnavailable,
    build_habitat_parts,
    build_refusal_reports,
    build_registry_plan,
    build_step_runner,
    copies_folder,
    file_names,
    find_mcp_folder,
    find_remote_host,
    find_runner_socket,
    in_git_work_tree,
    list_changed_paths,
    list_runtime_names,
    make_container_scanner,
    make_uploads,
    open_workspace,
    read_checks,
    read_config,
    read_habitats,
    read_images,
    read_machine,
    read_origin_url,
    read_planner_depths,
    read_storage,
    top_level,
    word_no_runner,
    write_workspace_tree,
)
from orbit.agent.domain.containers import UNNAMED_ORBIT, name_orbit
from orbit.cli.errors import exit_on, read_configured
from orbit.cli.runtimes import build_runtimes
from orbit.protocol import PLANNER, PlannerDepth, Settings, WorkspaceLevel
from orbit.telemetry import AgentCollector
from orbit.tracing import Gauges, NoGauges, NoTelemetry, Telemetry

_NO_TELEMETRY = NoTelemetry()
_NO_GAUGES = NoGauges()
_NO_COLLECTOR = AgentCollector()
_LOCAL_SCHEDULES = ScheduleClock(zone=LocalZone())
"""How the schedules tell the time: the machine's, in its local time zone."""


def resolve_workspace(path: Path) -> Path:
    """The project directory at ``path``: its git work tree's top level, if it's in one.

    Exits with status 2 if ``path`` doesn't exist or isn't a directory.
    """
    resolved = path.expanduser().resolve()
    if not resolved.exists():
        typer.echo(f"Workspace {resolved} doesn't exist.", err=True)
        raise typer.Exit(2)
    if not resolved.is_dir():
        typer.echo(f"Workspace {resolved} isn't a directory.", err=True)
        raise typer.Exit(2)
    return top_level(resolved)


@dataclass(frozen=True)
class Backend:
    """What the backend flags ask for: the planner's ``model``, new tasks' workspace level
    (``tools``) and ``web`` access, each if given, and whether to ``review`` landed work and show
    the ``usage`` limits; a ``new`` session, perhaps with a ``name``; the ``runtime``, if any, of
    every role that doesn't name its own; the ``owner`` of the repository, if another orbit owns it,
    making this one read-only, with the workspace ``lock`` it tries until it's free; the
    ``telemetry`` its work is traced with, the ``gauges`` its control plane reports live values
    through, the ``collector`` its agents send their own telemetry to, and the ``orbit_id`` its run
    containers are labelled with."""

    model: str | None
    tools: WorkspaceLevel | None
    web: bool | None
    review: bool
    usage: bool
    new: bool
    name: str | None
    runtime: str | None = None
    owner: WorkspaceOwner | None = None
    lock: WorkspaceLock | None = None
    telemetry: Telemetry = _NO_TELEMETRY
    gauges: Gauges = _NO_GAUGES
    collector: AgentCollector = _NO_COLLECTOR
    orbit_id: str = UNNAMED_ORBIT

    @property
    def fresh(self) -> bool:
        """Whether a new session was asked for."""
        return self.new or self.name is not None


@dataclass(frozen=True)
class Directories:
    """Where a backend works: the workspace at ``root``, with the store in ``state`` and the
    user config in ``user_config``."""

    root: Path
    state: Path
    user_config: Path


_DEFAULT_HABITATS = HabitatSettings()
_DEFAULT_IMAGES = ImageSettings()
"""The habitat and image settings of a user config that sets none."""

RUNNER_WAIT = 10
"""Seconds orbit waits, at most, for the runner to answer as it starts."""


@dataclass(frozen=True)
class UserConfig:
    """The user config in ``directory``, with the ``storage``, ``habitats`` and ``images``
    settings it set at startup; the role fields it sets are read again as each workspace is
    configured."""

    directory: Path
    storage: StorageSettings
    habitats: HabitatSettings = _DEFAULT_HABITATS
    images: ImageSettings = _DEFAULT_IMAGES


@dataclass(frozen=True)
class _InProcess:
    """A backend set up in this process: what ``build``s its control plane, its ``store``, the
    id of the workspace it serves, and the workspace ``lock``, with the repository's ``owner``
    if another orbit owns it."""

    build: Callable[[], ControlPlane]
    store: SqliteStore
    workspace_id: str
    lock: WorkspaceLock
    owner: WorkspaceOwner | None


class _MakeBackend(Protocol):
    """What sets up the backend a chat asks for, as :func:`open_backend` does."""

    def __call__(
        self, flags: Backend, directories: Directories, *, pick_session: bool
    ) -> _InProcess: ...


@contextmanager
def run_in_process(
    flags: Backend, directories: Directories, *, pick_session: bool, make: _MakeBackend
) -> Iterator[_InProcess]:
    """Run the block with the backend ``flags`` ask for, set up by ``make`` in ``directories``,
    holding the workspace lock if no other orbit does, and listing the saved sessions to pick
    from if ``pick_session``; yields the backend set up, then closes its store and lets the lock
    go.

    Exits with status 2 if the workspace can't be opened.
    """
    # Every adapter is given the workspace's root, as under orbit serve, which serves several
    # from one process, so the current directory is left as it is.
    backend = make(flags, directories, pick_session=pick_session)
    try:
        yield backend
    finally:  # Whatever ran the session has closed it, so nothing uses the store any more.
        try:
            asyncio.run(backend.store.close())
        finally:
            backend.lock.close()


def open_backend(flags: Backend, directories: Directories, *, pick_session: bool) -> _InProcess:
    """The backend ``flags`` ask for over the workspace in ``directories``, opened as
    :func:`open_workspace` opens it, without checking git's identity, as only ``orbit serve``
    does, nor flagging it served, listing the saved sessions to pick from if ``pick_session``;
    its run containers are labelled as a chat's of its state directory and workspace lock, as
    :func:`name_chat` names it, within a token of this backend's own if another orbit holds the
    lock, so no ``orbit serve``, chat of another workspace nor later holder of the lock removes
    them as it starts, and, holding the lock, it removes those a previous chat holding it left
    as it starts.

    Exits with status 2 if a configuration is invalid or the workspace can't be opened, and with
    status 1 if no runner answers, as :func:`check_runner` says.
    """
    user = load_user_config(directories.user_config)
    runtime = build_habitat_runtime(user.habitats)
    check_runner(runtime, user.habitats)
    usage_source = build_usage_source(flags)
    # A chat reading a workspace another orbit holds takes a token of its own, so the lock's
    # next holder, pruning the holder's id as it starts, never removes this chat's runs.
    reader = secrets.token_hex(8)

    def name(workspace: ServedWorkspace) -> str:
        return name_chat(directories.state, workspace.lock, _find_reader(workspace, reader))

    make = build_maker(flags, user, runtime, pick_session=pick_session, name=name)
    store = open_store(directories.state)
    configuring = Configuring(user.directory, worktree=False, runtime=flags.runtime)
    try:
        opened = _opened(store, directories.root, make, configuring)
    except BaseException:
        asyncio.run(store.close())
        raise
    served = opened.served
    habitat = choose_habitat_parts(runtime, user, find_hold(served))
    parts = _build_chat_parts(flags, store, habitat, name(served))
    return _InProcess(
        lambda: ControlPlane([opened.make()], usage_source, parts=parts),
        store,
        opened.workspace_id,
        served.lock,
        served.owner,
    )


def name_chat(state: Path, lock: WorkspaceLock, reader: str | None = None) -> str:
    """The id of the chat keeping its state in ``state`` that holds ``lock``, or, reading the
    workspace while another orbit holds it, of the chat with the token ``reader``: only one
    live chat holds a workspace's lock, and each reader's token is its own, so no other chat's
    runs carry it."""
    scope = str(lock.path) if reader is None else f"{lock.path}\0{reader}"
    return name_orbit("chat", str(state), scope)


def _find_reader(workspace: ServedWorkspace, reader: str) -> str | None:
    """The token ``reader`` if another orbit holds ``workspace``'s lock, or else None."""
    return None if workspace.owner is None else reader


def find_hold(workspace: ServedWorkspace) -> LockHold:
    """Whether this orbit holds ``workspace``'s lock or reads it while another orbit does."""
    return LockHold.READ if workspace.owner is not None else LockHold.HELD


def _build_chat_parts(
    flags: Backend, store: SqliteStore, habitat: HabitatParts, orbit_id: str
) -> PlaneParts:
    """The parts of the control plane of a chat over ``store``, with its ``habitat`` parts, as
    ``flags`` ask, its runs labelled ``orbit_id``."""
    return PlaneParts(
        ledger=store,
        pairs=store,
        container_capacity=habitat.container_capacity,
        prune_containers=habitat.prune_containers,
        configure_registries=habitat.configure_registries,
        orbit_id=orbit_id,
        telemetry=flags.telemetry,
        gauges=flags.gauges,
    )


def _opened(
    store: SqliteStore, root: Path, make: HostMaker, configuring: Configuring
) -> OpenedWorkspace:
    """The workspace at ``root`` opened over ``store`` for a chat, configured as
    ``configuring`` says, its host made by ``make``.

    Exits with status 2 if it can't be opened, as when a runtime its roles run on isn't on
    PATH.
    """
    with exit_on(WorkspaceUnavailable):
        opening = Opening(configuring, flag=False)
        return asyncio.run(open_workspace(store, root, make, opening))


def build_maker(
    flags: Backend,
    user: UserConfig,
    runtime: HabitatRuntime,
    *,
    pick_session: bool,
    name: Callable[[ServedWorkspace], str] | None = None,
) -> HostMaker:
    """What gives, for a served workspace and its configuration, what builds its host as
    ``flags`` ask, with the ``user`` config, its processes starting in ``runtime``'s containers,
    and the planner's depths orbit ships, listing the
    saved sessions to pick from if ``pick_session``, its run containers labelled with the id
    ``name`` gives for the workspace, if given, or else with ``flags``'.

    Exits with status 2 if a depth's file can't be read.
    """
    depths = read_configured(read_planner_depths)

    def make(
        workspace: ServedWorkspace, config: OrbitConfig
    ) -> Callable[[OpenedStore], WorkspaceHost]:
        orbit_id = flags.orbit_id if name is None else name(workspace)
        backend = replace(flags, owner=workspace.owner, lock=workspace.lock, orbit_id=orbit_id)
        return _host_maker(
            backend, workspace.root, config, user, runtime, depths, pick_session=pick_session
        )

    return make


def _host_maker(
    # #lizard forgives(parameter_count): Entry wires a host from each of these, read apart.
    backend: Backend,
    root: Path,
    config: OrbitConfig,
    user: UserConfig,
    habitat_runtime: HabitatRuntime,
    depths: Mapping[PlannerDepth, str],
    *,
    pick_session: bool,
) -> Callable[[OpenedStore], WorkspaceHost]:
    """What builds the host of the workspace at ``root``, configured as ``config`` says, its
    notices among its startup notes, over its view of the store, as ``backend`` asks, keeping
    its sessions as the ``user`` config's storage settings say, its coder working in a mirror
    checkout in a git repository and its habitat detected, and reading its planner's role again
    over it, telling the planner its ``depths``' texts, listing the saved sessions to pick from
    if ``pick_session``; its processes start in ``habitat_runtime``'s containers."""
    runtime, reports = _note_run_addresses(habitat_runtime, backend.telemetry)
    spawner = ContainerSpawner(runtime)
    verification = _verification(config, spawner)
    agents = replace(
        _agents(config, root, backend, user, spawner, reports),
        planner_depths=depths,
        container_scanner=make_container_scanner(runtime),
    )
    settings, pinned = _settings(backend.model, backend.tools, backend.web)
    # Asked here, off the event loop, as git can be slow; the host is made on the loop.
    in_git = in_git_work_tree(agents.root)

    def make(opened: OpenedStore) -> WorkspaceHost:
        housed, habitat_checkouts = (
            _place_tree(agents, opened, user.habitats, runtime, reports)
            if in_git
            else (agents, None)
        )
        return WorkspaceHost(
            HostParts(
                settings=settings,
                verification=verification,
                agents=_with_mcp(
                    _with_copies(housed, opened, config), opened, config, user.directory
                ),
                workspace=str(root),
                opens_session=True,
                workspace_id=opened.store.workspace_id,
                store=opened.store,
                pinned=pinned,
                pick_session=pick_session,
                name=backend.name,
                startup_notes=(*config.notices, *opened.notes),
                storage=user.storage,
                fallback=opened.fallback,
                recover=opened.recover,
                owner=backend.owner,
                lock=backend.lock,
                managed=opened.managed,
                ledger=opened.store.ledger,
                telemetry=backend.telemetry,
                schedule_clock=_LOCAL_SCHEDULES,
                habitats=user.habitats,
                habitat_config=config.habitat,
                habitat_runtime=runtime,
                habitat_checkouts=habitat_checkouts,
                orbit_id=backend.orbit_id,
            )
        )

    return make


def build_habitat_runtime(habitats: HabitatSettings) -> HabitatRuntime:
    """The runtime reached at ``habitats``' runner socket."""
    return RunnerClient(Path(find_runner_socket(habitats.runner)))


def check_runner(runtime: HabitatRuntime, habitats: HabitatSettings) -> None:
    """Make sure ``runtime``, the runner at ``habitats``' socket, answers, within
    :data:`RUNNER_WAIT`, as every command that runs agents needs it.

    Exits with status 1, saying where it looked and how to start one, if it doesn't.
    """
    try:
        asyncio.run(_ask_runner(runtime))
    except RuntimeFailed, TimeoutError:
        typer.echo(word_no_runner(find_runner_socket(habitats.runner)), err=True)
        raise typer.Exit(1) from None


async def _ask_runner(runtime: HabitatRuntime) -> None:
    """Ask ``runtime`` what it can give containers, for its answer alone.

    Raises :class:`RuntimeFailed` if it doesn't answer, and ``TimeoutError`` if it doesn't
    within :data:`RUNNER_WAIT`.
    """
    async with asyncio.timeout(RUNNER_WAIT):
        await runtime.find_capacity()


def choose_habitat_parts(runtime: HabitatRuntime, user: UserConfig, hold: LockHold) -> HabitatParts:
    """The habitat parts of a control plane over ``runtime``, as :func:`build_habitat_parts`
    builds them while its orbit's lock is as ``hold`` says, the registries it sets those
    ``user``'s ``[images]`` name, in its network mode."""
    plan = build_registry_plan(user.images, user.habitats.network)
    return build_habitat_parts(runtime, plan, hold)


def _note_run_addresses(
    runtime: HabitatRuntime, telemetry: Telemetry
) -> tuple[HabitatRuntime, RefusalReports]:
    """``runtime``, noting the address of each run container it starts, and where the gateway
    reports its proxy's refusals, with a fresh token, each recorded with ``telemetry`` as the run
    at its address."""
    addresses = RunAddresses()
    token = secrets.token_urlsafe(32)
    return AddressingRuntime(runtime, addresses), build_refusal_reports(token, telemetry, addresses)


def build_usage_source(flags: Backend) -> UsageApi | None:
    """What fetches the usage limits, if ``flags`` ask to show them."""
    return UsageApi() if flags.usage else None


def load_user_config(config_dir: Path) -> UserConfig:
    """The user config in ``config_dir``, with the storage, habitat and image settings it sets.

    Exits with status 2 if the file is invalid.
    """
    storage = read_configured(lambda: read_storage(config_dir))
    habitats = read_configured(lambda: read_habitats(config_dir))
    images = read_configured(lambda: read_images(config_dir))
    return UserConfig(config_dir, storage, habitats, images)


def open_store(state: Path) -> SqliteStore:
    """The store in the ``state`` directory.

    Exits with status 2 if it can't be opened.
    """
    with exit_on(StoreError):
        return asyncio.run(SqliteStore.open(state))


def _verification(config: OrbitConfig, spawner: Spawner) -> Verification:
    """What verifies tasks with the task checks the agents hold, their steps starting through
    ``spawner``, queuing as many fixes as ``config`` sets, and telling which files a task
    changed through git."""
    return Verification(
        build_step_runner(spawner),
        write_workspace_tree,
        config.fallback_fixes,
        list_changed_paths,
    )


def _settings(
    model: str | None, level: WorkspaceLevel | None, web: bool | None
) -> tuple[Settings, list[str]]:
    """The settings ``model``, the workspace ``level`` and ``web`` access ask for, and the names
    of those given, which hold even in a session saved with other settings."""
    asked = {"model": model, "workspace_level": level, "web": web}
    given = {name: value for name, value in asked.items() if value is not None}
    return Settings.model_validate(given), list(given)


def _agents(
    # #lizard forgives(parameter_count): Entry wires the agents from each of these, read apart.
    config: OrbitConfig,
    root: Path,
    backend: Backend,
    user: UserConfig,
    spawner: Spawner,
    reports: RefusalReports,
) -> Agents:
    """The agents that run tasks as ``config`` says in the workspace at ``root``, on the
    runtimes its enabled roles run on, given the models those runtimes take, the skills and the
    checks as it says, reviewing landed work if ``backend`` asks to, sending their own telemetry
    to its collector, reading the planner's role, and the checks a landing changes, again over
    the ``user`` config, with its runtime, telling them this machine's size, their processes
    starting through ``spawner``; orbit's MCP host also listens where the ``user`` config's
    habitats say, for the runner's gateway, and takes the refusals it reports as ``reports``
    say, and ``fetch_page`` fetches pages as they say. They work in no tree until
    :func:`_place_tree` houses them in one.

    Raises :class:`WorkspaceUnavailable` if a runtime the enabled roles run on isn't on PATH.
    """
    where = str(root)
    config_dir = user.directory
    runtime = backend.runtime
    habitats = user.habitats
    return Agents(
        McpHost(habitats.mcp_listen, reports),
        build_runtimes(config.roles, spawner, backend.collector),
        secrets.token_urlsafe,
        config.roles,
        config.limits,
        review=backend.review,
        review_limits=config.review_limits,
        planner_role=lambda: _planner_role(where, config_dir, runtime),
        file_names=file_names,
        root=where,
        temp_dirs=SystemTempDirs(),
        uploads=FileUploads(where),
        pdfs=PypdfReader(),
        personal=config.personal,
        models=config.models,
        skill_library=config.skill_library,
        skill_mappings=config.skills,
        checks=config.checks,
        machine=read_machine(),
        read_checks=lambda checked: read_checks(checked, config_dir, runtime),
        runtime_names=list_runtime_names(),
        pages=PageFetching(HttpxPageFetcher().fetch, habitats),
    )


def _place_tree(
    agents: Agents,
    opened: OpenedStore,
    habitats: HabitatSettings,
    runtime: HabitatRuntime,
    reports: RefusalReports,
) -> tuple[Agents, HabitatCheckouts]:
    """``agents``, whose workspace is a git work tree, working in the coder's checkout of their
    workspace's mirror, in the state directory of the store ``opened`` for it, reading the main
    repository's history and set up as their checks say, with the checkouts their habitat is
    built in, each run's workspace made from checkouts of the mirror and the uploads
    folder, made in their root when it's missing, bound only while it's a real directory there,
    so a folder the first upload would make later is bound from the start, a paired task's
    contract's files written in the state directory's ``contracts``, and each of their
    turns running in a fresh container ``runtime`` starts, from the bootstrap image ``habitats``
    name until the habitat is proven, binding the runtime state kept in the state directory and
    seeded from orbit's own user's home, reaching orbit through ``runtime``'s gateway as
    ``habitats`` say, its proxy told what runs may reach as they and the host of the
    repository's ``origin`` say and reporting refusals with ``reports``' token. The host
    they're given to starts their containers, limiting their memory and labelling them with its
    orbit's id."""
    root = agents.root
    store = opened.store
    mirror = GitMirror(store.ledger.state_dir, store.workspace_id, root)
    checkouts = GitCheckouts(store.ledger.state_dir, lambda _: mirror)
    main = GitCoderTree(root, agents.checks.setup)
    tree = CheckoutCoderTree(main, mirror, checkouts, store.workspace_id)
    contracts = ContractFiles(store.ledger.state_dir / CONTRACTS_DIR)
    mounts = RunMounts(
        store.workspace_id,
        checkouts,
        str(mirror.path),
        lambda: make_uploads(root),
        contracts.write,
    )
    remote_host = find_remote_host(read_origin_url(root) or "")
    policy = GatewayPolicy(habitats, remote_host, reports.token)
    gateway = GatewayLink(runtime, habitats.mcp_upstream_host, store.workspace_id, policy)
    containers = TurnContainers(
        IdentityHomes(store.ledger.state_dir, Path.home()),
        BootstrapSlices(runtime, habitats.tools_image, {}),
        habitats.bootstrap_image,
    )
    housed = replace(agents, tree=tree, mounts=mounts, gateway=gateway, containers=containers)
    return housed, HabitatCheckouts(checkouts, str(mirror.path))


def _with_copies(agents: Agents, opened: OpenedStore, config: OrbitConfig) -> Agents:
    """``agents`` making copies of their workspace, the store ``opened`` for it: of the tree's
    base commit in a git repository, else of its directory, in the state directory, set up as
    ``config`` says."""
    if agents.tree is not None:
        return replace(agents, copies=TreeCopies(agents.tree))
    store = opened.store
    folder = copies_folder(store.ledger.state_dir, store.workspace_id)
    return replace(agents, copies=DirectoryCopies(agents.root, folder, config.setup))


def _with_mcp(agents: Agents, opened: OpenedStore, config: OrbitConfig, config_dir: Path) -> Agents:
    """``agents`` offered the MCP servers ``config`` declares, as their roles allow: those with a
    command started as processes of orbit's, the shared ones in neutral directories in the state
    directory of the store ``opened`` for their workspace, and those with a URL reached over
    HTTP, their variables and headers filled from orbit's environment, else from
    ``credentials.toml`` in the user config directory ``config_dir``."""
    store = opened.store
    folder = find_mcp_folder(store.ledger.state_dir, store.workspace_id)
    connector = TransportConnector(StdioConnector(), HttpConnector())
    credentials = LayeredCredentials(EnvironmentCredentials(), CredentialsFile(config_dir))
    proxying = McpProxying(config.mcp, connector, credentials, str(folder))
    return replace(agents, mcp=proxying)


def _planner_role(root: str, config_dir: Path, runtime: str | None) -> Role | ConfigError:
    """The planner's role as the project file of the workspace at ``root`` and the user config
    in ``config_dir`` say now, with the run's ``runtime``, if any, or why either is invalid."""
    try:
        return read_config(root, config_dir, runtime).roles[PLANNER]
    except ConfigError as exc:
        return exc
