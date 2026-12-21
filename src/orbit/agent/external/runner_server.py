"""The runner's server: a Unix socket, one request a connection, each answered through
``PodmanRunner`` with exactly one outcome; an ``exec`` keeps its connection for the session,
relaying stdin, the end of stdin and signals to the command, and its output back as frames, and
a ``build`` or ``add_slice`` relays the build's output as frames before its outcome, and a
``configure_registries`` renders its Podman's ``registries.conf.d`` drop-in from the registries
and mirrors it names, once checked, and writes it, unless that Podman is remote."""

import asyncio
import contextlib
import errno
import os
import socket
import stat
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import assert_never

from orbit.agent.application.ports import ContainerInfo
from orbit.agent.domain.containers import (
    BindMount,
    BuildSpec,
    ContainerSpec,
    NetworkPolicy,
    RunNetwork,
)
from orbit.agent.domain.memory import Memory, convert_megabytes
from orbit.agent.domain.registries_conf import (
    RegistryPlan,
    check_registry_plan,
    render_registry_plan,
)
from orbit.agent.domain.runner_networks import GatewayTarget
from orbit.agent.domain.stray_processes import ProcessIdentity
from orbit.agent.external.gateway_wire import decode_egress
from orbit.agent.external.meminfo import read_memory_capacity
from orbit.agent.external.podman_runner import (
    ContainerRefused,
    OutputStream,
    PodmanFailed,
    PodmanRunner,
)
from orbit.agent.external.runner_wire import (
    CHUNK,
    MAX_LINE,
    AddSliceRequest,
    BuildRequest,
    BuiltFrame,
    CapacityFrame,
    CapacityRequest,
    CloseStdinFrame,
    ConfigureRegistriesRequest,
    ContainersFrame,
    DoneFrame,
    ExecRequest,
    ExitedFrame,
    FailedFrame,
    GatewayFrame,
    GatewayRequest,
    ListRequest,
    Outcome,
    ProcessesFrame,
    ProcessesRequest,
    PruneRequest,
    RefusedFrame,
    RemovedFrame,
    RemoveImagesRequest,
    RemoveNetworkRequest,
    Request,
    SignalFrame,
    StartedFrame,
    StartedPodFrame,
    StartPodRequest,
    StartRequest,
    StderrFrame,
    StdinFrame,
    StdoutFrame,
    StopPodRequest,
    StopRequest,
    WireContainer,
    WireProcess,
    WireRunNetwork,
    WireSpec,
    encode_frame,
    parse_client_frame,
    parse_request,
    word_too_long,
)
from orbit.agent.external.whole_files import write_whole
from orbit.execution.cancelling import stop_all
from orbit.execution.crew import Crew

SOCKET_MODE = 0o600
"""The socket file's permissions: only the runner's user may connect."""

STOPPING = "the runner is stopping"
"""The failure a connection still open when the runner stops is answered with."""

REGISTRIES_DROP_IN = Path("/etc/containers/registries.conf.d/90-orbit.conf")
"""Where the runner's own Podman reads orbit's registries from."""

REMOTE_REGISTRIES = "This runner reaches a remote Podman and can't change its registries."
"""Why a ``configure_registries`` is refused by a runner reaching a remote Podman."""

DROP_IN_MODE = 0o644
"""The drop-in's permissions: Podman, whoever runs it, may read it."""


@dataclass(frozen=True)
class LocalRegistries:
    """The runner's own Podman, which reads orbit's registries from the drop-in at ``path``."""

    path: Path = REGISTRIES_DROP_IN


@dataclass(frozen=True)
class RemoteRegistries:
    """A remote Podman, whose registries the runner can't change."""


type Registries = LocalRegistries | RemoteRegistries
"""Whose registries a ``configure_registries`` changes: the runner's own Podman's, or none."""


class SocketPathTaken(FileExistsError):
    """The runner's socket path holds something that isn't a socket, which it won't replace."""


class SocketInUse(OSError):
    """The runner's socket path holds a socket another runner still listens on, which it won't
    replace."""


async def serve_runner(
    socket_path: Path,
    podman_runner: PodmanRunner,
    announce: Callable[[str], None],
    find_capacity: Callable[[], Memory | None] = read_memory_capacity,
    registries: Registries = LocalRegistries(),  # noqa: B008 - frozen, so shared safely.
) -> None:
    """Serve requests on a Unix socket at ``socket_path`` through ``podman_runner``, having
    removed its leftovers, and tell ``announce`` the path once listening, answering a
    ``capacity`` with what ``find_capacity`` finds and a ``configure_registries`` by writing
    ``registries``' drop-in; runs until cancelled, then answers every open connection, closes
    them and removes the socket.

    Raises ``SocketPathTaken`` when ``socket_path`` holds what isn't a socket, ``SocketInUse``
    when another runner listens on it, ``OSError`` when it can't listen, and ``PodmanFailed``
    when removing the leftovers fails.
    """
    await _check_replaceable(socket_path)
    await podman_runner.remove_leftovers()
    connections = Crew()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        connections.track()
        served = _Served(podman_runner, find_capacity, registries)
        await _serve_connection(reader, writer, served)

    server = await asyncio.start_unix_server(handle, sock=_bind(socket_path), limit=MAX_LINE)
    try:
        announce(str(socket_path))
        await asyncio.Future()
    finally:
        server.close()
        await connections.close()
        socket_path.unlink(missing_ok=True)
        await server.wait_closed()


async def _check_replaceable(socket_path: Path) -> None:
    """Remove a stale socket at ``socket_path``, one nothing listens on, if one's there.

    Raises ``SocketPathTaken`` when the path holds something else, and ``SocketInUse`` when
    something listens on it.
    """
    try:
        mode = socket_path.lstat().st_mode
    except FileNotFoundError:
        return
    if not stat.S_ISSOCK(mode):
        raise SocketPathTaken(errno.EEXIST, "it exists and isn't a socket", str(socket_path))
    if await _is_listened_on(socket_path):
        raise SocketInUse(errno.EADDRINUSE, "another runner is listening on it", str(socket_path))
    socket_path.unlink()


async def _is_listened_on(socket_path: Path) -> bool:
    """Whether something accepts connections on the socket at ``socket_path``.

    Raises ``OSError`` when connecting fails other than by being refused.
    """
    try:
        _, writer = await asyncio.open_unix_connection(str(socket_path))
    except ConnectionRefusedError:
        return False
    await _close(writer)
    return True


def _bind(socket_path: Path) -> socket.socket:
    """A Unix socket bound at ``socket_path``, its file created with ``SOCKET_MODE``.

    Raises ``OSError`` when it can't be bound.
    """
    bound = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        # The umask makes the file private from the moment it exists; the chmod makes sure.
        previous = os.umask(0o777 & ~SOCKET_MODE)
        try:
            bound.bind(str(socket_path))
        finally:
            os.umask(previous)
        os.chmod(socket_path, SOCKET_MODE)
    except OSError:
        bound.close()
        raise
    return bound


class _Connection:
    """One client's connection, ``reader`` and ``writer``."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._reader = reader
        self._writer = writer

    async def read_line(self) -> bytes | RefusedFrame:
        """The next line the client sent, empty once it closed, or the refusal of one longer
        than ``MAX_LINE``."""
        try:
            return await self._reader.readline()
        except ValueError:
            return RefusedFrame(reason=word_too_long())

    async def send(self, frame: StdoutFrame | StderrFrame) -> None:
        """Send ``frame``, a chunk of output, waiting while the client is slow to read it."""
        self._writer.write(encode_frame(frame))
        await self._writer.drain()

    async def send_output(self, stream: OutputStream, data: bytes) -> None:
        """Send ``data``, a chunk of a build's ``stream``, as its frame."""
        await self.send(StdoutFrame(data=data) if stream == "stdout" else StderrFrame(data=data))

    def answer(self, outcome: Outcome) -> None:
        """Send ``outcome``, the request's one outcome, without waiting for the client."""
        self._writer.write(encode_frame(outcome))


@dataclass(frozen=True)
class _Served:
    """What answers requests: ``podman_runner``, ``find_capacity`` for a ``capacity``, and
    ``registries`` for a ``configure_registries``."""

    podman_runner: PodmanRunner
    find_capacity: Callable[[], Memory | None]
    registries: Registries


async def _serve_connection(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter, served: _Served
) -> None:
    """Answer the request on the connection ``reader`` and ``writer`` once, through
    ``served``, whatever happens, then close it; a failure ends only this connection."""
    connection = _Connection(reader, writer)
    try:
        outcome = await _answer(connection, served)
        if outcome is not None:
            connection.answer(outcome)
    except asyncio.CancelledError:
        connection.answer(FailedFrame(message=STOPPING))
        raise
    except Exception as error:
        connection.answer(FailedFrame(message=f"the runner failed: {error}"))
    finally:
        await _close(writer)


async def _close(writer: asyncio.StreamWriter) -> None:
    """Flush and close ``writer``, as far as the client lets it."""
    with contextlib.suppress(OSError):
        await writer.drain()
    writer.close()
    with contextlib.suppress(OSError):
        await writer.wait_closed()


async def _answer(connection: _Connection, served: _Served) -> Outcome | None:
    """The outcome of the request the connection's first line holds, answered through
    ``served``; none when the client closed before sending one or left during an ``exec``."""
    line = await connection.read_line()
    if isinstance(line, RefusedFrame):
        return line
    if not line:
        return None
    request = parse_request(line)
    if isinstance(request, RefusedFrame):
        return request
    try:
        return await _dispatch(request, connection, served)
    except ContainerRefused as refused:
        return RefusedFrame(reason=refused.reason)
    except PodmanFailed as failed:
        return FailedFrame(message=str(failed))


async def _answer_capacity(find_capacity: Callable[[], Memory | None]) -> Outcome:
    """The memory, in whole MB, ``find_capacity`` finds the runner can give containers, found
    off the loop, as it reads files; failed when it finds none."""
    capacity = await asyncio.to_thread(find_capacity)
    if capacity is None:
        return FailedFrame(message="the runner can't tell how much memory it can give")
    return CapacityFrame(memory_mb=capacity.megabytes)


async def _dispatch(request: Request, connection: _Connection, served: _Served) -> Outcome | None:
    """The outcome of ``request``, carried out through ``served``.

    Raises ``ContainerRefused`` and ``PodmanFailed`` as its Podman runner does.
    """
    podman_runner = served.podman_runner
    match request:
        case ExecRequest():
            return await _run_exec(request, connection, podman_runner)
        case BuildRequest() | AddSliceRequest():
            return await _run_build(request, connection, podman_runner)
        case (
            ProcessesRequest()
            | GatewayRequest()
            | CapacityRequest()
            | ListRequest()
            | ConfigureRegistriesRequest()
        ):
            return await _answer_found(request, served)
        case StartRequest() | StartPodRequest():
            return await _answer_start(request, podman_runner)
        case _:
            return await _answer_removal(request, podman_runner)


async def _configure_registries(
    request: ConfigureRegistriesRequest, registries: Registries
) -> Outcome:
    """The outcome of writing the drop-in ``request`` plans as ``registries``', rendered here
    and written whole, off the loop: done, refused naming a registry or mirror that isn't
    ``host[:port][/path]`` or for a remote Podman, or failed when it can't be written."""
    try:
        plan = check_registry_plan(RegistryPlan(request.mirrors, request.blocked))
    except ValueError as error:
        return RefusedFrame(reason=str(error))
    return await _write_registries(render_registry_plan(plan), registries)


async def _write_registries(text: str, registries: Registries) -> Outcome:
    """The outcome of writing ``text`` as ``registries``' drop-in, whole, off the loop: done,
    refused for a remote Podman, or failed when it can't be written."""
    match registries:
        case RemoteRegistries():
            return RefusedFrame(reason=REMOTE_REGISTRIES)
        case LocalRegistries(path=path):
            try:
                await asyncio.to_thread(_write_drop_in, path, text)
            except OSError as error:
                return FailedFrame(message=f"Can't write {path}: {error.strerror or error}")
            return DoneFrame()
        case _:
            assert_never(registries)


def _write_drop_in(path: Path, text: str) -> None:
    """Write ``text`` to ``path``, whole, its directory made if it has to be.

    Raises ``OSError`` when it can't.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    write_whole(path, text, DROP_IN_MODE)


async def _answer_found(
    request: ProcessesRequest
    | GatewayRequest
    | CapacityRequest
    | ListRequest
    | ConfigureRegistriesRequest,
    served: _Served,
) -> Outcome:
    """The outcome of ``request``, one answered with what ``served`` found or readied: the
    processes listed, the gateway's URL, the memory the runner can give, the containers listed,
    or the registries written.

    Raises ``ContainerRefused`` and ``PodmanFailed`` as its Podman runner does.
    """
    podman_runner = served.podman_runner
    match request:
        case ListRequest(labels=labels):
            return _build_containers_frame(await podman_runner.list_containers(labels))
        case ProcessesRequest(container_id=container_id):
            return _build_processes_frame(await podman_runner.list_processes(container_id))
        case GatewayRequest():
            return await _answer_gateway(request, podman_runner)
        case CapacityRequest() | ConfigureRegistriesRequest():
            return await _answer_host(request, served)
        case _:
            assert_never(request)


async def _answer_host(
    request: CapacityRequest | ConfigureRegistriesRequest, served: _Served
) -> Outcome:
    """The outcome of ``request``, one about the runner's host rather than its containers,
    answered through ``served``: the memory the runner can give, or the registries written."""
    match request:
        case CapacityRequest():
            return await _answer_capacity(served.find_capacity)
        case ConfigureRegistriesRequest():
            return await _configure_registries(request, served.registries)
        case _:
            assert_never(request)


async def _answer_gateway(request: GatewayRequest, podman_runner: PodmanRunner) -> Outcome:
    """The URL runs reach orbit at through the gateway ``request`` asks ``podman_runner`` for;
    refused when a host it allows isn't a host name.

    Raises ``ContainerRefused`` and ``PodmanFailed`` as ``podman_runner`` does.
    """
    try:
        egress = decode_egress(request.allowed, request.mirrors)
    except ValueError as error:
        return RefusedFrame(reason=f"allowed: {error}")
    target = GatewayTarget(
        request.upstream_host,
        request.upstream_port,
        request.workspace_id,
        egress,
        request.report_token,
    )
    return GatewayFrame(url=await podman_runner.ensure_gateway(target))


async def _answer_start(
    request: StartRequest | StartPodRequest, podman_runner: PodmanRunner
) -> Outcome:
    """The outcome of ``request``, starting a container or a pod through ``podman_runner``:
    what it started.

    Raises ``ContainerRefused`` and ``PodmanFailed`` as ``podman_runner`` does.
    """
    match request:
        case StartRequest():
            started = await podman_runner.start(_build_spec(request))
            return StartedFrame(container_id=started.container_id, address=started.address)
        case StartPodRequest(specs=specs, labels=labels):
            pod = await podman_runner.start_pod([_build_spec(spec) for spec in specs], labels)
            return StartedPodFrame(pod_id=pod.pod_id, container_ids=pod.container_ids)
        case _:
            assert_never(request)


async def _answer_removal(
    request: StopRequest
    | StopPodRequest
    | PruneRequest
    | RemoveImagesRequest
    | RemoveNetworkRequest,
    podman_runner: PodmanRunner,
) -> Outcome:
    """The outcome of ``request``, a removal carried out through ``podman_runner``: the images
    removed, or done.

    Raises ``ContainerRefused`` and ``PodmanFailed`` as ``podman_runner`` does.
    """
    match request:
        case RemoveImagesRequest(workspace_id=workspace_id, keep=keep):
            return RemovedFrame(image_ids=await podman_runner.remove_images(workspace_id, keep))
        case _:
            await _remove(request, podman_runner)
            return DoneFrame()


async def _remove(
    request: StopRequest | StopPodRequest | PruneRequest | RemoveNetworkRequest,
    podman_runner: PodmanRunner,
) -> None:
    """Remove, through ``podman_runner``, the container, the pod, the containers and pods
    carrying some labels, or the run network ``request`` names.

    Raises ``ContainerRefused`` and ``PodmanFailed`` as ``podman_runner`` does.
    """
    match request:
        case StopRequest(container_id=container_id):
            await podman_runner.stop(container_id)
        case StopPodRequest(pod_id=pod_id):
            await podman_runner.stop_pod(pod_id)
        case PruneRequest(labels=labels):
            await podman_runner.prune(labels)
        case RemoveNetworkRequest(workspace_id=workspace_id):
            await podman_runner.remove_network(workspace_id)
        case _:
            assert_never(request)


async def _run_build(
    request: BuildRequest | AddSliceRequest, connection: _Connection, podman_runner: PodmanRunner
) -> BuiltFrame:
    """The image ``request`` builds through ``podman_runner``, its output sent on
    ``connection`` as it comes.

    Raises ``ContainerRefused`` and ``PodmanFailed`` as ``podman_runner`` does.
    """
    match request:
        case BuildRequest():
            spec = BuildSpec(
                request.context,
                request.dockerfile,
                request.target,
                request.labels,
                _read_network(request.network),
                request.build_args,
            )
            image_id = await podman_runner.build(spec, connection.send_output)
        case AddSliceRequest():
            image_id = await podman_runner.add_slice(
                request.habitat_image, request.tools_image, request.labels, connection.send_output
            )
        case _:
            assert_never(request)
    return BuiltFrame(image_id=image_id)


def _build_containers_frame(infos: Sequence[ContainerInfo]) -> ContainersFrame:
    """The answer to a ``list`` that found the containers ``infos``."""
    return ContainersFrame(
        containers=tuple(
            WireContainer(id=info.id, image=info.image, labels=dict(info.labels), state=info.state)
            for info in infos
        )
    )


def _build_processes_frame(identities: frozenset[ProcessIdentity]) -> ProcessesFrame:
    """The answer to a ``processes`` that found the processes ``identities``, by pid."""
    return ProcessesFrame(
        processes=tuple(
            WireProcess(pid=identity.pid, start_ticks=identity.start_ticks)
            for identity in sorted(identities, key=lambda identity: identity.pid)
        )
    )


def _build_spec(request: WireSpec) -> ContainerSpec:
    """The container spec ``request``, a ``start`` or one of a ``start_pod``'s, asks for."""
    return ContainerSpec(
        image=request.image,
        user=request.user,
        binds=tuple(BindMount(bind.source, bind.target, bind.mode) for bind in request.binds),
        env=request.env,
        network=_read_network(request.network),
        memory=None if request.memory_mb is None else convert_megabytes(request.memory_mb),
        labels=request.labels,
        identity=request.identity,
        home_files=request.home_files,
        kind=request.kind,
        test_access=request.test_access,
    )


def _read_network[Policy: NetworkPolicy](
    network: Policy | WireRunNetwork,
) -> Policy | RunNetwork:
    """The network a ``start`` or ``build`` names as ``network``."""
    if isinstance(network, WireRunNetwork):
        return RunNetwork(network.workspace_id)
    return network


async def _run_exec(
    request: ExecRequest, connection: _Connection, podman_runner: PodmanRunner
) -> Outcome | None:
    """The outcome of running ``request``'s command: its exit status, the refusal of a frame
    the client sent, which kills the command, or none when the client left, which kills it
    too.

    Raises ``ContainerRefused`` and ``PodmanFailed`` as ``podman_runner`` does.
    """
    async with podman_runner.exec(
        request.container_id, request.command, request.cwd, request.env
    ) as process:
        return await _carry_session(process, connection)


async def _carry_session(
    process: asyncio.subprocess.Process, connection: _Connection
) -> ExitedFrame | RefusedFrame | None:
    """Relay the client's frames to ``process`` and its output back, until it exits, giving
    its status, or the client sends what's refused or leaves."""
    finished = asyncio.create_task(_finish(process, connection))
    incoming = asyncio.create_task(_take_frames(process, connection))
    try:
        await asyncio.wait({finished, incoming}, return_when=asyncio.FIRST_COMPLETED)
        if finished.done():
            return ExitedFrame(status=finished.result())
        return incoming.result()
    finally:
        await stop_all({finished, incoming})


async def _finish(process: asyncio.subprocess.Process, connection: _Connection) -> int:
    """``process``'s exit status, once it has exited and all its output is sent."""
    assert process.stdout is not None
    assert process.stderr is not None
    await asyncio.gather(
        _pump(process.stdout, connection, StdoutFrame),
        _pump(process.stderr, connection, StderrFrame),
    )
    return await process.wait()


async def _pump(
    stream: asyncio.StreamReader,
    connection: _Connection,
    frame: type[StdoutFrame] | type[StderrFrame],
) -> None:
    """Send everything ``stream`` gives as ``frame`` chunks, until its end."""
    while chunk := await stream.read(CHUNK):
        await connection.send(frame(data=chunk))


async def _take_frames(
    process: asyncio.subprocess.Process, connection: _Connection
) -> RefusedFrame | None:
    """Carry out each frame the client sends on ``process``; returns once the client leaves,
    with nothing, or sends a frame that's refused, with its refusal."""
    while True:
        line = await connection.read_line()
        if isinstance(line, RefusedFrame):
            return line
        if not line:
            return None
        frame = parse_client_frame(line)
        if isinstance(frame, RefusedFrame):
            return frame
        await _carry_out(frame, process)


async def _carry_out(
    frame: StdinFrame | CloseStdinFrame | SignalFrame, process: asyncio.subprocess.Process
) -> None:
    """Hand ``frame`` to ``process``: its bytes to stdin, the end of stdin, or its signal; a
    command that has already exited or closed its stdin takes none of them."""
    stdin = process.stdin
    assert stdin is not None
    match frame:
        case StdinFrame(data=data):
            if not stdin.is_closing():
                stdin.write(data)
                with contextlib.suppress(OSError):
                    await stdin.drain()
        case CloseStdinFrame():
            stdin.close()
        case SignalFrame(number=number):
            with contextlib.suppress(ProcessLookupError):
                process.send_signal(number)
        case _:
            assert_never(frame)
