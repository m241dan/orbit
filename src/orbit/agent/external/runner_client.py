"""The runner's client: the ``HabitatRuntime`` over ``orbit runner``'s Unix socket, one
connection a request, an ``exec`` session's frames turned into a process's streams, its exit
status and the signals sent to it, and a build's frames into lines of its output."""

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable, Collection, Mapping, Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

from orbit.agent.application.ports import (
    ASYNCIO_STREAM_LIMIT,
    ContainerInfo,
    RuntimeFailed,
    StartedContainer,
    StartedPod,
)
from orbit.agent.domain.containers import (
    BuildSpec,
    ContainerSpec,
    NetworkPolicy,
    RunNetwork,
)
from orbit.agent.domain.memory import Memory, convert_megabytes
from orbit.agent.domain.registries_conf import RegistryPlan
from orbit.agent.domain.runner_networks import GatewayTarget
from orbit.agent.domain.stray_processes import ProcessIdentity
from orbit.agent.external.gateway_wire import encode_egress, encode_mirrors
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
    WireBind,
    WireRunNetwork,
    WireSpec,
    describe_invalid,
    encode_frame,
    parse_runner_frame,
)
from orbit.execution.cancelling import stop_all

END_WAIT = 10
"""Seconds leaving a command's block waits, at most, for the runner to say it has killed the
command."""


class RunnerClient:
    """The habitat runtime ``orbit runner`` serves on the Unix socket at ``socket_path``, a
    build's output handed on in lines of up to ``limit`` bytes."""

    def __init__(self, socket_path: Path, limit: int = ASYNCIO_STREAM_LIMIT) -> None:
        self._socket_path = socket_path
        self._limit = limit

    async def start(self, spec: ContainerSpec) -> StartedContainer:
        """Start a container from ``spec`` and return it, with its address on its workspace's
        run network.

        Raises ``RuntimeFailed`` when the runner refuses it, fails or doesn't answer.
        """
        request = StartRequest(request="start", **dict(_build_wire_spec(spec)))
        started = await self._ask(request, StartedFrame)
        return StartedContainer(started.container_id, started.address)

    async def start_pod(
        self, specs: Sequence[ContainerSpec], labels: Mapping[str, str]
    ) -> StartedPod:
        """Start a pod labelled ``labels``, on no network, holding a container from each of
        ``specs``, and return it.

        Raises ``RuntimeFailed`` when the runner refuses it, fails or doesn't answer.
        """
        request = StartPodRequest(
            request="start_pod",
            specs=tuple(_build_wire_spec(spec) for spec in specs),
            labels=dict(labels),
        )
        started = await self._ask(request, StartedPodFrame)
        return StartedPod(started.pod_id, started.container_ids)

    async def stop_pod(self, pod_id: str) -> None:
        """Remove the runner's pod ``pod_id`` and its containers, killing what runs in them.

        Raises ``RuntimeFailed`` when the runner refuses it, fails or doesn't answer.
        """
        await self._ask(StopPodRequest(request="stop_pod", pod_id=pod_id), DoneFrame)

    @contextlib.asynccontextmanager
    async def spawn(
        self,
        container_id: str,
        command: Sequence[str],
        cwd: str,
        env: Mapping[str, str],
        limit: int = ASYNCIO_STREAM_LIMIT,
    ) -> AsyncIterator[RunnerProcess]:
        """``command`` running in the runner's container ``container_id``, in ``cwd`` with the
        variables ``env``, its streams reading lines of up to ``limit`` bytes; leaving the block
        while it runs ends the session, which the runner answers by killing it, and waits a
        while for the runner to close the connection.

        Raises ``RuntimeFailed`` when the runner doesn't answer; the process's ``wait`` and
        ``communicate`` raise it when the runner refuses or fails the command.
        """
        reader, writer = await self._connect()
        try:
            request = ExecRequest(
                request="exec",
                container_id=container_id,
                command=tuple(command),
                cwd=cwd,
                env=dict(env),
            )
            writer.write(encode_frame(request))
            process = RunnerProcess(reader, writer, self._socket_path, limit)
            try:
                yield process
            finally:
                await process.end()
        finally:
            writer.close()

    async def stop(self, container_id: str) -> None:
        """Remove the runner's container ``container_id``, killing what runs in it.

        Raises ``RuntimeFailed`` when the runner refuses it, fails or doesn't answer.
        """
        await self._ask(StopRequest(request="stop", container_id=container_id), DoneFrame)

    async def list_containers(self, labels: Mapping[str, str]) -> list[ContainerInfo]:
        """The runner's containers carrying every one of ``labels``.

        Raises ``RuntimeFailed`` when the runner refuses it, fails or doesn't answer.
        """
        answer = await self._ask(ListRequest(request="list", labels=dict(labels)), ContainersFrame)
        return [
            ContainerInfo(container.id, container.image, container.labels, container.state)
            for container in answer.containers
        ]

    async def prune(self, labels: Mapping[str, str]) -> None:
        """Remove every one of the runner's pods and containers carrying every one of
        ``labels``.

        Raises ``RuntimeFailed`` when the runner refuses it, fails or doesn't answer.
        """
        await self._ask(PruneRequest(request="prune", labels=dict(labels)), DoneFrame)

    async def list_processes(self, container_id: str) -> frozenset[ProcessIdentity]:
        """Every process in the runner's container ``container_id``, each by its pid and start
        time.

        Raises ``RuntimeFailed`` when the runner refuses it, as for a container that isn't its
        own, fails or doesn't answer.
        """
        request = ProcessesRequest(request="processes", container_id=container_id)
        answer = await self._ask(request, ProcessesFrame)
        return frozenset(
            ProcessIdentity(process.pid, process.start_ticks) for process in answer.processes
        )

    async def build(self, spec: BuildSpec, on_line: Callable[[str], None]) -> str:
        """Build the image ``spec`` asks for, calling ``on_line`` with each line of the build's
        output as it comes, and return the image's id.

        Raises ``RuntimeFailed`` when the runner refuses it, fails it, with Podman's last
        lines, or doesn't answer.
        """
        request = BuildRequest(
            request="build",
            context=spec.context,
            dockerfile=spec.dockerfile,
            target=spec.target,
            labels=dict(spec.labels),
            network=_build_wire_network(spec.network),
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
        """Build the agent slice from ``tools_image`` onto ``habitat_image``, labelled
        ``labels``, calling ``on_line`` with each line of the build's output as it comes, and
        return the image's id.

        Raises ``RuntimeFailed`` when the runner refuses it, fails it, with Podman's last
        lines, or doesn't answer.
        """
        request = AddSliceRequest(
            request="add_slice",
            habitat_image=habitat_image,
            tools_image=tools_image,
            labels=dict(labels),
        )
        return await self._ask_built(request, on_line)

    async def remove_images(self, workspace_id: str, keep: Collection[str]) -> frozenset[str]:
        """Remove the runner's images of the workspace ``workspace_id``, but those whose ids
        are among ``keep`` and those they're built on, and return the ids of those removed,
        one gone already among them; one a container uses stays.

        Raises ``RuntimeFailed`` when the runner refuses it, fails a removal or doesn't answer.
        """
        request = RemoveImagesRequest(
            request="remove_images", workspace_id=workspace_id, keep=tuple(sorted(keep))
        )
        answer = await self._ask(request, RemovedFrame)
        return frozenset(answer.image_ids)

    async def remove_network(self, workspace_id: str) -> None:
        """Remove the runner's run network of the workspace ``workspace_id``, having
        disconnected its gateway from it; one gone already counts as removed, and one a
        container other than the gateway is on stays.

        Raises ``RuntimeFailed`` when the runner refuses it, fails the removal or doesn't
        answer.
        """
        request = RemoveNetworkRequest(request="remove_network", workspace_id=workspace_id)
        await self._ask(request, DoneFrame)

    async def ensure_gateway(self, target: GatewayTarget) -> str:
        """The MCP URL runs on ``target``'s workspace's run network reach orbit at, through the
        runner's gateway relaying to ``orbit serve`` at its upstream, which the runner starts or
        readies as it needs, its proxy letting them reach what ``target`` allows.

        Raises ``RuntimeFailed`` when the runner refuses it, as when it runs no gateway, fails
        or doesn't answer.
        """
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
        """The memory the runner can give containers.

        Raises ``RuntimeFailed`` when the runner fails to find it or doesn't answer.
        """
        answer = await self._ask(CapacityRequest(request="capacity"), CapacityFrame)
        return convert_megabytes(answer.memory_mb)

    async def configure_registries(self, plan: RegistryPlan) -> None:
        """Have the runner render ``plan`` as its Podman's ``registries.conf.d`` drop-in and
        write it.

        Raises ``RuntimeFailed`` when the runner refuses it, as when it names what isn't a
        registry or the runner reaches a remote Podman, fails to write it or doesn't answer.
        """
        request = ConfigureRegistriesRequest(
            request="configure_registries", mirrors=dict(plan.mirrors), blocked=plan.blocked
        )
        await self._ask(request, DoneFrame)

    async def _ask_built(
        self, request: BuildRequest | AddSliceRequest, on_line: Callable[[str], None]
    ) -> str:
        """The id of the image the runner builds for ``request``, on a connection of its own,
        each line of the build's output handed to ``on_line`` as it comes.

        Raises ``RuntimeFailed`` when it answers with a refusal, a failure or anything else,
        or doesn't answer.
        """
        reader, writer = await self._connect()
        try:
            writer.write(encode_frame(request))
            frame = await _follow_build(reader, self._socket_path, _Lines(on_line, self._limit))
        finally:
            writer.close()
        if isinstance(frame, BuiltFrame):
            return frame.image_id
        raise _fail(frame, self._socket_path, "before the build ended")

    async def _ask[T: BaseModel](self, request: BaseModel, expected: type[T]) -> T:
        """The runner's ``expected`` answer to ``request``, on a connection of its own.

        Raises ``RuntimeFailed`` when it answers with a refusal, a failure or anything else,
        or doesn't answer.
        """
        reader, writer = await self._connect()
        try:
            writer.write(encode_frame(request))
            frame = await _read_frame(reader, self._socket_path)
        finally:
            writer.close()
        if isinstance(frame, expected):
            return frame
        raise _fail(frame, self._socket_path, "without answering")

    async def _connect(self) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        """A new connection to the runner.

        Raises ``RuntimeFailed`` when nothing accepts it at the socket's path.
        """
        try:
            return await asyncio.open_unix_connection(str(self._socket_path), limit=MAX_LINE)
        except OSError as error:
            raise RuntimeFailed(
                f"The runner isn't answering at {self._socket_path}: {error.strerror or error}"
            ) from None


class _FrameInput:
    """A command's stdin, written as ``stdin`` frames on ``writer`` and ended with a
    ``close_stdin`` frame."""

    def __init__(self, writer: asyncio.StreamWriter) -> None:
        self._writer = writer
        self._closed = False

    def write(self, data: bytes) -> None:
        """Send ``data`` to the command, in frames of at most ``CHUNK`` bytes; nothing once
        closed."""
        if self._closed:
            return
        for start in range(0, len(data), CHUNK):
            frame = StdinFrame(frame="stdin", data=bytes(data[start : start + CHUNK]))
            self._writer.write(encode_frame(frame))

    async def drain(self) -> None:
        """Wait until what was written can be sent on."""
        await self._writer.drain()

    def close(self) -> None:
        """End the command's stdin, once."""
        if not self._closed:
            self._closed = True
            self._writer.write(encode_frame(CloseStdinFrame(frame="close_stdin")))


class _FrameFlow(asyncio.ReadTransport):
    """The flow control of a stream fed from frames: the transport its ``StreamReader`` pauses
    while more than twice its limit waits unread and resumes once its reader drains it, which
    holds back reading the frames until then; released for good once the session ends."""

    def __init__(self) -> None:
        super().__init__()
        self._room = asyncio.Event()
        self._room.set()
        self._control: Literal["holding", "released"] = "holding"

    def pause_reading(self) -> None:
        """Hold back reading frames, unless released."""
        if self._control == "holding":
            self._room.clear()

    def resume_reading(self) -> None:
        """Read frames again."""
        self._room.set()

    def release(self) -> None:
        """Read frames from now on, however much waits unread."""
        self._control = "released"
        self._room.set()

    async def wait_for_room(self) -> None:
        """Return once frames may be read."""
        await self._room.wait()


def _make_stream(limit: int) -> tuple[asyncio.StreamReader, _FrameFlow]:
    """A stream reading lines of up to ``limit`` bytes, and the flow control it holds back."""
    stream = asyncio.StreamReader(limit)
    flow = _FrameFlow()
    stream.set_transport(flow)
    return stream, flow


class RunnerProcess:
    """A command the runner on ``socket_path`` runs for an ``exec`` session, whose frames
    ``reader`` and ``writer`` carry: a ``RunningProcess`` whose stdin, stdout and stderr are
    always piped, its streams reading lines of up to ``limit`` bytes. Reading frames waits
    while more than twice that of the stream a frame fed waits unread, so the runner, and the
    command's pipe behind it, are held back too."""

    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        socket_path: Path,
        limit: int = ASYNCIO_STREAM_LIMIT,
    ) -> None:
        self.stdin = _FrameInput(writer)
        self.stdout, self._stdout_flow = _make_stream(limit)
        self.stderr, self._stderr_flow = _make_stream(limit)
        self.returncode: int | None = None
        self._writer = writer
        self._following = asyncio.create_task(self._follow(reader, socket_path))

    async def wait(self) -> int:
        """The command's exit status, once it exits.

        Raises ``RuntimeFailed`` when the runner refused or failed it, or the session ended
        without its status.
        """
        return await asyncio.shield(self._following)

    async def communicate(self) -> tuple[bytes, bytes]:
        """Everything the command writes to its stdout and its stderr until it exits, its stdin
        closed.

        Raises ``RuntimeFailed`` as :meth:`wait` does.
        """
        self.stdin.close()
        output, errors = await asyncio.gather(self.stdout.read(), self.stderr.read())
        await self.wait()
        return output, errors

    def send_signal(self, signal: int) -> None:
        """Send the command the signal numbered ``signal``.

        Raises ``ValueError`` when it isn't one the runner forwards.
        """
        self._writer.write(encode_frame(SignalFrame(frame="signal", number=signal)))

    async def end(self) -> None:
        """End the session if the command still runs, which the runner answers by killing it,
        and wait up to ``END_WAIT`` seconds for the runner to close the connection, reading on
        whatever waits unread."""
        self._stdout_flow.release()
        self._stderr_flow.release()
        if not self._following.done():
            with contextlib.suppress(OSError):
                self._writer.write_eof()
            await asyncio.wait({self._following}, timeout=END_WAIT)
        await stop_all({self._following})

    async def _follow(self, reader: asyncio.StreamReader, socket_path: Path) -> int:
        """Feed the command's output from the runner's frames on ``reader`` to its streams
        until the runner sends its exit status, returning it.

        Raises ``RuntimeFailed`` when the runner sends a refusal, a failure, anything else, or
        nothing more.
        """
        try:
            while (
                status := self._take(await _read_frame(reader, socket_path), socket_path)
            ) is None:
                await self._stdout_flow.wait_for_room()
                await self._stderr_flow.wait_for_room()
            self.returncode = status
            return status
        finally:
            self.stdout.feed_eof()
            self.stderr.feed_eof()

    def _take(self, frame: RunnerFrame | None, socket_path: Path) -> int | None:
        """The exit status ``frame`` carries, or none once its output is fed to the command's
        stream.

        Raises ``RuntimeFailed`` when it's neither, as from the runner on ``socket_path``.
        """
        match frame:
            case StdoutFrame(data=data):
                self.stdout.feed_data(data)
                return None
            case StderrFrame(data=data):
                self.stderr.feed_data(data)
                return None
            case ExitedFrame(status=status):
                return status
            case _:
                raise _fail(frame, socket_path, "before the command exited")


class _Lines:
    """A build's output cut into lines for ``on_line``, its stdout's and its stderr's apart, a
    line longer than ``limit`` bytes handed on in pieces of that length."""

    def __init__(self, on_line: Callable[[str], None], limit: int) -> None:
        self._on_line = on_line
        self._limit = limit
        self._pending = {"stdout": bytearray(), "stderr": bytearray()}

    def feed(self, stream: Literal["stdout", "stderr"], data: bytes) -> None:
        """Hand on each line ``data`` ends in ``stream``, keeping the rest for later."""
        pending = self._pending[stream]
        pending.extend(data)
        *lines, rest = pending.split(b"\n")
        rest_pieces = self._cut(rest)
        for piece in (*(piece for line in lines for piece in self._cut(line)), *rest_pieces[:-1]):
            self._on_line(piece.decode(errors="replace"))
        pending[:] = rest_pieces[-1]

    def flush(self) -> None:
        """Hand on what's left of each stream, a last line with no newline."""
        for pending in self._pending.values():
            if pending:
                self._on_line(pending.decode(errors="replace"))
            pending.clear()

    def _cut(self, line: bytearray) -> list[bytearray]:
        """``line`` in pieces of at most the limit, one empty piece when it's empty."""
        return [
            line[start : start + self._limit] for start in range(0, len(line) or 1, self._limit)
        ]


async def _follow_build(
    reader: asyncio.StreamReader, socket_path: Path, lines: _Lines
) -> RunnerFrame | None:
    """The frame ending the build the runner on ``socket_path`` reports on ``reader``, or none
    when it closed the connection first, its output handed to ``lines`` until then.

    Raises ``RuntimeFailed`` when it sends what isn't a frame or the connection is lost.
    """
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
    """The next frame the runner on ``socket_path`` sends on ``reader``; none once it has
    closed the connection.

    Raises ``RuntimeFailed`` when it sends what isn't a frame or the connection is lost.
    """
    try:
        line = await reader.readline()
        return parse_runner_frame(line) if line else None
    except ValidationError as error:
        raise RuntimeFailed(
            f"The runner at {socket_path} sent what isn't one of its frames:"
            f" {describe_invalid(error)}"
        ) from None
    except (OSError, ValueError) as error:
        raise RuntimeFailed(f"Lost the runner at {socket_path}: {error}") from None


def _fail(frame: RunnerFrame | None, socket_path: Path, when: str) -> RuntimeFailed:
    """The failure of a request the runner on ``socket_path`` answered with ``frame``, which
    isn't the answer it asked for, or that the runner closed ``when``, with no frame."""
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
    """``spec`` as a ``start`` or ``start_pod`` request carries it."""
    return WireSpec(
        image=spec.image,
        user=spec.user,
        binds=tuple(
            WireBind(source=bind.source, target=bind.target, mode=bind.mode) for bind in spec.binds
        ),
        env=dict(spec.env),
        network=_build_wire_network(spec.network),
        memory_mb=None if spec.memory is None else spec.memory.megabytes,
        labels=dict(spec.labels),
        identity=spec.identity,
        home_files=dict(spec.home_files),
        kind=spec.kind,
        test_access=spec.test_access,
    )


def _build_wire_network[Policy: NetworkPolicy](
    network: Policy | RunNetwork,
) -> Policy | WireRunNetwork:
    """``network`` as a ``start`` or ``build`` request names it."""
    if isinstance(network, RunNetwork):
        return WireRunNetwork(workspace_id=network.workspace_id)
    return network
