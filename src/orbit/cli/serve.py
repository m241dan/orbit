import asyncio
import logging
import os
import signal
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, replace
from pathlib import Path

import typer

from orbit.agent.api import (
    INVALID_CONFIG,
    USER_CONFIG_FILE,
    Browsing,
    ConfigError,
    ControlPlane,
    ControlPlaneServer,
    DirectoryLister,
    ListenFailed,
    LocalDiscoveryUnavailable,
    LocalTls,
    RunFile,
    ServedWorkspace,
    ServedWorkspaces,
    ServeLock,
    ServerSettings,
    StoreFailed,
    TlsError,
    TokenError,
    TokenFile,
    WorkspaceLock,
    create_user_config,
    local_tls,
    read_server,
    resolve_config_dir,
    resolve_state_dir,
    running_server,
    tls_warnings,
)
from orbit.cli.backend import Backend, resolve_workspace
from orbit.cli.errors import exit_on, read_configured, refuse
from orbit.cli.options import (
    AddOption,
    CertOption,
    ClientCaOption,
    ConfigDirOption,
    HostOption,
    KeyOption,
    ModelOption,
    PortOption,
    ProfileOption,
    ReviewOption,
    RuntimeOption,
    StateDirOption,
    TlsOption,
    ToolsOption,
    UsageOption,
    WebOption,
)
from orbit.cli.runtimes import given_runtime
from orbit.cli.served import Added, serve_workspaces
from orbit.cli.telemetry import find_agent_collector, run_telemetry
from orbit.execution import ignore_awaited
from orbit.profiling import profiled
from orbit.protocol import looks_like_url
from orbit.telemetry import TelemetryRun
from orbit.wording import word_os_error, word_unlistenable

logger = logging.getLogger(__name__)
CANT_OPEN = "Orbit couldn't open a workspace's latest session: "


def serve(
    # #lizard forgives(parameter_count): Typer takes each of the command's options as a parameter.
    add: AddOption = None,
    model: ModelOption = None,
    tools: ToolsOption = None,
    web: WebOption = None,
    runtime: RuntimeOption = None,
    review: ReviewOption = True,
    usage: UsageOption = True,
    profile: ProfileOption = None,
    state: StateDirOption = None,
    config_dir: ConfigDirOption = None,
    host: HostOption = None,
    port: PortOption = None,
    tls: TlsOption = None,
    cert: CertOption = None,
    key: KeyOption = None,
    client_ca: ClientCaOption = None,
) -> None:
    """Run the control plane on its own, for frontends to connect to over a WebSocket.

    It serves every workspace added with --add, now or by an earlier orbit serve, or from a
    frontend, wherever it's started, each opening its most recently active session, and their
    work goes on with no frontend connected; the backend flags apply to every workspace it
    serves. One runs per state directory. Frontends show the token in the token file in your
    config directory. The first orbit on a repository owns it; while another does, the
    workspace is read-only here, queueing the work it's asked to run. The first ctrl+c stops
    it, cancelling the work in progress; a second exits at once. Beyond loopback it serves over
    TLS alone, with --tls tls and a certificate and key; with --tls mtls and --client-ca,
    frontends show a client certificate that CA signed rather than the token.
    """
    profile = profile.expanduser().resolve() if profile else None
    state_dir = resolve_state_dir(state, os.environ)
    user_config = resolve_config_dir(config_dir, os.environ)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    with _sole_serve(state_dir):
        _default_user_config(user_config)
        added = [_added(text) for text in add or ()]
        cert, key, client_ca = (_absolute(path) for path in (cert, key, client_ca))
        given = {"host": host, "port": port, "tls": tls, "cert": cert, "key": key}
        settings = _server_settings(user_config, {**given, "client_ca": client_ca})
        token_file = TokenFile(user_config)
        token = _frontend_token(token_file, settings)
        runtime = given_runtime(runtime)
        flags = Backend(model, tools, web, review, usage, False, None, runtime)
        clone_dir = _clone_dir(settings, state_dir)
        run = TelemetryRun("orbit-serve", user_config, state_dir, os.environ)
        collector = find_agent_collector(run)
        with (
            run_telemetry(run) as telemetry,
            serve_workspaces(
                replace(flags, telemetry=telemetry, gauges=telemetry.gauges, collector=collector),
                added,
                state_dir,
                user_config,
                clone_dir,
            ) as serving,
        ):
            parts = _ServeParts(
                lambda: serving.build(_browsing(settings)),
                settings,
                token,
                _current_revoked(user_config, settings.revoked),
                RunFile(state_dir),
                _local_tls(settings, Path.cwd()),
                _banner(serving.workspaces, token_file, settings),
                serving.served,
            )
            _serve_until_stopped(parts, profile, user_config)
    typer.echo("orbit serve stopped.")


def _default_user_config(config_dir: Path) -> None:
    try:
        path = create_user_config(config_dir)
    except OSError as exc:
        typer.echo(
            f"Couldn't write a default user config to {config_dir / USER_CONFIG_FILE}:"
            f" {word_os_error(exc)}",
            err=True,
        )
        return
    if path is not None:
        typer.echo(
            f"Wrote a default user config to {path}; every setting is commented out at its"
            " default, uncomment what you change."
        )


def _added(text: str) -> Added:
    return text if looks_like_url(text) else resolve_workspace(Path(text))


def _browsing(settings: ServerSettings) -> Browsing:
    return Browsing(DirectoryLister(), str(Path.home()), settings.browse_root)


def _clone_dir(settings: ServerSettings, state: Path) -> Path:
    return Path(settings.clone_dir) if settings.clone_dir else state / "workspaces"


@contextmanager
def _sole_serve(state: Path) -> Iterator[None]:
    lock = ServeLock(state)
    with exit_on(
        OSError, message=lambda exc: f"Can't take the serve lock {lock.path}: {word_os_error(exc)}"
    ):
        taken = lock.take()
    try:
        _refuse_second(state, taken)
        yield
    finally:
        lock.close()


def _refuse_second(state: Path, taken: bool) -> None:
    running = running_server(state)
    if running is not None and running.pid != os.getpid():
        where = f"at {running.url} (pid {running.pid})"
    elif not taken:
        where = f"on {state}"
    else:
        return
    refuse(f"orbit serve is already running {where}; use --state-dir for a separate one.")


def _banner(
    workspaces: Sequence[ServedWorkspace], token_file: TokenFile, settings: ServerSettings
) -> Callable[[str], str]:
    if settings.mutual:
        shown = f"a client certificate {settings.client_ca} signed"
    else:
        shown = f"the token in {token_file.path}"
    listed = "; ".join(_standing(workspace) for workspace in workspaces)
    served = listed or "no workspaces yet; add one with orbit serve --add PATH"

    def banner(url: str) -> str:
        return f"Serving at {url}: {served}. Frontends show {shown}."

    return banner


def _standing(workspace: ServedWorkspace) -> str:
    owner = workspace.owner
    if owner is None:
        return f"{workspace.root} as its owner"
    return f"{workspace.root} read-only, as {owner.described} owns it"


def _serve_until_stopped(parts: _ServeParts, profile: Path | None, user_config: Path) -> None:
    config_file = user_config / USER_CONFIG_FILE

    def unable(failed: ListenFailed) -> str:
        return (
            f"{word_unlistenable(f'port {failed.port}', failed.error)}. Choose another with"
            f" --port, or with port in [server] in {config_file}."
        )

    with exit_on(ListenFailed, message=unable):
        asyncio.run(_served(parts, profile))


def _absolute(path: Path | None) -> Path | None:
    return path.expanduser().resolve() if path else None


def _server_settings(config_dir: Path, given: Mapping[str, object]) -> ServerSettings:
    read = read_configured(lambda: read_server(config_dir))
    settings = read_configured(lambda: read.with_flags(given))
    with exit_on(TlsError):
        for warning in tls_warnings(settings):
            typer.echo(f"Warning: {warning}", err=True)
    return settings


def _local_tls(settings: ServerSettings, root: Path) -> LocalTls | None:
    if not settings.secure:
        return None
    try:
        return local_tls(settings, root)
    except LocalDiscoveryUnavailable as exc:
        typer.echo(f"Warning: {exc}", err=True)
        return None


def _frontend_token(token_file: TokenFile, settings: ServerSettings) -> Callable[[], str]:
    if not settings.uses_token:
        return _no_token
    _token(token_file)
    return _current_token(token_file)


def _no_token() -> str:
    return ""


def _token(token_file: TokenFile) -> str:
    with exit_on(TokenError):
        return token_file.token()


def _current_token(token_file: TokenFile) -> Callable[[], str]:
    def current() -> str:
        try:
            return token_file.token()
        except TokenError as exc:
            logger.warning("%s", exc)
            return ""

    return current


def _current_revoked(config_dir: Path, first: Collection[str]) -> Callable[[], Collection[str]]:
    last = [first]

    def current() -> Collection[str]:
        try:
            last[0] = read_server(config_dir).revoked
        except ConfigError as exc:
            logger.warning("%s%s", INVALID_CONFIG, exc)
        return last[0]

    return current


@dataclass(frozen=True)
class _ServeParts:
    build: Callable[[], ControlPlane]
    settings: ServerSettings
    token: Callable[[], str]
    revoked: Callable[[], Collection[str]]
    run_file: RunFile
    local: LocalTls | None
    banner: Callable[[str], str]
    served: ServedWorkspaces


async def _served(parts: _ServeParts, profile: Path | None) -> None:
    with profiled(profile, "serve") if profile else nullcontext():
        plane = parts.build()
        plane.cap_coders(parts.settings.max_coders)
        plane.cap_checks(parts.settings.max_checks)
        plane.cap_background_tests(parts.settings.max_background_tests)
        if not parts.settings.background_tests:
            plane.turn_off_background_tests()
        server = ControlPlaneServer(plane, parts.token, parts.settings, typer.echo)
        server.revoked = parts.revoked
        try:
            with exit_on(StoreFailed, message=lambda exc: f"{CANT_OPEN}{exc}"):
                await plane.start()
            url = await server.start()
        except BaseException:
            try:
                await server.stop(ignore_awaited)
            finally:
                await plane.close()
            raise
        await _until_stopped(plane, server, parts, url)


async def _until_stopped(
    plane: ControlPlane, server: ControlPlaneServer, parts: _ServeParts, url: str
) -> None:
    stopping = asyncio.Event()
    _on_signals(stopping)
    written: RunFile | None = None
    try:
        _write_run_file(parts.run_file, url, parts.local)
        written = parts.run_file
        parts.served.url = url
        for lock in parts.served.locks:
            _announce(lock, url)
        typer.echo(parts.banner(url))
        await stopping.wait()
    finally:
        await _stop_serving(plane, server, written)


async def _stop_serving(
    plane: ControlPlane, server: ControlPlaneServer, written: RunFile | None
) -> None:
    try:
        await server.stop(plane.close)
    finally:
        if written is not None:
            written.remove()


def _write_run_file(run_file: RunFile, url: str, local: LocalTls | None) -> None:
    with exit_on(
        OSError,
        message=lambda exc: f"Can't write the run file {run_file.path}: {word_os_error(exc)}",
    ):
        run_file.write(url, os.getpid(), local)


def _announce(lock: WorkspaceLock, url: str) -> None:
    with exit_on(
        OSError,
        message=lambda exc: f"Can't write the workspace lock {lock.path}: {word_os_error(exc)}",
    ):
        lock.announce(url)


def _on_signals(stopping: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()

    def first() -> None:
        stopping.set()
        loop.add_signal_handler(signal.SIGINT, _exit_now)

    for number in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(number, first)


def _exit_now() -> None:
    os._exit(130)
