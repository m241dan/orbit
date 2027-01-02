import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable, Collection, Mapping, Sequence
from datetime import timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

from orbit.agent.application.ports import (
    MAX_STREAM_BUFFER_BYTES,
    PLAIN_READING,
    ContainerInfo,
    ProcessReading,
    RuntimeFailed,
    StartedContainer,
    StartedPod,
)
from orbit.agent.domain.cgroup_cpu import MICROSECOND
from orbit.agent.domain.cgroup_memory import MemoryPeaks, ProcessEnding
from orbit.agent.domain.containers import (
    BuildSpec,
    ContainerSpec,
)
from orbit.agent.domain.memory import Memory, convert_megabytes
from orbit.agent.domain.registries_conf import RegistryPlan
from orbit.agent.domain.runner_networks import GatewayTarget
from orbit.agent.domain.stray_processes import ProcessIdentity
from orbit.agent.external.gateway_wire import encode_egress, encode_mirrors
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
    ProcessesFrame,
    ProcessesRequest,
    PruneRequest,
    RefusedFrame,
    RemovedFrame,
    RemoveImagesRequest,
    RemoveNetworkRequest,
    RunnerFrame,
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
    WireSpec,
    describe_invalid,
    encode_frame,
    is_refused_for_memory_watch,
    is_refused_for_parents,
    parse_runner_frame,
)
from orbit.execution.cancelling import stop_all
from orbit.wording import word_error, word_os_error

END_WAIT = 10


class RunnerClient:
    def __init__(self, socket_path: Path, limit: int = MAX_STREAM_BUFFER_BYTES) -> None:
        self._socket_path = socket_path
        self._limit = limit

    async def start(self, spec: ContainerSpec) -> StartedContainer:
        request = StartRequest(request="start", **dict(_build_wire_spec(spec)))
        started = await self._ask(request, StartedFrame)
        return StartedContainer(started.container_id, started.address)

    async def start_pod(
        self, specs: Sequence[ContainerSpec], labels: Mapping[str, str]
    ) -> StartedPod:
        request = StartPodRequest(
            request="start_pod",
            specs=tuple(_build_wire_spec(spec) for spec in specs),
            labels=dict(labels),
        )
        started = await self._ask(request, StartedPodFrame)
        return StartedPod(started.pod_id, started.container_ids)

    async def stop_pod(self, pod_id: str) -> None:
        await self._ask(StopPodRequest(request="stop_pod", pod_id=pod_id), DoneFrame)

    @contextlib.asynccontextmanager
    async def spawn(
        self,
        container_id: str,
        command: Sequence[str],
        cwd: str,
        env: Mapping[str, str],
        reading: ProcessReading = PLAIN_READING,
    ) -> AsyncIterator[RunnerProcess]:
        request = ExecRequest(
            request="exec",
            container_id=container_id,
            command=tuple(command),
            cwd=cwd,
            env=dict(env),
            memory_watch=reading.memory_watch,
        )
        reader, writer = await self._open_exec(request)
        try:
            process = RunnerProcess(reader, writer, self._socket_path, reading.limit)
            try:
                yield process
            finally:
                await process.end()
        finally:
            writer.close()

    async def _open_exec(
        self, request: ExecRequest
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        """Send ``request`` on a new connection, once its watch is accepted when it asks for one,
        and unwatched when a runner a version older refuses the watch."""
        reader, writer = await self._connect()
        writer.write(encode_frame(request))
        if request.memory_watch == "unwatched":
            return reader, writer
        try:
            frame = await _read_frame(reader, self._socket_path)
        except BaseException:
            writer.close()
            raise
        if isinstance(frame, WatchingFrame):
            return reader, writer
        writer.close()
        if isinstance(frame, RefusedFrame) and is_refused_for_memory_watch(frame.reason):
            return await self._open_exec(request.model_copy(update={"memory_watch": "unwatched"}))
        raise _fail(frame, self._socket_path, "before the command started")

    async def stop(self, container_id: str) -> None:
        await self._ask(StopRequest(request="stop", container_id=container_id), DoneFrame)

    async def list_containers(self, labels: Mapping[str, str]) -> list[ContainerInfo]:
        answer = await self._ask(ListRequest(request="list", labels=dict(labels)), ContainersFrame)
        return list(answer.containers)

    async def prune(self, labels: Mapping[str, str]) -> None:
        await self._ask(PruneRequest(request="prune", labels=dict(labels)), DoneFrame)

    async def list_processes(self, container_id: str) -> frozenset[ProcessIdentity]:
        request = ProcessesRequest(request="processes", container_id=container_id, parents="listed")
        answer = await self._ask_processes(request)
        return frozenset(
            ProcessIdentity(process.pid, process.start_ticks, process.command, process.parent_pid)
            for process in answer.processes
        )

    async def read_memory_use(self, container_id: str) -> MemoryPeaks:
        request = MemoryUseRequest(request="memory_use", container_id=container_id)
        answer = await self._ask(request, MemoryUseFrame)
        return MemoryPeaks(
            anon=Memory(answer.highest_anon_bytes),
            swap=Memory(answer.highest_swap_bytes),
            times_at_limit=answer.times_at_limit,
        )

    async def read_cpu_use(self, container_id: str) -> timedelta:
        request = CpuUseRequest(request="cpu_use", container_id=container_id)
        answer = await self._ask(request, CpuUseFrame)
        return answer.usage_usec * MICROSECOND

    async def build(self, spec: BuildSpec, on_line: Callable[[str], None]) -> str:
        request = BuildRequest(
            request="build",
            context=spec.context,
            dockerfile=spec.dockerfile,
            target=spec.target,
            labels=dict(spec.labels),
            network=spec.network,
            build_args=dict(spec.build_args),
        )
        return await self._ask_built(request, on_line)

    async def add_slice(
        self,
        habitat_image: str,
        tools_image: str,
        labels: Mapping[str, str],
        on_line: Callable[[str], None],
    ) -> str:
        request = AddSliceRequest(
            request="add_slice",
            habitat_image=habitat_image,
            tools_image=tools_image,
            labels=dict(labels),
        )
        return await self._ask_built(request, on_line)

    async def remove_images(self, workspace_id: str, keep: Collection[str]) -> frozenset[str]:
        request = RemoveImagesRequest(
            request="remove_images", workspace_id=workspace_id, keep=tuple(sorted(keep))
        )
        answer = await self._ask(request, RemovedFrame)
        return frozenset(answer.image_ids)

    async def remove_network(self, workspace_id: str) -> None:
        request = RemoveNetworkRequest(request="remove_network", workspace_id=workspace_id)
        await self._ask(request, DoneFrame)

    async def ensure_gateway(self, target: GatewayTarget) -> str:
        request = GatewayRequest(
            request="gateway",
            upstream_host=target.upstream_host,
            upstream_port=target.upstream_port,
            workspace_id=target.workspace_id,
            allowed=encode_egress(target.egress),
            mirrors=encode_mirrors(target.egress),
            report_token=target.report_token,
        )
        answer = await self._ask(request, GatewayFrame)
        return answer.url

    async def find_capacity(self) -> Memory:
        answer = await self._ask(CapacityRequest(request="capacity"), CapacityFrame)
        return convert_megabytes(answer.memory_mb)

    async def configure_registries(self, plan: RegistryPlan) -> None:
        request = ConfigureRegistriesRequest(
            request="configure_registries", mirrors=dict(plan.mirrors), blocked=plan.blocked
        )
        await self._ask(request, DoneFrame)

    async def _ask_built(
        self, request: BuildRequest | AddSliceRequest, on_line: Callable[[str], None]
    ) -> str:
        reader, writer = await self._connect()
        try:
            writer.write(encode_frame(request))
            frame = await _follow_build(reader, self._socket_path, _Lines(on_line, self._limit))
        finally:
            writer.close()
        if isinstance(frame, BuiltFrame):
            return frame.image_id
        raise _fail(frame, self._socket_path, "before the build ended")

    async def _ask_processes(self, request: ProcessesRequest) -> ProcessesFrame:
        """Ask ``request``, and again without parents when a runner a version older refuses
        them, its processes then having no known parent."""
        frame = await self._read_answer(request)
        if isinstance(frame, ProcessesFrame):
            return frame
        if isinstance(frame, RefusedFrame) and is_refused_for_parents(frame.reason):
            return await self._ask(
                request.model_copy(update={"parents": "unlisted"}), ProcessesFrame
            )
        raise _fail(frame, self._socket_path, "without answering")

    async def _ask[T: BaseModel](self, request: BaseModel, expected: type[T]) -> T:
        frame = await self._read_answer(request)
        if isinstance(frame, expected):
            return frame
        raise _fail(frame, self._socket_path, "without answering")

    async def _read_answer(self, request: BaseModel) -> RunnerFrame | None:
        reader, writer = await self._connect()
        try:
            writer.write(encode_frame(request))
            return await _read_frame(reader, self._socket_path)
        finally:
            writer.close()

    async def _connect(self) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        try:
            return await asyncio.open_unix_connection(str(self._socket_path), limit=MAX_LINE_BYTES)
        except OSError as error:
            raise RuntimeFailed(
                f"The runner isn't answering at {self._socket_path}: {word_os_error(error)}"
            ) from None


class _FrameInput:
    def __init__(self, writer: asyncio.StreamWriter) -> None:
        self._writer = writer
        self._closed = False

    def write(self, data: bytes) -> None:
        if self._closed:
            return
        for start in range(0, len(data), CHUNK):
            frame = StdinFrame(frame="stdin", data=bytes(data[start : start + CHUNK]))
            self._writer.write(encode_frame(frame))

    async def drain(self) -> None:
        await self._writer.drain()

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._writer.write(encode_frame(CloseStdinFrame(frame="close_stdin")))


class _FrameFlow(asyncio.ReadTransport):
    def __init__(self) -> None:
        super().__init__()
        self._room = asyncio.Event()
        self._room.set()
        self._control: Literal["holding", "released"] = "holding"

    def pause_reading(self) -> None:
        if self._control == "holding":
            self._room.clear()

    def resume_reading(self) -> None:
        self._room.set()

    def release(self) -> None:
        self._control = "released"
        self._room.set()

    async def wait_for_room(self) -> None:
        await self._room.wait()


def _make_stream(limit: int) -> tuple[asyncio.StreamReader, _FrameFlow]:
    stream = asyncio.StreamReader(limit)
    flow = _FrameFlow()
    stream.set_transport(flow)
    return stream, flow


class RunnerProcess:
    """A command the runner on ``socket_path`` runs for an ``exec`` session over ``reader`` and
    ``writer``, its streams reading lines of up to ``limit`` bytes; reading frames waits while
    more than twice that waits unread in a stream, holding back the runner and the command."""

    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        socket_path: Path,
        limit: int = MAX_STREAM_BUFFER_BYTES,
    ) -> None:
        self.stdin = _FrameInput(writer)
        self.stdout, self._stdout_flow = _make_stream(limit)
        self.stderr, self._stderr_flow = _make_stream(limit)
        self.returncode: int | None = None
        self.ending: ProcessEnding = "exited"
        self._writer = writer
        self._following = asyncio.create_task(self._follow(reader, socket_path))

    async def wait(self) -> int:
        return await asyncio.shield(self._following)

    async def communicate(self) -> tuple[bytes, bytes]:
        self.stdin.close()
        output, errors = await asyncio.gather(self.stdout.read(), self.stderr.read())
        await self.wait()
        return output, errors

    def send_signal(self, signal: int) -> None:
        """Raises ``ValueError`` when ``signal`` isn't one the runner forwards."""
        self._writer.write(encode_frame(SignalFrame(frame="signal", number=signal)))

    async def end(self) -> None:
        """End the session if the command still runs, which the runner answers by killing it,
        and wait up to ``END_WAIT`` seconds for the runner to close the connection."""
        self._stdout_flow.release()
        self._stderr_flow.release()
        if not self._following.done():
            with contextlib.suppress(OSError):
                self._writer.write_eof()
            await asyncio.wait({self._following}, timeout=END_WAIT)
        await stop_all({self._following})

    async def _follow(self, reader: asyncio.StreamReader, socket_path: Path) -> int:
        try:
            while (
                exited := self._take(await _read_frame(reader, socket_path), socket_path)
            ) is None:
                await self._stdout_flow.wait_for_room()
                await self._stderr_flow.wait_for_room()
            self.returncode, self.ending = exited.status, exited.ending
            return exited.status
        finally:
            self.stdout.feed_eof()
            self.stderr.feed_eof()

    def _take(self, frame: RunnerFrame | None, socket_path: Path) -> ExitedFrame | None:
        match frame:
            case StdoutFrame(data=data):
                self.stdout.feed_data(data)
                return None
            case StderrFrame(data=data):
                self.stderr.feed_data(data)
                return None
            case ExitedFrame():
                return frame
            case _:
                raise _fail(frame, socket_path, "before the command exited")


class _Lines:
    def __init__(self, on_line: Callable[[str], None], limit: int) -> None:
        self._on_line = on_line
        self._limit = limit
        self._pending = {"stdout": bytearray(), "stderr": bytearray()}

    def feed(self, stream: Literal["stdout", "stderr"], data: bytes) -> None:
        pending = self._pending[stream]
        pending.extend(data)
        *lines, rest = pending.split(b"\n")
        rest_pieces = self._cut(rest)
        for piece in (*(piece for line in lines for piece in self._cut(line)), *rest_pieces[:-1]):
            self._on_line(piece.decode(errors="replace"))
        pending[:] = rest_pieces[-1]

    def flush(self) -> None:
        for pending in self._pending.values():
            if pending:
                self._on_line(pending.decode(errors="replace"))
            pending.clear()

    def _cut(self, line: bytearray) -> list[bytearray]:
        return [
            line[start : start + self._limit] for start in range(0, len(line) or 1, self._limit)
        ]


async def _follow_build(
    reader: asyncio.StreamReader, socket_path: Path, lines: _Lines
) -> RunnerFrame | None:
    while True:
        frame = await _read_frame(reader, socket_path)
        match frame:
            case StdoutFrame(data=data):
                lines.feed("stdout", data)
            case StderrFrame(data=data):
                lines.feed("stderr", data)
            case _:
                lines.flush()
                return frame


async def _read_frame(reader: asyncio.StreamReader, socket_path: Path) -> RunnerFrame | None:
    try:
        line = await reader.readline()
        return parse_runner_frame(line) if line else None
    except ValidationError as error:
        raise RuntimeFailed(
            f"The runner at {socket_path} sent what isn't one of its frames:"
            f" {describe_invalid(error)}"
        ) from None
    except (OSError, ValueError) as error:
        raise RuntimeFailed(f"Lost the runner at {socket_path}: {word_error(error)}") from None


def _fail(frame: RunnerFrame | None, socket_path: Path, when: str) -> RuntimeFailed:
    match frame:
        case RefusedFrame(reason=reason):
            return RuntimeFailed(f"The runner refused: {reason}")
        case FailedFrame(message=message):
            return RuntimeFailed(f"The runner couldn't carry out the request: {message}")
        case None:
            return RuntimeFailed(f"The runner at {socket_path} closed the connection {when}")
        case _:
            return RuntimeFailed(f"The runner answered with an unexpected {frame.frame} frame")


def _build_wire_spec(spec: ContainerSpec) -> WireSpec:
    return WireSpec(
        image=spec.image,
        user=spec.user,
        binds=spec.binds,
        env=dict(spec.env),
        network=spec.network,
        memory_mb=None if spec.memory is None else spec.memory.megabytes,
        labels=dict(spec.labels),
        identity=spec.identity,
        home_files=dict(spec.home_files),
        kind=spec.kind,
        test_access=spec.test_access,
        tmp_mb=None if spec.tmp_size is None else spec.tmp_size.megabytes,
    )
