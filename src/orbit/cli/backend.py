import asyncio
import functools
import secrets
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Protocol

from orbit.agent.api import (
    CONTRACTS_DIR,
    SCENARIO_SEED_BITS,
    UNNAMED_ORBIT,
    Agents,
    BootstrapSlices,
    CheckoutCoderTree,
    ConfigError,
    Configuring,
    ContainerSpawner,
    ContractFiles,
    ControlPlane,
    CredentialsFile,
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
    HandedFiles,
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
    SpecCopyFiles,
    SqliteStore,
    StdioConnector,
    StorageSettings,
    StoreError,
    TransportConnector,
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
    file_names,
    find_mcp_folder,
    find_remote_host,
    find_runner_socket,
    in_git_work_tree,
    list_changed_paths,
    list_runtime_names,
    load_checks,
    make_container_scanner,
    make_uploads,
    name_orbit,
    open_workspace,
    open_workspace_files,
    read_checks,
    read_config,
    read_findings_folder,
    read_habitats,
    read_images,
    read_machine,
    read_origin_url,
    read_planner_depths,
    read_run_command_advice,
    read_storage,
    read_tree_bundle,
    top_level,
    word_no_runner,
    write_workspace_tree,
)
from orbit.cli.errors import exit_on, fail, read_configured, refuse
from orbit.cli.runtimes import build_runtimes
from orbit.protocol import PLANNER, PlannerDepth, Settings, WorkspaceLevel
from orbit.telemetry import AgentCollector
from orbit.tracing import Gauges, NoGauges, NoTelemetry, Telemetry

_NO_TELEMETRY = NoTelemetry()
_NO_GAUGES = NoGauges()
_NO_COLLECTOR = AgentCollector()
_LOCAL_SCHEDULES = ScheduleClock(zone=LocalZone())


def resolve_workspace(path: Path) -> Path:
    """The project directory at ``path``, its git work tree's top level if it's in one; exits with
    status 2 if ``path`` doesn't exist or isn't a directory."""
    resolved = path.expanduser().resolve()
    if not resolved.exists():
        refuse(f"Workspace {resolved} doesn't exist.")
    if not resolved.is_dir():
        refuse(f"Workspace {resolved} isn't a directory.")
    return top_level(resolved)


@dataclass(frozen=True)
class Backend:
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


@dataclass(frozen=True)
class Directories:
    root: Path
    state: Path
    user_config: Path


_DEFAULT_HABITATS = HabitatSettings()
_DEFAULT_IMAGES = ImageSettings()

RUNNER_WAIT = 10


@dataclass(frozen=True)
class UserConfig:
    directory: Path
    storage: StorageSettings
    habitats: HabitatSettings = _DEFAULT_HABITATS
    images: ImageSettings = _DEFAULT_IMAGES


@dataclass(frozen=True)
class ToldTexts:
    planner_depths: Mapping[PlannerDepth, str]
    run_command_advice: str


@dataclass(frozen=True)
class _InProcess:
    build: Callable[[], ControlPlane]
    store: SqliteStore
    workspace_id: str
    lock: WorkspaceLock
    owner: WorkspaceOwner | None


class _MakeBackend(Protocol):
    def __call__(
        self, flags: Backend, directories: Directories, *, pick_session: bool
    ) -> _InProcess: ...


@contextmanager
def run_in_process(
    flags: Backend, directories: Directories, *, pick_session: bool, make: _MakeBackend
) -> Iterator[_InProcess]:
    """Run the block holding the workspace lock if no other orbit does; yields the backend set up,
    then closes its store and lets the lock go. Exits with status 2 if the workspace can't be
    opened."""
    backend = make(flags, directories, pick_session=pick_session)
    try:
        yield backend
    finally:
        try:
            asyncio.run(backend.store.close())
        finally:
            backend.lock.close()


def open_backend(flags: Backend, directories: Directories, *, pick_session: bool) -> _InProcess:
    """The backend ``flags`` ask for, its run containers labelled as :func:`name_chat` names them,
    so that no other orbit removes them as it starts. Exits with status 2 if a configuration is
    invalid or the workspace can't be opened, and with status 1 if no runner answers."""
    user = load_user_config(directories.user_config)
    runtime = build_habitat_runtime(user.habitats)
    check_runner(runtime, user.habitats)
    usage_source = build_usage_source(flags)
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

    def build() -> ControlPlane:
        plane = ControlPlane([opened.make()], usage_source, parts=parts)
        plane.turn_off_background_tests()
        return plane

    return _InProcess(
        build,
        store,
        opened.workspace_id,
        served.lock,
        served.owner,
    )


def name_chat(state: Path, lock: WorkspaceLock, reader: str | None = None) -> str:
    """The id of the chat holding ``lock``, or of the reader with the token ``reader``: only one
    live chat holds a workspace's lock, and each reader's token is its own, so no other chat's runs
    carry it."""
    scope = str(lock.path) if reader is None else f"{lock.path}\0{reader}"
    return name_orbit("chat", str(state), scope)


def _find_reader(workspace: ServedWorkspace, reader: str) -> str | None:
    return None if workspace.owner is None else reader


def find_hold(workspace: ServedWorkspace) -> LockHold:
    return LockHold.READ if workspace.owner is not None else LockHold.HELD


def _build_chat_parts(
    flags: Backend, store: SqliteStore, habitat: HabitatParts, orbit_id: str
) -> PlaneParts:
    return PlaneParts(
        ledger=store,
        pairs=store,
        habitat=habitat,
        orbit_id=orbit_id,
        telemetry=flags.telemetry,
        gauges=flags.gauges,
    )


def _opened(
    store: SqliteStore, root: Path, make: HostMaker, configuring: Configuring
) -> OpenedWorkspace:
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
    """The maker of each served workspace's host; exits with status 2 if a depth's file, or the
    advice on ``run_command``, can't be read."""
    told = ToldTexts(read_configured(read_planner_depths), read_configured(read_run_command_advice))

    def make(
        workspace: ServedWorkspace, config: OrbitConfig
    ) -> Callable[[OpenedStore], WorkspaceHost]:
        orbit_id = flags.orbit_id if name is None else name(workspace)
        backend = replace(flags, owner=workspace.owner, lock=workspace.lock, orbit_id=orbit_id)
        return _host_maker(
            backend, workspace.root, config, user, runtime, told, pick_session=pick_session
        )

    return make


def _host_maker(
    # #lizard forgives(parameter_count): Entry wires a host from each of these, read apart.
    backend: Backend,
    root: Path,
    config: OrbitConfig,
    user: UserConfig,
    runtime: HabitatRuntime,
    told: ToldTexts,
    *,
    pick_session: bool,
) -> Callable[[OpenedStore], WorkspaceHost]:
    addresses = RunAddresses()
    reports = build_refusal_reports(secrets.token_urlsafe(32), backend.telemetry, addresses)
    spawner = ContainerSpawner(runtime)
    verification = _verification(config, spawner)
    make_agents = functools.partial(
        _agents(config, root, backend, user, spawner, reports),
        planner_depths=told.planner_depths,
        run_command_advice=told.run_command_advice,
        container_scanner=make_container_scanner(runtime),
    )
    settings, pinned = _settings(backend.model, backend.tools, backend.web)
    in_git = in_git_work_tree(str(root))

    def make(opened: OpenedStore) -> WorkspaceHost:
        agents = make_agents(mcp=_offer_mcp(opened, config, user.directory))
        housed, habitat_checkouts = (
            _place_tree(agents, opened, user.habitats, runtime, reports)
            if in_git
            else (agents, None)
        )
        return WorkspaceHost(
            HostParts(
                settings=settings,
                verification=verification,
                agents=housed,
                workspace=str(root),
                opens_session=True,
                workspace_id=opened.store.workspace_id,
                store=opened.store,
                pinned=pinned,
                pick_session=pick_session,
                name=backend.name,
                startup_notes=(*config.notes, *opened.notes),
                storage=user.storage,
                fallback=opened.fallback,
                recover=opened.recover,
                owner=backend.owner,
                lock=backend.lock,
                managed=opened.managed,
                ledger=opened.store.ledger,
                background_findings=opened.store.background_findings,
                telemetry=backend.telemetry,
                schedule_clock=_LOCAL_SCHEDULES,
                habitats=user.habitats,
                habitat_config=config.habitat,
                habitat_runtime=runtime,
                habitat_checkouts=habitat_checkouts,
                orbit_id=backend.orbit_id,
                run_addresses=addresses,
                draw_seed=functools.partial(secrets.randbits, SCENARIO_SEED_BITS),
                read_findings_folder=read_findings_folder,
            )
        )

    return make


def build_habitat_runtime(habitats: HabitatSettings) -> HabitatRuntime:
    return RunnerClient(Path(find_runner_socket(habitats.runner)))


def check_runner(runtime: HabitatRuntime, habitats: HabitatSettings) -> None:
    """Make sure ``runtime`` answers within :data:`RUNNER_WAIT`; exits with status 1, saying where
    it looked and how to start one, if it doesn't."""
    try:
        asyncio.run(_ask_runner(runtime))
    except RuntimeFailed, TimeoutError:
        fail(word_no_runner(find_runner_socket(habitats.runner)))


async def _ask_runner(runtime: HabitatRuntime) -> None:
    async with asyncio.timeout(RUNNER_WAIT):
        await runtime.find_capacity()


def choose_habitat_parts(runtime: HabitatRuntime, user: UserConfig, hold: LockHold) -> HabitatParts:
    plan = build_registry_plan(user.images, user.habitats.network)
    return build_habitat_parts(runtime, user.habitats, plan, hold)


def build_usage_source(flags: Backend) -> UsageApi | None:
    return UsageApi() if flags.usage else None


def load_user_config(config_dir: Path) -> UserConfig:
    """The user config in ``config_dir``; exits with status 2 if the file is invalid."""
    storage = read_configured(lambda: read_storage(config_dir))
    habitats = read_configured(lambda: read_habitats(config_dir))
    images = read_configured(lambda: read_images(config_dir))
    return UserConfig(config_dir, storage, habitats, images)


def open_store(state: Path) -> SqliteStore:
    """The store in the ``state`` directory; exits with status 2 if it can't be opened."""
    with exit_on(StoreError):
        return asyncio.run(SqliteStore.open(state))


def _verification(config: OrbitConfig, spawner: Spawner) -> Verification:
    return Verification(
        run_step=build_step_runner(spawner),
        write_tree=write_workspace_tree,
        fallback_fixes=config.fallback_fixes,
        changed_paths=list_changed_paths,
        read_bundle=read_tree_bundle,
        open_tree_files=open_workspace_files,
    )


def _settings(
    model: str | None, level: WorkspaceLevel | None, web: bool | None
) -> tuple[Settings, list[str]]:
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
) -> Callable[..., Agents]:
    where = str(root)
    config_dir = user.directory
    runtime = backend.runtime
    habitats = user.habitats
    return functools.partial(
        Agents,
        McpHost(habitats.mcp_listen, reports),
        build_runtimes(config.roles, spawner, backend.telemetry, backend.collector),
        secrets.token_urlsafe,
        config.roles,
        config.limits,
        review=backend.review,
        review_limits=config.review_limits,
        scenario_slots=config.scenario_slots,
        planner_role=lambda: _planner_role(where, config_dir, runtime),
        file_names=file_names,
        root=where,
        uploads=FileUploads(where),
        pdfs=PypdfReader(),
        personal=config.personal,
        models=config.models,
        skill_library=config.skill_library,
        skill_mappings=config.skills,
        checks=config.checks,
        machine=read_machine(),
        read_checks=lambda checked: read_checks(checked, config_dir, runtime),
        load_checks=lambda checked, text: load_checks(checked, text, config_dir, runtime),
        runtime_names=list_runtime_names(),
        pages=PageFetching(HttpxPageFetcher().fetch, habitats),
        spec_folder=config.spec.folder,
    )


def _place_tree(
    agents: Agents,
    opened: OpenedStore,
    habitats: HabitatSettings,
    runtime: HabitatRuntime,
    reports: RefusalReports,
) -> tuple[Agents, HabitatCheckouts]:
    root = agents.root
    store = opened.store
    mirror = GitMirror(store.ledger.state_dir, store.workspace_id, root)
    checkouts = GitCheckouts(store.ledger.state_dir, lambda _: mirror)
    main = GitCoderTree(root, agents.checks.setup)
    tree = CheckoutCoderTree(main, mirror, checkouts, store.workspace_id)
    contracts = ContractFiles(store.ledger.state_dir / CONTRACTS_DIR)
    spec_copies = SpecCopyFiles()
    mounts = RunMounts(
        store.workspace_id,
        checkouts,
        str(mirror.path),
        lambda: make_uploads(root),
        HandedFiles(contracts.write, spec_copies),
    )
    remote_host = find_remote_host(read_origin_url(root) or "")
    policy = GatewayPolicy(habitats, remote_host, reports.token)
    gateway = GatewayLink(runtime, habitats.mcp_upstream_host, store.workspace_id, policy)
    containers = TurnContainers(
        IdentityHomes(store.ledger.state_dir, Path.home()),
        BootstrapSlices(runtime, habitats.tools_image, {}),
        habitats.bootstrap_image,
    )
    housed = replace(
        agents,
        tree=tree,
        mounts=mounts,
        gateway=gateway,
        containers=containers,
    )
    return housed, HabitatCheckouts(checkouts, str(mirror.path), spec_copies)


def _offer_mcp(opened: OpenedStore, config: OrbitConfig, config_dir: Path) -> McpProxying:
    store = opened.store
    folder = find_mcp_folder(store.ledger.state_dir, store.workspace_id)
    connector = TransportConnector(StdioConnector(), HttpConnector())
    credentials = LayeredCredentials(EnvironmentCredentials(), CredentialsFile(config_dir))
    return McpProxying(config.mcp, connector, credentials, str(folder))


def _planner_role(root: str, config_dir: Path, runtime: str | None) -> Role | ConfigError:
    try:
        return read_config(root, config_dir, runtime).roles[PLANNER]
    except ConfigError as exc:
        return exc
