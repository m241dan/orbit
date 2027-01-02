import asyncio
import contextlib
import errno
import os
import socket
import stat
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import assert_never

from orbit.agent.domain.cgroup_cpu import count_usec
from orbit.agent.domain.cgroup_memory import MemoryPeaks, ProcessEnding
from orbit.agent.domain.containers import (
    BuildSpec,
    ContainerSpec,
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
    WatchedProcess,
)
from orbit.agent.external.runner_wire import (
    CHUNK,
    MAX_LINE_BYTES,
    AddSliceRequest,
    BuildRequest,
    BuiltFrame,
    CapacityFrame,
    CapacityRequest,
    CloseStdinFrame,
    ConfigureRegistriesRequest,
    ContainersFrame,
    CpuUseFrame,
    CpuUseRequest,
    DoneFrame,
    ExecRequest,
    ExitedFrame,
    FailedFrame,
    GatewayFrame,
    GatewayRequest,
    ListRequest,
    MemoryUseFrame,
    MemoryUseRequest,
    Outcome,
    ProcessesFrame,
    ProcessesRequest,
    ProcessParents,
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
    WatchingFrame,
    WireProcess,
    WireSpec,
    encode_frame,
    parse_client_frame,
    parse_request,
    word_too_long,
)
from orbit.agent.external.whole_files import write_whole
from orbit.execution.cancelling import stop_all
from orbit.execution.crew import Crew
from orbit.protocol.privacy import PRIVATE_FILE, READABLE_FILE, SHARED_DIRECTORY
from orbit.wording import word_os_error

SOCKET_MODE = PRIVATE_FILE

STOPPING = "the runner is stopping"

REGISTRIES_DROP_IN = Path("/etc/containers/registries.conf.d/90-orbit.conf")

REMOTE_REGISTRIES = "This runner reaches a remote Podman and can't change its registries."


@dataclass(frozen=True)
class LocalRegistries:
    path: Path = REGISTRIES_DROP_IN


@dataclass(frozen=True)
class RemoteRegistries:
    pass


type Registries = LocalRegistries | RemoteRegistries


class SocketPathTaken(FileExistsError):
    pass


class SocketInUse(OSError):
    pass


async def serve_runner(
    socket_path: Path,
    podman_runner: PodmanRunner,
    announce: Callable[[str], None],
    find_capacity: Callable[[], Memory | None] = read_memory_capacity,
    registries: Registries = LocalRegistries(),  # noqa: B008 - frozen, so shared safely.
) -> None:
    """Serve requests until cancelled, then answer and close every open connection and remove
    the socket.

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

    server = await asyncio.start_unix_server(handle, sock=_bind(socket_path), limit=MAX_LINE_BYTES)
    try:
        announce(str(socket_path))
        await asyncio.Future()
    finally:
        server.close()
        await connections.close()
        await podman_runner.close()
        socket_path.unlink(missing_ok=True)
        await server.wait_closed()


async def _check_replaceable(socket_path: Path) -> None:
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
    try:
        _, writer = await asyncio.open_unix_connection(str(socket_path))
    except ConnectionRefusedError:
        return False
    await _close(writer)
    return True


def _bind(socket_path: Path) -> socket.socket:
    bound = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        previous = os.umask(SHARED_DIRECTORY & ~SOCKET_MODE)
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
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._reader = reader
        self._writer = writer

    async def read_line(self) -> bytes | RefusedFrame:
        try:
            return await self._reader.readline()
        except ValueError:
            return RefusedFrame(reason=word_too_long())

    async def send(self, frame: StdoutFrame | StderrFrame | WatchingFrame) -> None:
        self._writer.write(encode_frame(frame))
        await self._writer.drain()

    async def send_output(self, stream: OutputStream, data: bytes) -> None:
        await self.send(StdoutFrame(data=data) if stream == "stdout" else StderrFrame(data=data))

    def answer(self, outcome: Outcome) -> None:
        self._writer.write(encode_frame(outcome))


@dataclass(frozen=True)
class _Served:
    podman_runner: PodmanRunner
    find_capacity: Callable[[], Memory | None]
    registries: Registries


async def _serve_connection(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter, served: _Served
) -> None:
    """Answer the request once whatever happens, cancellation included, then close the
    connection; a failure ends only this connection."""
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
    with contextlib.suppress(OSError):
        await writer.drain()
    writer.close()
    with contextlib.suppress(OSError):
        await writer.wait_closed()


async def _answer(connection: _Connection, served: _Served) -> Outcome | None:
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
    capacity = await asyncio.to_thread(find_capacity)
    if capacity is None:
        return FailedFrame(message="the runner can't tell how much memory it can give")
    return CapacityFrame(memory_mb=capacity.megabytes)


async def _dispatch(request: Request, connection: _Connection, served: _Served) -> Outcome | None:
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
            | MemoryUseRequest()
            | CpuUseRequest()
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
    try:
        plan = check_registry_plan(RegistryPlan(request.mirrors, request.blocked))
    except ValueError as error:
        return RefusedFrame(reason=str(error))
    return await _write_registries(render_registry_plan(plan), registries)


async def _write_registries(text: str, registries: Registries) -> Outcome:
    match registries:
        case RemoteRegistries():
            return RefusedFrame(reason=REMOTE_REGISTRIES)
        case LocalRegistries(path=path):
            try:
                await asyncio.to_thread(_write_drop_in, path, text)
            except OSError as error:
                return FailedFrame(message=f"Can't write {path}: {word_os_error(error)}")
            return DoneFrame()
        case _:
            assert_never(registries)


def _write_drop_in(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_whole(path, text, READABLE_FILE)


async def _answer_found(
    request: ProcessesRequest
    | GatewayRequest
    | CapacityRequest
    | ListRequest
    | MemoryUseRequest
    | CpuUseRequest
    | ConfigureRegistriesRequest,
    served: _Served,
) -> Outcome:
    podman_runner = served.podman_runner
    match request:
        case ListRequest() | ProcessesRequest() | MemoryUseRequest() | CpuUseRequest():
            return await _answer_container(request, podman_runner)
        case GatewayRequest():
            return await _answer_gateway(request, podman_runner)
        case CapacityRequest() | ConfigureRegistriesRequest():
            return await _answer_host(request, served)
        case _:
            assert_never(request)


async def _answer_container(
    request: ListRequest | ProcessesRequest | MemoryUseRequest | CpuUseRequest,
    podman_runner: PodmanRunner,
) -> Outcome:
    match request:
        case ListRequest(labels=labels):
            return ContainersFrame(containers=tuple(await podman_runner.list_containers(labels)))
        case ProcessesRequest(container_id=container_id, parents=parents):
            return _build_processes_frame(await podman_runner.list_processes(container_id), parents)
        case MemoryUseRequest(container_id=container_id):
            return _build_memory_use_frame(await podman_runner.read_memory_use(container_id))
        case CpuUseRequest(container_id=container_id):
            usage = await podman_runner.read_cpu_use(container_id)
            return CpuUseFrame(usage_usec=count_usec(usage))
        case _:
            assert_never(request)


async def _answer_host(
    request: CapacityRequest | ConfigureRegistriesRequest, served: _Served
) -> Outcome:
    match request:
        case CapacityRequest():
            return await _answer_capacity(served.find_capacity)
        case ConfigureRegistriesRequest():
            return await _configure_registries(request, served.registries)
        case _:
            assert_never(request)


async def _answer_gateway(request: GatewayRequest, podman_runner: PodmanRunner) -> Outcome:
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
    match request:
        case BuildRequest():
            spec = BuildSpec(
                request.context,
                request.dockerfile,
                request.target,
                request.labels,
                request.network,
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


def _build_processes_frame(
    identities: frozenset[ProcessIdentity], parents: ProcessParents = "unlisted"
) -> ProcessesFrame:
    return ProcessesFrame(
        processes=tuple(
            WireProcess(
                pid=identity.pid,
                start_ticks=identity.start_ticks,
                command=identity.command,
                parent_pid=identity.parent_pid if parents == "listed" else None,
            )
            for identity in sorted(identities, key=lambda identity: identity.pid)
        )
    )


def _build_memory_use_frame(peaks: MemoryPeaks) -> MemoryUseFrame:
    return MemoryUseFrame(
        highest_anon_bytes=peaks.anon.bytes,
        highest_swap_bytes=peaks.swap.bytes,
        times_at_limit=peaks.times_at_limit,
    )


def _build_spec(request: WireSpec) -> ContainerSpec:
    return ContainerSpec(
        image=request.image,
        user=request.user,
        binds=request.binds,
        env=request.env,
        network=request.network,
        memory=None if request.memory_mb is None else convert_megabytes(request.memory_mb),
        labels=request.labels,
        identity=request.identity,
        home_files=request.home_files,
        kind=request.kind,
        test_access=request.test_access,
        tmp_size=None if request.tmp_mb is None else convert_megabytes(request.tmp_mb),
    )


async def _run_exec(
    request: ExecRequest, connection: _Connection, podman_runner: PodmanRunner
) -> Outcome | None:
    async with _start_exec(request, podman_runner) as watched:
        if request.memory_watch == "watched":
            await connection.send(WatchingFrame())
        return await _carry_session(watched, connection)


@contextlib.asynccontextmanager
async def _start_exec(
    request: ExecRequest, podman_runner: PodmanRunner
) -> AsyncIterator[WatchedProcess]:
    arguments = (request.container_id, request.command, request.cwd, request.env)
    if request.memory_watch == "watched":
        async with podman_runner.watch_exec(*arguments) as watched:
            yield watched
        return
    async with podman_runner.exec(*arguments) as process:
        yield WatchedProcess(process, _read_exited)


async def _read_exited() -> ProcessEnding:
    return "exited"


async def _carry_session(
    watched: WatchedProcess, connection: _Connection
) -> ExitedFrame | RefusedFrame | None:
    process = watched.process
    finished = asyncio.create_task(_finish(watched, connection))
    incoming = asyncio.create_task(_take_frames(process, connection))
    try:
        await asyncio.wait({finished, incoming}, return_when=asyncio.FIRST_COMPLETED)
        if finished.done():
            return finished.result()
        return incoming.result()
    finally:
        await stop_all({finished, incoming})


async def _finish(watched: WatchedProcess, connection: _Connection) -> ExitedFrame:
    process = watched.process
    assert process.stdout is not None
    assert process.stderr is not None
    await asyncio.gather(
        _pump(process.stdout, connection, StdoutFrame),
        _pump(process.stderr, connection, StderrFrame),
    )
    status = await process.wait()
    return ExitedFrame(status=status, ending=await watched.read_ending())


async def _pump(
    stream: asyncio.StreamReader,
    connection: _Connection,
    frame: type[StdoutFrame] | type[StderrFrame],
) -> None:
    while chunk := await stream.read(CHUNK):
        await connection.send(frame(data=chunk))


async def _take_frames(
    process: asyncio.subprocess.Process, connection: _Connection
) -> RefusedFrame | None:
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
