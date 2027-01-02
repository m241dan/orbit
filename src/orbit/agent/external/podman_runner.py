import asyncio
import contextlib
import os
import signal
import sys
import tempfile
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from functools import partial
from ipaddress import IPv4Network
from pathlib import Path
from typing import Literal, Protocol, assert_never

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from orbit.agent.application.ports import ContainerInfo, StartedContainer, StartedPod
from orbit.agent.domain.cgroup_cpu import CpuUnread, parse_cpu_stat
from orbit.agent.domain.cgroup_memory import (
    MEMORY_SAMPLE_INTERVAL,
    NO_PEAKS,
    MemoryEvents,
    MemoryPeaks,
    ProcessEnding,
    fold_memory_sample,
    parse_memory_events,
    parse_memory_sample,
    tell_ending,
)
from orbit.agent.domain.containers import BuildSpec, ContainerSpec, Network, RunNetwork
from orbit.agent.domain.egress import GatewayAllowances, NetworkEgress
from orbit.agent.domain.inherited_env import (
    PODMAN_DROPPED_VARIABLES,
    InheritedVariables,
    inherit_variables,
)
from orbit.agent.domain.runner_checks import Removal, RunnerRefused, read_removal, refuse_first
from orbit.agent.domain.runner_networks import (
    GATEWAY_LABEL,
    NETWORK_NOT_FOUND_MESSAGE,
    GatewayConnect,
    GatewayReady,
    GatewaySettings,
    GatewayStart,
    GatewayStep,
    GatewayTarget,
    ListedGateway,
    ListedNetwork,
    NetworkClash,
    NetworkInUse,
    NetworkUser,
    SubnetsExhausted,
    add_gateway_host,
    allow_known_network,
    build_address_arguments,
    build_allow_write_arguments,
    build_gateway_list_arguments,
    build_gateway_run_arguments,
    build_gateway_url,
    build_network_connect_arguments,
    build_network_create_arguments,
    build_network_disconnect_arguments,
    build_network_list_arguments,
    build_network_remove_arguments,
    build_network_users_arguments,
    check_gateway,
    choose_gateway_step,
    choose_network_creations,
    choose_network_detach,
    drop_allowance,
    find_allowed_subnet,
    find_run_network_reasons,
    find_run_subnet,
    name_gateway,
    name_run_network,
    put_allowance,
    read_address,
)
from orbit.agent.domain.runner_rules import (
    BUILD_ATTEMPTS,
    FORWARDED_SIGNALS,
    IMAGE_ID_PREFIX,
    IMAGE_NOT_KNOWN_MESSAGE,
    ContainerStart,
    ListedImage,
    OwnedKind,
    PodmanForTests,
    PodMemberStart,
    StartPlace,
    StatsUnreadable,
    build_build_arguments,
    build_cpu_stat_arguments,
    build_exec_arguments,
    build_home_file_arguments,
    build_image_list_arguments,
    build_image_remove_arguments,
    build_list_arguments,
    build_memory_events_arguments,
    build_memory_sample_arguments,
    build_own_arguments,
    build_owner_arguments,
    build_pod_start,
    build_processes_arguments,
    build_remove_arguments,
    build_signal_arguments,
    build_signal_slots,
    build_slice_dockerfile,
    build_start_arguments,
    build_user_arguments,
    build_wrapped_command,
    can_retry_build,
    check_exec,
    check_image_build,
    check_image_user,
    check_pod,
    check_slice,
    check_spec,
    check_test_access,
    choose_removable_images,
    find_build_retry_wait,
    grant_test_access,
    list_test_sources,
    parse_process_stats,
    select_own,
    word_build_failure,
    word_build_retry,
    word_not_own,
)
from orbit.agent.domain.stray_processes import ProcessIdentity
from orbit.agent.external.gateway_wire import encode_allowances
from orbit.agent.external.processes import GroupStop, spawned, start_failure
from orbit.agent.external.runner_wire import CHUNK
from orbit.execution import ignore_change
from orbit.execution.keyed_jobs import KeyedJobs
from orbit.execution.sleeping import Sleep, sleep_for
from orbit.tracing import current_span, no_span
from orbit.tracing.names import AttributeKey, SpanEventName

PID_DIRECTORY = "/tmp"

FAILURE_TAIL = 4096

OutputStream = Literal["stdout", "stderr"]

OutputSink = Callable[[OutputStream, bytes], Awaitable[None]]


_SIGNAL_FORWARDING_RELAY_SCRIPT = """\
import signal, subprocess, sys
def split(rest):
    count = int(rest[0])
    return rest[1:1 + count], rest[1 + count:]
caught, rest = split(sys.argv[1:])
podman, rest = split(rest)
before, rest = split(rest)
after, arguments = split(rest)
def forward(number, frame):
    subprocess.run(
        [*podman, *before, str(number), *after],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
for number in caught:
    signal.signal(int(number), forward)
try:
    client = subprocess.Popen([*podman, *arguments])
except OSError as error:
    sys.stderr.write(f"Could not start {podman[0]!r}: {error.strerror or error}\\n")
    sys.exit(127)
status = client.wait()
sys.exit(128 - status if status < 0 else status)
"""


class ContainerRefused(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class PodmanFailed(Exception):
    pass


@dataclass(frozen=True)
class WatchedProcess:
    """A ``process`` the runner relays, and how to ``read_ending`` once it has exited."""

    process: asyncio.subprocess.Process
    read_ending: Callable[[], Awaitable[ProcessEnding]]


@dataclass(frozen=True)
class _Listing[Listed]:
    adapter: TypeAdapter[list[Listed]]
    command: str
    items: str


class _ListedContainer(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str = Field(alias="Id")
    image: str = Field(alias="Image")
    labels: dict[str, str] | None = Field(alias="Labels")
    state: str = Field(alias="State")
    is_infra: bool = Field(alias="IsInfra", default=False)
    pod: str = Field(alias="Pod", default="")


_CONTAINERS = _Listing(TypeAdapter(list[_ListedContainer]), "ps", "containers")


class _ListedPod(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str = Field(alias="Id")
    labels: dict[str, str] | None = Field(alias="Labels")


_PODS = _Listing(TypeAdapter(list[_ListedPod]), "pod ps", "pods")


class _ListedImage(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str = Field(alias="Id")
    labels: dict[str, str] | None = Field(alias="Labels")
    created: int = Field(alias="Created")
    parent: str | None = Field(alias="ParentId", default=None)


_IMAGES = _Listing(TypeAdapter(list[_ListedImage]), "images", "images")


class _ListedGateway(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str = Field(alias="Id")
    labels: dict[str, str] | None = Field(alias="Labels")
    state: str = Field(alias="State")
    networks: list[str] | None = Field(alias="Networks", default=None)


_GATEWAYS = _Listing(TypeAdapter(list[_ListedGateway]), "ps", "containers")


class _Subnet(BaseModel):
    model_config = ConfigDict(frozen=True)

    subnet: str


class _ListedNetwork(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    labels: dict[str, str] | None = None
    subnets: list[_Subnet] | None = None


_NETWORKS = _Listing(TypeAdapter(list[_ListedNetwork]), "network ls", "networks")


class _Owned(Protocol):
    @property
    def id(self) -> str: ...

    @property
    def labels(self) -> dict[str, str] | None: ...


@dataclass(frozen=True)
class _OwnedListing[Owned: _Owned]:
    kind: OwnedKind
    parse: Callable[[str], list[Owned]]


_Refusal = RunnerRefused | SubnetsExhausted | NetworkClash

_REFUSALS = (RunnerRefused, SubnetsExhausted, NetworkClash)


@dataclass(frozen=True)
class RunnerSettings:
    owner_id: int = 0
    gateway: GatewaySettings = field(default_factory=GatewaySettings)
    test_podman: PodmanForTests | None = None
    auth_file: str | None = None


class PodmanRunner:
    def __init__(
        self,
        podman: Sequence[str],
        runner_id: str,
        roots: Sequence[str],
        settings: RunnerSettings = RunnerSettings(),  # noqa: B008 - frozen, so shared safely.
        sleep: Sleep = sleep_for,
    ) -> None:
        self._podman = tuple(podman)
        self._runner_id = runner_id
        self._roots = tuple(os.path.realpath(root) for root in roots)
        self._owner_id = settings.owner_id
        self._gateway = settings.gateway
        self._test_podman = settings.test_podman
        self._auth_file = settings.auth_file
        self._sleep = sleep
        self._gateway_change_lock = asyncio.Lock()
        self._allowances = GatewayAllowances("", ())
        self._allowances_in_gateway: GatewayAllowances | None = None
        self._sampling = KeyedJobs[str, None](ignore_change)
        self._peaks: dict[str, MemoryPeaks] = {}

    async def start(self, spec: ContainerSpec) -> StartedContainer:
        """Raises ``ContainerRefused`` when the runner's rules refuse ``spec``, and ``PodmanFailed``
        when Podman fails or a home file can't be written, having removed the container."""
        real_sources = {bind.source: os.path.realpath(bind.source) for bind in spec.binds}
        _accept(check_spec(spec, self._roots, real_sources, self._runner_id))
        granted = self._grant_test_access((spec,))[0]
        sources = {**real_sources, **list_test_sources(self._test_podman)}
        container_id = (
            await self._run(build_start_arguments(ContainerStart(granted, sources), self._place()))
        ).strip()
        if not container_id:
            raise PodmanFailed("podman run printed no container id")
        try:
            await self._prepare_home(container_id, granted)
            address = await self._find_address(container_id, granted)
        except PodmanFailed:
            with contextlib.suppress(PodmanFailed):
                await self._run(build_remove_arguments(OwnedKind.CONTAINER, (container_id,)))
            raise
        if spec.kind == "turn":
            self._watch_memory(container_id)
        return StartedContainer(container_id, address)

    async def start_pod(
        self, specs: Sequence[ContainerSpec], labels: Mapping[str, str]
    ) -> StartedPod:
        """Raises ``ContainerRefused`` when the runner's rules refuse the pod or a spec, and
        ``PodmanFailed`` when Podman fails or a container can't be prepared, having removed the pod
        and what it started."""
        real_sources = self._check_pod(specs, labels)
        granted = self._grant_test_access(specs)
        create = build_start_arguments(build_pod_start(specs, labels), self._place())
        pod_id = (await self._run(create)).strip()
        if not pod_id:
            raise PodmanFailed("podman pod create printed no pod id")
        try:
            container_ids = [
                await self._start_in_pod(pod_id, spec, real_sources) for spec in granted
            ]
        except PodmanFailed:
            with contextlib.suppress(PodmanFailed):
                await self._run(build_remove_arguments(OwnedKind.POD, (pod_id,)))
            raise
        return StartedPod(pod_id, tuple(container_ids))

    def _check_pod(
        self, specs: Sequence[ContainerSpec], labels: Mapping[str, str]
    ) -> dict[str, str]:
        real_sources = {
            bind.source: os.path.realpath(bind.source) for spec in specs for bind in spec.binds
        }
        _accept(check_pod(specs, labels, self._roots, real_sources, self._runner_id))
        return real_sources

    def _grant_test_access(self, specs: Sequence[ContainerSpec]) -> tuple[ContainerSpec, ...]:
        _accept(check_test_access(specs, self._test_podman))
        return tuple(grant_test_access(spec, self._test_podman) for spec in specs)

    async def _start_in_pod(
        self, pod_id: str, spec: ContainerSpec, real_sources: Mapping[str, str]
    ) -> str:
        sources = {**real_sources, **list_test_sources(self._test_podman)}
        arguments = build_start_arguments(PodMemberStart(spec, sources, pod_id), self._place())
        container_id = (await self._run(arguments)).strip()
        if not container_id:
            raise PodmanFailed("podman run printed no container id")
        await self._prepare_home(container_id, spec)
        return container_id

    def _place(self) -> StartPlace:
        return StartPlace(self._runner_id, self._owner_id)

    async def stop_pod(self, pod_id: str) -> None:
        """Raises ``ContainerRefused`` when the pod isn't one of the runner's, and ``PodmanFailed``
        when Podman fails."""
        await self._check_own(_OWN_PODS, pod_id)
        await self._run(build_remove_arguments(OwnedKind.POD, (pod_id,)))

    async def _prepare_home(self, container_id: str, spec: ContainerSpec) -> None:
        owner_arguments = build_owner_arguments(container_id, spec)
        if owner_arguments is not None:
            await self._run(owner_arguments)
        for path, text in spec.home_files.items():
            await self._run(build_home_file_arguments(container_id, path), text.encode())

    async def _find_address(self, container_id: str, spec: ContainerSpec) -> str | None:
        if not isinstance(spec.network, RunNetwork):
            return None
        network = name_run_network(self._runner_id, spec.network.workspace_id)
        return read_address(await self._run(build_address_arguments(container_id, network)))

    @contextlib.asynccontextmanager
    async def exec(
        self, container_id: str, command: Sequence[str], cwd: str, env: Mapping[str, str]
    ) -> AsyncIterator[asyncio.subprocess.Process]:
        """Yield the local process relaying ``command`` in the container, which forwards the signals
        it catches to the command, as ``podman exec`` doesn't; leaving the block stops the relay's
        process group and then kills the command if it still runs, even when the relay was killed.

        Raises ``ContainerRefused`` when the runner's rules refuse ``command``, ``cwd`` or ``env``,
        or the container isn't one of the runner's, and ``PodmanFailed`` when Podman fails to list
        them.
        """
        await self._check_exec(container_id, command, cwd, env)
        async with self._start_relay(container_id, command, cwd, env) as process:
            yield process

    @contextlib.asynccontextmanager
    async def watch_exec(
        self, container_id: str, command: Sequence[str], cwd: str, env: Mapping[str, str]
    ) -> AsyncIterator[WatchedProcess]:
        """Yield :meth:`exec`'s process with how it ended, told by its exit status and the
        container's cgroup ``memory.events`` read before it starts and once it has exited: only a
        SIGKILL status with a risen ``oom_kill`` count is ``"killed_for_memory"``. A read that
        fails counts as ``"exited"``, recorded on the current span. Raises as :meth:`exec` does."""
        await self._check_exec(container_id, command, cwd, env)
        before = await self._read_memory_events(container_id)
        async with self._start_relay(container_id, command, cwd, env) as process:
            yield WatchedProcess(process, partial(self._tell_ending, container_id, before, process))

    async def _check_exec(
        self, container_id: str, command: Sequence[str], cwd: str, env: Mapping[str, str]
    ) -> None:
        _accept(check_exec(command, cwd, env))
        await self._check_own(_OWN_CONTAINERS, container_id)

    @contextlib.asynccontextmanager
    async def _start_relay(
        self, container_id: str, command: Sequence[str], cwd: str, env: Mapping[str, str]
    ) -> AsyncIterator[asyncio.subprocess.Process]:
        pid_file = f"{PID_DIRECTORY}/orbit-exec-{uuid.uuid4().hex}.pid"
        arguments = build_exec_arguments(
            container_id, build_wrapped_command(pid_file, command), cwd, env
        )
        slots = build_signal_slots(container_id, pid_file)
        relay = (
            sys.executable,
            "-I",
            "-S",
            "-c",
            _SIGNAL_FORWARDING_RELAY_SCRIPT,
            *_count(tuple(str(int(caught)) for caught in FORWARDED_SIGNALS)),
            *_count(self._podman),
            *_count(slots.before),
            *_count(slots.after),
            *arguments,
        )
        try:
            async with spawned(
                relay,
                stop=GroupStop.ALWAYS,
                env=_build_podman_env(self._auth_file),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            ) as process:
                yield process
        finally:
            await self._kill_recorded(container_id, pid_file)

    async def _tell_ending(
        self, container_id: str, before: MemoryEvents | None, process: asyncio.subprocess.Process
    ) -> ProcessEnding:
        status = await process.wait()
        if before is None:
            return "exited"
        return tell_ending(before, await self._read_memory_events(container_id), status)

    async def _read_memory_events(self, container_id: str) -> MemoryEvents | None:
        try:
            text = await self._run(build_memory_events_arguments(container_id))
        except PodmanFailed as failed:
            current_span().event(
                SpanEventName.MEMORY_EVENTS_UNREAD, {AttributeKey.ERROR_MESSAGE: str(failed)}
            )
            return None
        return parse_memory_events(text)

    def _watch_memory(self, container_id: str) -> None:
        self._peaks[container_id] = NO_PEAKS
        with no_span():
            self._sampling.start(container_id, partial(self._sample_every, container_id))

    async def _sample_every(self, container_id: str) -> None:
        while True:
            await self._sleep(MEMORY_SAMPLE_INTERVAL)
            try:
                await self._fold_sample(container_id)
            except PodmanFailed:
                if await self._is_gone(container_id):
                    self._forget_memory((container_id,))
                    return

    async def _sample_memory(self, container_id: str) -> MemoryPeaks:
        try:
            return await self._fold_sample(container_id)
        except PodmanFailed:
            return self._peaks.get(container_id, NO_PEAKS)

    async def _fold_sample(self, container_id: str) -> MemoryPeaks:
        text = await self._run(build_memory_sample_arguments(container_id))
        peaks = self._peaks.get(container_id)
        if peaks is None:
            return NO_PEAKS
        folded = fold_memory_sample(peaks, parse_memory_sample(text))
        self._peaks[container_id] = folded
        return folded

    async def read_memory_use(self, container_id: str) -> MemoryPeaks:
        """The highest memory use sampled in the turn container ``container_id``, sampled once
        more first; none for a container the runner doesn't sample, and the samples before when
        this one can't be read. It never raises."""
        if container_id not in self._peaks:
            return NO_PEAKS
        return await self._sample_memory(container_id)

    async def read_cpu_use(self, container_id: str) -> timedelta:
        """The CPU time the container ``container_id`` has used, as its cgroup's ``cpu.stat``
        counts it. Raises ``ContainerRefused`` when the container isn't one of the runner's, and
        ``PodmanFailed`` when Podman fails, as when the container is gone or has no ``cpu.stat``,
        or prints what isn't one."""
        await self._check_own(_OWN_CONTAINERS, container_id)
        usage = parse_cpu_stat(await self._run(build_cpu_stat_arguments(container_id)))
        if isinstance(usage, CpuUnread):
            raise PodmanFailed(f"podman exec printed what isn't a cgroup cpu.stat: {usage.reason}")
        return usage

    def _forget_memory(self, container_ids: Sequence[str]) -> None:
        for container_id in container_ids:
            self._sampling.cancel(container_id)
            self._peaks.pop(container_id, None)

    async def close(self) -> None:
        """Stop sampling the memory of every container."""
        await self._sampling.close()
        self._peaks.clear()

    async def stop(self, container_id: str) -> None:
        """Raises ``ContainerRefused`` when the container isn't one of the runner's, and
        ``PodmanFailed`` when Podman fails."""
        try:
            await self._check_own(_OWN_CONTAINERS, container_id)
            await self._run(build_remove_arguments(OwnedKind.CONTAINER, (container_id,)))
        except ContainerRefused:
            self._forget_memory((container_id,))
            raise
        except PodmanFailed:
            if await self._is_gone(container_id):
                self._forget_memory((container_id,))
            raise
        self._forget_memory((container_id,))

    async def list_containers(self, labels: Mapping[str, str]) -> list[ContainerInfo]:
        """Raises ``ContainerRefused`` when the runner's rules refuse a label, such as its own
        ``orbit.runner``, and ``PodmanFailed`` when Podman fails or prints what isn't its list."""
        return [
            _describe_container(container)
            for container in await self._list_own(_OWN_CONTAINERS, labels)
        ]

    async def list_processes(self, container_id: str) -> frozenset[ProcessIdentity]:
        """Raises ``ContainerRefused`` when the container isn't one of the runner's, and
        ``PodmanFailed`` when Podman fails, as when the container has stopped, or prints what isn't
        a listing of processes."""
        await self._check_own(_OWN_CONTAINERS, container_id)
        listing = parse_process_stats(await self._run(build_processes_arguments(container_id)))
        if isinstance(listing, StatsUnreadable):
            raise PodmanFailed(
                f"podman exec printed what isn't a listing of processes: {listing.reason}"
            )
        return listing

    async def prune(self, labels: Mapping[str, str]) -> None:
        """Remove the runner's pods carrying every one of ``labels``, with their containers, and
        then its containers carrying them, with the pods holding them.

        Raises ``ContainerRefused`` when the runner's rules refuse a label, and ``PodmanFailed``
        when Podman fails or prints what isn't its list.
        """
        pod_ids = await self._list_own_pod_ids(labels)
        if pod_ids:
            await self._run(build_remove_arguments(OwnedKind.POD, pod_ids))
        containers = await self._list_own(_OWN_CONTAINERS, labels)
        holding_ids = await self._find_holding_pods(containers, pod_ids)
        if holding_ids:
            await self._run(build_remove_arguments(OwnedKind.POD, holding_ids))
        removed = {*pod_ids, *holding_ids}
        left = [container.id for container in containers if container.pod not in removed]
        if left:
            await self._run(build_remove_arguments(OwnedKind.CONTAINER, left))
        self._forget_memory(_list_ids(containers))

    async def _find_holding_pods(
        self, containers: Sequence[_ListedContainer], removed: Sequence[str]
    ) -> list[str]:
        held = {container.pod for container in containers if container.pod} - {*removed}
        if not held:
            return []
        return [pod_id for pod_id in await self._list_own_pod_ids({}) if pod_id in held]

    async def build(self, spec: BuildSpec, on_output: OutputSink) -> str:
        """Raises ``ContainerRefused`` when the runner's rules refuse ``spec``, such as a context
        whose real path is outside its roots, and ``PodmanFailed`` when Podman fails, with the end
        of what it printed, or gives no id."""
        real_context = os.path.realpath(spec.context)
        real_dockerfile = os.path.realpath(os.path.join(real_context, spec.dockerfile))
        _accept(
            check_image_build(spec, self._roots, real_context, real_dockerfile, self._runner_id)
        )
        return await self._build_image(spec, real_context, real_dockerfile, on_output)

    async def add_slice(
        self,
        habitat_image: str,
        tools_image: str,
        labels: Mapping[str, str],
        on_output: OutputSink,
    ) -> str:
        """Build the agent slice from a Dockerfile written in a temporary directory, removed
        afterwards.

        Raises ``ContainerRefused`` when the runner's rules refuse an image or a label, and
        ``PodmanFailed`` when Podman fails, gives no id, or gives the habitat image a default user
        the slice can't restore.
        """
        _accept(check_slice(habitat_image, tools_image, labels))
        user = (await self._run(build_user_arguments(habitat_image))).strip()
        user_check = check_image_user(habitat_image, user)
        if isinstance(user_check, RunnerRefused):
            raise PodmanFailed(user_check.reason)
        with tempfile.TemporaryDirectory(prefix="orbit-slice-") as context:
            dockerfile = Path(context, "Dockerfile")
            dockerfile.write_text(build_slice_dockerfile(habitat_image, tools_image, user))
            spec = BuildSpec(context, dockerfile.name, None, labels)
            return await self._build_image(spec, context, str(dockerfile), on_output)

    async def _build_image(
        self, spec: BuildSpec, real_context: str, real_dockerfile: str, on_output: OutputSink
    ) -> str:
        gateway_address = await self._find_gateway_address(spec.network)

        def build_arguments(image_id_file: str) -> Sequence[str]:
            arguments = build_build_arguments(
                spec, self._runner_id, real_context, real_dockerfile, image_id_file
            )
            return add_gateway_host(arguments, self._runner_id, gateway_address)

        with tempfile.TemporaryDirectory(prefix="orbit-build-") as scratch:
            return await self._attempt_build(build_arguments, Path(scratch), on_output)

    async def _attempt_build(
        self,
        build_arguments: Callable[[str], Sequence[str]],
        scratch: Path,
        on_output: OutputSink,
        attempt: int = 1,
    ) -> str:
        image_id_file = scratch / f"image-id-{attempt}"
        arguments = build_arguments(str(image_id_file))
        status, output, errors = await self._stream(arguments, on_output)
        if status == 0:
            return _read_image_id(image_id_file)
        if attempt == BUILD_ATTEMPTS or not can_retry_build(status, errors):
            raise PodmanFailed(word_build_failure(arguments[0], status, output, errors))
        await on_output("stderr", word_build_retry(attempt + 1).encode())
        await self._sleep(find_build_retry_wait(attempt))
        return await self._attempt_build(build_arguments, scratch, on_output, attempt + 1)

    async def _find_gateway_address(self, network: Network) -> str | None:
        if not isinstance(network, RunNetwork):
            return None
        run_network = name_run_network(self._runner_id, network.workspace_id)
        arguments = build_address_arguments(name_gateway(self._runner_id), run_network)
        status, printed, _ = await self._run_with_status(arguments)
        return read_address(printed.decode(errors="replace")) if status == 0 else None

    async def _stream(
        self, arguments: Sequence[str], on_output: OutputSink
    ) -> tuple[int, bytes, bytes]:
        command = (*self._podman, *arguments)
        try:
            async with spawned(
                command,
                env=_build_podman_env(self._auth_file),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            ) as process:
                assert process.stdout is not None
                assert process.stderr is not None
                output, errors = await asyncio.gather(
                    _pump_output(process.stdout, "stdout", on_output),
                    _pump_output(process.stderr, "stderr", on_output),
                )
                status = await process.wait()
        except OSError as error:
            raise PodmanFailed(start_failure(command, None, error)) from None
        return status, output, errors

    async def remove_images(self, workspace_id: str, keep: Sequence[str]) -> tuple[str, ...]:
        """Remove the runner's images of the workspace but those among ``keep`` and those they're
        built on, each before any it was built on, and return the ids removed; one in use is passed
        over, and one gone already counts as removed.

        Raises ``ContainerRefused`` when the runner's rules refuse the workspace, and
        ``PodmanFailed`` when Podman fails otherwise or prints what isn't its list of images.
        """
        listing = _accept(build_image_list_arguments(workspace_id, self._runner_id))
        images = _parse_listed(await self._run(listing.arguments), _IMAGES, _describe_image)
        chosen = choose_removable_images(images, workspace_id, keep, self._runner_id)
        return tuple(
            [
                image.image_id
                for image in chosen
                if await self._remove(build_image_remove_arguments(image), IMAGE_NOT_KNOWN_MESSAGE)
                is Removal.REMOVED
            ]
        )

    async def _remove(self, arguments: Sequence[str], gone_message: str) -> Removal:
        status, _, errors = await self._run_with_status(arguments)
        removal = read_removal(status, errors.decode(errors="replace"), gone_message)
        match removal:
            case Removal.REMOVED | Removal.IN_USE:
                return removal
            case Removal.FAILED:
                raise PodmanFailed(_word_failure(arguments, status, errors))
            case _:
                assert_never(removal)

    async def ensure_gateway(self, request: GatewayTarget) -> str:
        """A gateway ready for ``request`` costs one listing and waits on no other request;
        otherwise the networks, the gateway and what its proxy allows are readied one request at a
        time, having looked again.

        Raises ``ContainerRefused`` when the runner's rules refuse ``request``, as without a gateway
        image, or its pool has no subnet left, and ``PodmanFailed`` when Podman fails or prints what
        isn't its list.
        """
        image = self._gateway.image
        _accept(check_gateway(request, image, self._runner_id))
        assert image is not None
        if not await self._is_gateway_ready(request):
            async with self._gateway_change_lock:
                await self._prepare_gateway(request, image)
        return build_gateway_url(self._runner_id)

    async def _is_gateway_ready(self, request: GatewayTarget) -> bool:
        step = await self._find_gateway_step(request)
        allowances = allow_known_network(self._allowances, request)
        return (
            isinstance(step, GatewayReady)
            and allowances is not None
            and allowances == self._allowances_in_gateway
        )

    async def _prepare_gateway(self, request: GatewayTarget, image: str) -> None:
        step = await self._find_gateway_step(request)
        known = (
            find_allowed_subnet(self._allowances, request.workspace_id)
            if isinstance(step, GatewayReady)
            else None
        )
        subnet = known if known is not None else await self._make_networks(request.workspace_id)
        if await self._carry_out_gateway_step(step, request, image):
            self._allowances_in_gateway = None
        network = (
            None if subnet is None else NetworkEgress(subnet, request.workspace_id, request.egress)
        )
        self._allowances = put_allowance(self._allowances, request.report_token, network)
        await self._write_allowances()

    async def _write_allowances(self) -> None:
        if self._allowances == self._allowances_in_gateway:
            return
        written = self._allowances
        await self._run(build_allow_write_arguments(self._runner_id), encode_allowances(written))
        self._allowances_in_gateway = written

    async def _make_networks(self, workspace_id: str) -> IPv4Network | None:
        networks = _parse_listed(
            await self._run(build_network_list_arguments()), _NETWORKS, _describe_network
        )
        plan = _accept(
            choose_network_creations(
                self._gateway.run_subnets, networks, self._runner_id, workspace_id
            )
        )
        for creation in plan:
            await self._run(build_network_create_arguments(creation))
        return find_run_subnet(networks, plan, self._runner_id, workspace_id)

    async def _find_gateway_step(self, request: GatewayTarget) -> GatewayStep:
        listed = await self._run(build_gateway_list_arguments(self._runner_id))
        gateways = _parse_listed(listed, _GATEWAYS, _describe_gateway)
        return choose_gateway_step(gateways, request, self._runner_id)

    async def _carry_out_gateway_step(
        self, step: GatewayStep, request: GatewayTarget, image: str
    ) -> bool:
        match step:
            case GatewayReady():
                return False
            case GatewayConnect(container_id=container_id):
                network = name_run_network(self._runner_id, request.workspace_id)
                await self._run(build_network_connect_arguments(network, container_id))
                return False
            case GatewayStart(removed=removed, networks=networks):
                if removed:
                    await self._run(build_remove_arguments(OwnedKind.CONTAINER, removed))
                await self._run(
                    build_gateway_run_arguments(request, image, self._runner_id, networks)
                )
                return True
            case _:
                assert_never(step)

    async def remove_network(self, workspace_id: str) -> Removal:
        """Remove the workspace's run network, disconnecting the gateway first, unless a container
        other than the gateway is on it; one request at a time with those changing the gateway.

        Raises ``ContainerRefused`` when the runner's rules refuse the workspace's id, and
        ``PodmanFailed`` when Podman fails otherwise or prints what isn't its list.
        """
        _accept(refuse_first(find_run_network_reasons(RunNetwork(workspace_id), self._runner_id)))
        network = name_run_network(self._runner_id, workspace_id)
        async with self._gateway_change_lock:
            listed = _parse_listing(await self._run(build_network_users_arguments(network)))
            users = [NetworkUser(info.id, info.labels) for info in listed]
            detach = choose_network_detach(users, self._runner_id)
            if isinstance(detach, NetworkInUse):
                return Removal.IN_USE
            for container_id in detach.container_ids:
                await self._run(build_network_disconnect_arguments(network, container_id))
            removal = await self._remove(
                build_network_remove_arguments(network), NETWORK_NOT_FOUND_MESSAGE
            )
            if removal is Removal.REMOVED:
                self._allowances = drop_allowance(self._allowances, workspace_id)
            return removal

    async def remove_leftovers(self) -> None:
        """Raises ``PodmanFailed`` when Podman fails."""
        await self.prune({})

    async def _list_own[Owned: _Owned](
        self, owned: _OwnedListing[Owned], labels: Mapping[str, str]
    ) -> list[Owned]:
        listing = _accept(build_list_arguments(owned.kind, labels, self._runner_id))
        listed = owned.parse(await self._run(listing.arguments))
        return select_own(listed, _read_owned_labels, labels, self._runner_id)

    async def _list_own_pod_ids(self, labels: Mapping[str, str]) -> list[str]:
        return [pod.id for pod in await self._list_own(_OWN_PODS, labels)]

    async def _check_own[Owned: _Owned](self, owned: _OwnedListing[Owned], owned_id: str) -> None:
        arguments = build_own_arguments(owned.kind, owned_id, self._runner_id)
        listed = owned.parse(await self._run(arguments))
        own = select_own(listed, _read_owned_labels, {}, self._runner_id)
        if owned_id not in {item.id for item in own}:
            raise ContainerRefused(word_not_own(owned.kind, owned_id, self._runner_id))

    async def _is_gone(self, container_id: str) -> bool:
        try:
            await self._check_own(_OWN_CONTAINERS, container_id)
        except ContainerRefused:
            return True
        except PodmanFailed:
            return False
        return False

    async def _kill_recorded(self, container_id: str, pid_file: str) -> None:
        with contextlib.suppress(PodmanFailed):
            await self._run(build_signal_arguments(container_id, signal.SIGKILL, pid_file))

    async def _run(self, arguments: Sequence[str], given: bytes | None = None) -> str:
        status, output, errors = await self._run_with_status(arguments, given)
        if status != 0:
            raise PodmanFailed(_word_failure(arguments, status, errors))
        return output.decode(errors="replace")

    async def _run_with_status(
        self, arguments: Sequence[str], given: bytes | None = None
    ) -> tuple[int, bytes, bytes]:
        command = (*self._podman, *arguments)
        try:
            async with spawned(
                command,
                env=_build_podman_env(self._auth_file),
                stdin=asyncio.subprocess.DEVNULL if given is None else asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            ) as process:
                output, errors = await process.communicate(given)
        except OSError as error:
            raise PodmanFailed(start_failure(command, None, error)) from None
        assert process.returncode is not None
        return process.returncode, output, errors


def _word_failure(arguments: Sequence[str], status: int, errors: bytes) -> str:
    message = errors.decode(errors="replace").strip()
    return f"podman {arguments[0]} exited with {status}: {message}"


async def _pump_output(
    stream: asyncio.StreamReader, name: OutputStream, on_output: OutputSink
) -> bytes:
    tail = bytearray()
    while chunk := await stream.read(CHUNK):
        await on_output(name, chunk)
        tail += chunk
        del tail[:-FAILURE_TAIL]
    return bytes(tail)


def _read_image_id(image_id_file: Path) -> str:
    written = image_id_file.read_text().strip() if image_id_file.exists() else ""
    if not written:
        raise PodmanFailed("podman build wrote no image id")
    return written.removeprefix(IMAGE_ID_PREFIX)


def _list_ids(containers: Sequence[_ListedContainer]) -> list[str]:
    return [container.id for container in containers]


def _count(items: Sequence[str]) -> tuple[str, ...]:
    return (str(len(items)), *items)


def _build_podman_env(auth_file: str | None) -> dict[str, str]:
    inherited = inherit_variables(
        os.environ, InheritedVariables.EVERY_VARIABLE, PODMAN_DROPPED_VARIABLES
    )
    return inherited if auth_file is None else {**inherited, "REGISTRY_AUTH_FILE": auth_file}


def _accept[Accepted](check: Accepted | _Refusal) -> Accepted:
    if isinstance(check, _REFUSALS):
        raise ContainerRefused(check.reason)
    return check


def _parse_listed[Listed, Parsed](
    output: str, listing: _Listing[Listed], describe: Callable[[Listed], Parsed]
) -> list[Parsed]:
    try:
        listed = listing.adapter.validate_json(output)
    except ValidationError as error:
        raise PodmanFailed(
            f"podman {listing.command} printed what isn't its list of {listing.items}: {error}"
        ) from None
    return [describe(item) for item in listed]


def _keep[Listed](item: Listed) -> Listed:
    return item


def _parse_listing(output: str) -> list[ContainerInfo]:
    return [_describe_container(container) for container in _parse_containers(output)]


def _parse_containers(output: str) -> list[_ListedContainer]:
    containers = _parse_listed(output, _CONTAINERS, _keep)
    return [container for container in containers if not container.is_infra]


def _parse_pods(output: str) -> list[_ListedPod]:
    return _parse_listed(output, _PODS, _keep)


def _read_owned_labels(owned: _Owned) -> Mapping[str, str]:
    return owned.labels or {}


def _describe_container(container: _ListedContainer) -> ContainerInfo:
    return ContainerInfo(container.id, container.image, container.labels or {}, container.state)


def _describe_network(network: _ListedNetwork) -> ListedNetwork:
    return ListedNetwork(
        network.name,
        network.labels or {},
        tuple(subnet.subnet for subnet in network.subnets or ()),
    )


def _describe_gateway(container: _ListedGateway) -> ListedGateway:
    return ListedGateway(
        container.id,
        (container.labels or {}).get(GATEWAY_LABEL, ""),
        container.state,
        tuple(container.networks or ()),
    )


def _describe_image(image: _ListedImage) -> ListedImage:
    return ListedImage(image.id, image.labels or {}, image.created, image.parent or "")


_OWN_CONTAINERS = _OwnedListing(OwnedKind.CONTAINER, _parse_containers)

_OWN_PODS = _OwnedListing(OwnedKind.POD, _parse_pods)
