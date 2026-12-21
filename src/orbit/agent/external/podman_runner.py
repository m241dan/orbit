"""The runner's Podman adapter: the one place that runs the Podman CLI, starting, running
commands in, listing the processes of, listing and removing the containers of one runner, alone
or together in its pods, and
building and removing its images, the agent slice's built from a Dockerfile it writes in a
temporary directory of its own, and creating and removing its networks and readying its
gateway.

``podman exec`` doesn't pass a signal its client gets on to the command it runs (checked
against Podman 5.8 through ``podman-remote``: the client exits 143 at once while the command
runs on). So each command runs under a small ``sh`` that records its pid in a file in the
container's ``/tmp`` and then execs the command, keeping that pid, and the local process
yielded by :meth:`PodmanRunner.exec` is a relay: it runs the ``podman exec`` client and, on
each of ``runner_rules``' ``FORWARDED_SIGNALS``, the signals it catches, delivers the same
signal to the recorded pid with a second ``podman exec`` whose arguments ``runner_rules``'
``build_signal_slots`` gives, the slot it leaves filled with the signal's number. The pid file
lives as long as the container does, which is one turn. SIGKILL can't be caught, so it ends
only the relay; leaving the block, however it ends, stops the relay's process group, the
``podman exec`` client a killed relay leaves behind among it, and then kills the command in the
container if it still runs, waiting a moment for its pid file, as a command just started may
not have written it yet.
"""

import asyncio
import contextlib
import os
import signal
import sys
import tempfile
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from ipaddress import IPv4Network
from pathlib import Path
from typing import Literal, assert_never

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from orbit.agent.application.ports import ContainerInfo, StartedContainer, StartedPod
from orbit.agent.domain.containers import BuildSpec, ContainerSpec, Network, RunNetwork
from orbit.agent.domain.egress import GatewayAllowances, NetworkEgress
from orbit.agent.domain.inherited_env import (
    PODMAN_DROPPED_VARIABLES,
    InheritedVariables,
    inherit_variables,
)
from orbit.agent.domain.runner_checks import RunnerRefused
from orbit.agent.domain.runner_networks import (
    GATEWAY_LABEL,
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
    NetworkRemoval,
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
    check_run_network,
    choose_gateway_step,
    choose_network_creations,
    choose_network_detach,
    drop_allowance,
    find_allowed_subnet,
    find_run_subnet,
    name_gateway,
    name_run_network,
    put_allowance,
    read_address,
    read_network_removal,
)
from orbit.agent.domain.runner_rules import (
    BUILD_ATTEMPTS,
    FORWARDED_SIGNALS,
    IMAGE_ID_PREFIX,
    ImageRemoval,
    ListedImage,
    PodmanForTests,
    RemovableImage,
    StatsUnreadable,
    build_build_arguments,
    build_exec_arguments,
    build_home_file_arguments,
    build_image_list_arguments,
    build_image_remove_arguments,
    build_list_arguments,
    build_own_arguments,
    build_own_pod_arguments,
    build_owner_arguments,
    build_pod_create_arguments,
    build_pod_list_arguments,
    build_pod_remove_arguments,
    build_pod_run_arguments,
    build_processes_arguments,
    build_remove_arguments,
    build_run_arguments,
    build_signal_arguments,
    build_signal_slots,
    build_slice_dockerfile,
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
    grant_test_access,
    list_test_sources,
    parse_process_stats,
    read_image_removal,
    select_own,
    word_build_failure,
    word_build_retry,
    word_not_own,
    word_not_own_pod,
)
from orbit.agent.domain.stray_processes import ProcessIdentity
from orbit.agent.external.gateway_wire import encode_allowances
from orbit.agent.external.processes import GroupStop, spawned, start_failure
from orbit.agent.external.runner_wire import CHUNK

PID_DIRECTORY = "/tmp"
"""Where in the container each command's pid file is written."""

FAILURE_TAIL = 4096
"""The most bytes at the end of a failed build's output its failure keeps."""

OutputStream = Literal["stdout", "stderr"]
"""Which of a build's streams a chunk of its output came from."""

OutputSink = Callable[[OutputStream, bytes], Awaitable[None]]
"""Where a build's output goes, chunk by chunk, as it's written."""


# Run by the interpreter orbit runs on in place of the ``podman exec`` client: it starts the
# client with its own stdin, stdout and stderr, delivers each signal it catches to the command
# in the container through a second ``podman exec``, and exits as the client does, 128 plus the
# signal for one a signal ended. Its arguments are four counted groups, each its length and
# then its items: the numbers of the signals it catches, the Podman prefix, and the delivery's
# arguments before and after the signal's number; then the client's arguments.
_RELAY = """\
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
    """The runner won't start the container or build the image, won't reach a container that
    isn't its own, or won't list or remove the images of a workspace it refuses, such as one
    with an empty id, for ``reason``."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class PodmanFailed(Exception):
    """Podman couldn't be started, failed, or printed what it shouldn't; the message is
    Podman's, or says why."""


class _ListedContainer(BaseModel):
    """A container as ``podman ps --format json`` prints it, keeping what orbit reads."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(alias="Id")
    image: str = Field(alias="Image")
    labels: dict[str, str] | None = Field(alias="Labels")
    state: str = Field(alias="State")
    is_infra: bool = Field(alias="IsInfra", default=False)
    pod: str = Field(alias="Pod", default="")


_LISTED = TypeAdapter(list[_ListedContainer])
"""What ``podman ps --format json`` prints: a list of containers."""


class _ListedPod(BaseModel):
    """A pod as ``podman pod ps --format json`` prints it, keeping what orbit reads."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(alias="Id")
    labels: dict[str, str] | None = Field(alias="Labels")


_LISTED_PODS = TypeAdapter(list[_ListedPod])
"""What ``podman pod ps --format json`` prints: a list of pods."""


class _ListedImage(BaseModel):
    """An image as ``podman images --format json`` prints it, keeping what orbit reads."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(alias="Id")
    labels: dict[str, str] | None = Field(alias="Labels")
    created: int = Field(alias="Created")
    parent: str | None = Field(alias="ParentId", default=None)


_LISTED_IMAGES = TypeAdapter(list[_ListedImage])
"""What ``podman images --format json`` prints: a list of images."""


class _ListedGateway(BaseModel):
    """A gateway container as ``podman ps --format json`` prints it, keeping what orbit
    reads."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(alias="Id")
    labels: dict[str, str] | None = Field(alias="Labels")
    state: str = Field(alias="State")
    networks: list[str] | None = Field(alias="Networks", default=None)


_LISTED_GATEWAYS = TypeAdapter(list[_ListedGateway])
"""What ``podman ps --format json`` prints of the gateways: a list of containers."""


class _Subnet(BaseModel):
    """A subnet of a network as ``podman network ls --format json`` prints it."""

    model_config = ConfigDict(frozen=True)

    subnet: str


class _ListedNetwork(BaseModel):
    """A network as ``podman network ls --format json`` prints it, keeping what orbit reads."""

    model_config = ConfigDict(frozen=True)

    name: str
    labels: dict[str, str] | None = None
    subnets: list[_Subnet] | None = None


_LISTED_NETWORKS = TypeAdapter(list[_ListedNetwork])
"""What ``podman network ls --format json`` prints: a list of networks."""


@dataclass(frozen=True)
class RunnerSettings:
    """How a runner runs what it starts: mapped containers' user as ``owner_id``, the id that
    owns its roots as its Podman sees them, its networks and gateway as ``gateway`` says, the
    checks' containers that ask for it given ``test_podman``, if any, and its Podman reading
    registry logins from ``auth_file``, if any."""

    owner_id: int = 0
    gateway: GatewaySettings = field(default_factory=GatewaySettings)
    test_podman: PodmanForTests | None = None
    auth_file: str | None = None


class PodmanRunner:
    """Runs the containers of runner ``runner_id`` with the Podman command ``podman`` (such as
    ``("podman",)`` or ``("podman-remote", "--url", URL)``), binding only from the directories
    ``roots`` and inside them, as ``settings`` say."""

    def __init__(
        self,
        podman: Sequence[str],
        runner_id: str,
        roots: Sequence[str],
        settings: RunnerSettings = RunnerSettings(),  # noqa: B008 - frozen, so shared safely.
    ) -> None:
        self._podman = tuple(podman)
        self._runner_id = runner_id
        self._roots = tuple(os.path.realpath(root) for root in roots)
        self._owner_id = settings.owner_id
        self._gateway = settings.gateway
        self._test_podman = settings.test_podman
        self._auth_file = settings.auth_file
        self._gateway_lock = asyncio.Lock()  # One request at a time changes the gateway.
        # What the gateway's proxy allows each run network, and what was last written into the
        # gateway, none since it last started; both held under the gateway lock.
        self._allowances = GatewayAllowances("", ())
        self._written: GatewayAllowances | None = None

    async def start(self, spec: ContainerSpec) -> StartedContainer:
        """Start a container from ``spec``, give a mapped user the directories the runtime made
        to mount its binds, write its home files into its user's home as that user, and return
        it, with its address on its workspace's run network, if it's on one; a check's spec
        asking for the test Podman gets it.

        Raises ``ContainerRefused`` when the runner's rules refuse ``spec``, and
        ``PodmanFailed`` when Podman fails or prints no id, or those directories can't be given,
        a home file can't be written or its address can't be read, having removed the
        container.
        """
        real_sources = {bind.source: os.path.realpath(bind.source) for bind in spec.binds}
        check = check_spec(spec, self._roots, real_sources, self._runner_id)
        if isinstance(check, RunnerRefused):
            raise ContainerRefused(check.reason)
        granted = self._grant_test_access((spec,))[0]
        sources = {**real_sources, **list_test_sources(self._test_podman)}
        container_id = (
            await self._run(build_run_arguments(granted, self._runner_id, sources, self._owner_id))
        ).strip()
        if not container_id:
            raise PodmanFailed("podman run printed no container id")
        try:
            await self._prepare_home(container_id, granted)
            address = await self._find_address(container_id, granted)
        except PodmanFailed:
            with contextlib.suppress(PodmanFailed):
                await self._run(build_remove_arguments((container_id,)))
            raise
        return StartedContainer(container_id, address)

    async def start_pod(
        self, specs: Sequence[ContainerSpec], labels: Mapping[str, str]
    ) -> StartedPod:
        """Start a pod labelled ``labels`` on no network, holding a container from each of
        ``specs``, in order, each started as :meth:`start` starts one but in the pod, which
        gives mapped ones its maps, and return it.

        Raises ``ContainerRefused`` when the runner's rules refuse the pod or a spec, and
        ``PodmanFailed`` when Podman fails or prints no id, or a container can't be prepared,
        having removed the pod and what it started.
        """
        real_sources = self._check_pod(specs, labels)
        granted = self._grant_test_access(specs)
        create = build_pod_create_arguments(
            specs[0].identity, labels, self._runner_id, self._owner_id
        )
        pod_id = (await self._run(create)).strip()
        if not pod_id:
            raise PodmanFailed("podman pod create printed no pod id")
        try:
            container_ids = [
                await self._start_in_pod(pod_id, spec, real_sources) for spec in granted
            ]
        except PodmanFailed:
            with contextlib.suppress(PodmanFailed):
                await self._run(build_pod_remove_arguments((pod_id,)))
            raise
        return StartedPod(pod_id, tuple(container_ids))

    def _check_pod(
        self, specs: Sequence[ContainerSpec], labels: Mapping[str, str]
    ) -> dict[str, str]:
        """The real path of each of ``specs``' bind sources, once the runner's rules accept a
        pod of ``specs`` labelled ``labels``.

        Raises ``ContainerRefused`` when they refuse it.
        """
        real_sources = {
            bind.source: os.path.realpath(bind.source) for spec in specs for bind in spec.binds
        }
        check = check_pod(specs, labels, self._roots, real_sources, self._runner_id)
        if isinstance(check, RunnerRefused):
            raise ContainerRefused(check.reason)
        return real_sources

    def _grant_test_access(self, specs: Sequence[ContainerSpec]) -> tuple[ContainerSpec, ...]:
        """``specs``, each with the test Podman it asks for, as :func:`grant_test_access` says.

        Raises ``ContainerRefused`` when one asks for it and isn't a check's, or the runner has
        none.
        """
        check = check_test_access(specs, self._test_podman)
        if isinstance(check, RunnerRefused):
            raise ContainerRefused(check.reason)
        return tuple(grant_test_access(spec, self._test_podman) for spec in specs)

    async def _start_in_pod(
        self, pod_id: str, spec: ContainerSpec, real_sources: Mapping[str, str]
    ) -> str:
        """The id of the container started from ``spec``, its binds mounted from
        ``real_sources`` or, the test Podman's, from their own paths, in the pod ``pod_id``,
        its home prepared.

        Raises ``PodmanFailed`` when Podman fails or prints no id, or its home can't be
        prepared.
        """
        sources = {**real_sources, **list_test_sources(self._test_podman)}
        arguments = build_pod_run_arguments(spec, pod_id, self._runner_id, sources)
        container_id = (await self._run(arguments)).strip()
        if not container_id:
            raise PodmanFailed("podman run printed no container id")
        await self._prepare_home(container_id, spec)
        return container_id

    async def stop_pod(self, pod_id: str) -> None:
        """Remove the runner's pod ``pod_id`` and its containers, killing what runs in them.

        Raises ``ContainerRefused`` when the pod isn't one of the runner's, and
        ``PodmanFailed`` when Podman fails.
        """
        await self._check_own_pod(pod_id)
        await self._run(build_pod_remove_arguments((pod_id,)))

    async def _prepare_home(self, container_id: str, spec: ContainerSpec) -> None:
        """Give ``container_id``'s mapped user the directories the runtime made to mount
        ``spec``'s binds, which it would otherwise make root's, and then write each of
        ``spec``'s home files into that user's home, as that user.

        Raises ``PodmanFailed`` when the directories can't be given or a home file can't be
        written.
        """
        owner_arguments = build_owner_arguments(container_id, spec)
        if owner_arguments is not None:
            await self._run(owner_arguments)
        for path, text in spec.home_files.items():
            await self._run(build_home_file_arguments(container_id, path), text.encode())

    async def _find_address(self, container_id: str, spec: ContainerSpec) -> str | None:
        """The address ``container_id``, started from ``spec``, has on its workspace's run
        network; none on any other network, or when Podman prints none.

        Raises ``PodmanFailed`` when Podman fails.
        """
        if not isinstance(spec.network, RunNetwork):
            return None
        network = name_run_network(self._runner_id, spec.network.workspace_id)
        return read_address(await self._run(build_address_arguments(container_id, network)))

    @contextlib.asynccontextmanager
    async def exec(
        self, container_id: str, command: Sequence[str], cwd: str, env: Mapping[str, str]
    ) -> AsyncIterator[asyncio.subprocess.Process]:
        """Run ``command`` in the runner's container ``container_id``, in ``cwd`` with the
        variables ``env``, and yield the local process relaying it, its stdin, stdout and
        stderr piped; a signal sent to it reaches the command. Leaving the block stops the
        relay's process group and then kills the command if it still runs, even when the relay
        was killed or the command hadn't yet recorded its pid.

        Raises ``ContainerRefused`` when the runner's rules refuse ``command``, ``cwd`` or
        ``env``, or the container isn't one of the runner's, and ``PodmanFailed`` when Podman
        fails to list them.
        """
        check = check_exec(command, cwd, env)
        if isinstance(check, RunnerRefused):
            raise ContainerRefused(check.reason)
        await self._check_own(container_id)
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
            _RELAY,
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
            # The relay's status says nothing of the command: a killed relay leaves it running.
            # Killed only once the relay's group is stopped, the client can start no command
            # after the kill, which waits for a command just started to record its pid.
            await self._kill_recorded(container_id, pid_file)

    async def stop(self, container_id: str) -> None:
        """Remove the runner's container ``container_id``, killing what runs in it.

        Raises ``ContainerRefused`` when the container isn't one of the runner's, and
        ``PodmanFailed`` when Podman fails.
        """
        await self._check_own(container_id)
        await self._run(build_remove_arguments((container_id,)))

    async def list_containers(self, labels: Mapping[str, str]) -> list[ContainerInfo]:
        """The runner's containers carrying every one of ``labels``.

        Raises ``ContainerRefused`` when the runner's rules refuse a label, such as its own
        ``orbit.runner``, and ``PodmanFailed`` when Podman fails or prints what isn't its list.
        """
        return [
            _describe_container(container) for container in await self._list_own_containers(labels)
        ]

    async def _list_own_containers(self, labels: Mapping[str, str]) -> list[_ListedContainer]:
        """The runner's containers carrying every one of ``labels``, as Podman lists them, but
        pods' infra containers.

        Raises ``ContainerRefused`` when the runner's rules refuse a label, and
        ``PodmanFailed`` when Podman fails or prints what isn't its list.
        """
        listing = build_list_arguments(labels, self._runner_id)
        if isinstance(listing, RunnerRefused):
            raise ContainerRefused(listing.reason)
        containers = _parse_containers(await self._run(listing.arguments))
        return select_own(containers, _read_listed_labels, labels, self._runner_id)

    async def list_processes(self, container_id: str) -> frozenset[ProcessIdentity]:
        """Every process in the runner's container ``container_id``, each by its pid and start
        time, read from the container's ``/proc`` by ``runner_rules``' ``LIST_PROCESSES``.

        Raises ``ContainerRefused`` when the container isn't one of the runner's, and
        ``PodmanFailed`` when Podman fails, as when the container has stopped, or prints what
        isn't a listing of processes.
        """
        await self._check_own(container_id)
        listing = parse_process_stats(await self._run(build_processes_arguments(container_id)))
        if isinstance(listing, StatsUnreadable):
            raise PodmanFailed(
                f"podman exec printed what isn't a listing of processes: {listing.reason}"
            )
        return listing

    async def prune(self, labels: Mapping[str, str]) -> None:
        """Remove every one of the runner's pods carrying every one of ``labels``, with their
        containers, and then every one of its containers carrying them, with the runner's pods
        holding them.

        Raises ``ContainerRefused`` when the runner's rules refuse a label, and
        ``PodmanFailed`` when Podman fails or prints what isn't its list.
        """
        # Pods go first: a pod's infra container carries its labels, and only goes with it.
        pod_ids = await self._list_pods(labels)
        if pod_ids:
            await self._run(build_pod_remove_arguments(pod_ids))
        containers = await self._list_own_containers(labels)
        # A pod's labels are its own, so one may hold a container carrying them without them.
        holding_ids = await self._find_holding_pods(containers, pod_ids)
        if holding_ids:
            await self._run(build_pod_remove_arguments(holding_ids))
        removed = {*pod_ids, *holding_ids}
        left = [container.id for container in containers if container.pod not in removed]
        if left:
            await self._run(build_remove_arguments(left))

    async def _find_holding_pods(
        self, containers: Sequence[_ListedContainer], removed: Sequence[str]
    ) -> list[str]:
        """The ids of the runner's pods, but ``removed``, holding one of ``containers``.

        Raises ``PodmanFailed`` when Podman fails or prints what isn't its list of pods.
        """
        held = {container.pod for container in containers if container.pod} - {*removed}
        if not held:
            return []
        return [pod_id for pod_id in await self._list_pods({}) if pod_id in held]

    async def build(self, spec: BuildSpec, on_output: OutputSink) -> str:
        """Build the image ``spec`` asks for, handing its output to ``on_output`` as it comes,
        and return its id.

        Raises ``ContainerRefused`` when the runner's rules refuse ``spec``, such as a context
        whose real path is outside its roots, and ``PodmanFailed`` when Podman fails, with the
        end of what it printed, or gives no id.
        """
        real_context = os.path.realpath(spec.context)
        real_dockerfile = os.path.realpath(os.path.join(real_context, spec.dockerfile))
        check = check_image_build(spec, self._roots, real_context, real_dockerfile, self._runner_id)
        if isinstance(check, RunnerRefused):
            raise ContainerRefused(check.reason)
        return await self._build_image(spec, real_context, real_dockerfile, on_output)

    async def add_slice(
        self,
        habitat_image: str,
        tools_image: str,
        labels: Mapping[str, str],
        on_output: OutputSink,
    ) -> str:
        """Build the agent slice from ``tools_image`` onto the local image ``habitat_image``,
        labelled ``labels``, handing its output to ``on_output`` as it comes, and return its
        id; the slice's Dockerfile is written in a temporary directory, removed afterwards.

        Raises ``ContainerRefused`` when the runner's rules refuse an image or a label, and
        ``PodmanFailed`` when Podman fails, gives no id, or gives the habitat image a default
        user the slice can't restore.
        """
        check = check_slice(habitat_image, tools_image, labels)
        if isinstance(check, RunnerRefused):
            raise ContainerRefused(check.reason)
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
        """Build ``spec``, from ``real_context`` and ``real_dockerfile``, handing its output to
        ``on_output``, and return the id Podman writes to a file of the runner's own; a build on
        a run network resolves the gateway's name to its address there.

        Raises ``PodmanFailed`` when Podman fails or writes no id.
        """
        gateway_address = await self._find_gateway_address(spec.network)

        def build_arguments(image_id_file: str) -> Sequence[str]:
            """The build's arguments, writing its image id to ``image_id_file``."""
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
        """Run the build whose arguments ``build_arguments`` gives for an image-id file, as its
        attempt number ``attempt``, handing its output to ``on_output``, and return the id it
        writes to a file in ``scratch`` that is this attempt's own, so no earlier attempt's id
        is read; one that met a store race, as ``can_retry_build`` tells, is run again, a line
        saying so handed to ``on_output`` as stderr first, ``BUILD_ATTEMPTS`` times at most.

        Raises ``PodmanFailed`` when Podman fails, the last time or any other way, or writes
        no id.
        """
        image_id_file = scratch / f"image-id-{attempt}"
        arguments = build_arguments(str(image_id_file))
        status, output, errors = await self._stream(arguments, on_output)
        if status == 0:
            return _read_image_id(image_id_file)
        if attempt == BUILD_ATTEMPTS or not can_retry_build(status, errors):
            raise PodmanFailed(word_build_failure(arguments[0], status, output, errors))
        await on_output("stderr", word_build_retry(attempt + 1).encode())
        return await self._attempt_build(build_arguments, scratch, on_output, attempt + 1)

    async def _find_gateway_address(self, network: Network) -> str | None:
        """The address the runner's gateway has on ``network``, when it's a run network; none
        on any other network, or when the gateway isn't there.

        Raises ``PodmanFailed`` when Podman can't start.
        """
        if not isinstance(network, RunNetwork):
            return None
        run_network = name_run_network(self._runner_id, network.workspace_id)
        arguments = build_address_arguments(name_gateway(self._runner_id), run_network)
        status, printed, _ = await self._run_with_status(arguments)
        return read_address(printed.decode(errors="replace")) if status == 0 else None

    async def _stream(
        self, arguments: Sequence[str], on_output: OutputSink
    ) -> tuple[int, bytes, bytes]:
        """Run Podman with ``arguments`` and no input, handing what it prints to
        ``on_output`` as it comes, and return its exit status and the last ``FAILURE_TAIL``
        bytes of its stdout and of its stderr.

        Raises ``PodmanFailed`` when it can't start.
        """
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
        """Remove the runner's images of the workspace ``workspace_id``, but those whose ids
        are among ``keep`` and those they're built on, each before any it was built on, and
        return the ids of those removed; one a container uses Podman leaves in place, and it's
        passed over, and one gone by the time it's removed, as one an earlier removal took with
        it is, counts as removed.
        A removal takes the untagged images its image was built on with it, but for one built
        on a kept image, which leaves them.

        Raises ``ContainerRefused`` when the runner's rules refuse the workspace, and
        ``PodmanFailed`` when Podman fails, as a removal does other than for an image in use
        or gone, or prints what isn't its list of images.
        """
        listing = build_image_list_arguments(workspace_id, self._runner_id)
        if isinstance(listing, RunnerRefused):
            raise ContainerRefused(listing.reason)
        images = _parse_images(await self._run(listing.arguments))
        chosen = choose_removable_images(images, workspace_id, keep, self._runner_id)
        return tuple(
            [
                image.image_id
                for image in chosen
                if await self._remove_image(image) is ImageRemoval.REMOVED
            ]
        )

    async def _remove_image(self, image: RemovableImage) -> ImageRemoval:
        """What became of ``image``: gone, removed or gone already, as one an earlier removal
        pruned is, or left in place as one in use.

        Raises ``PodmanFailed`` when Podman fails otherwise.
        """
        arguments = build_image_remove_arguments(image)
        status, _, errors = await self._run_with_status(arguments)
        removal = read_image_removal(status, errors.decode(errors="replace"))
        match removal:
            case ImageRemoval.REMOVED | ImageRemoval.IN_USE:
                return removal
            case ImageRemoval.FAILED:
                raise PodmanFailed(_word_failure(arguments, status, errors))
            case _:
                assert_never(removal)

    async def ensure_gateway(self, request: GatewayTarget) -> str:
        """The MCP URL runs on the workspace's run network reach orbit at, through the runner's
        gateway relaying to ``request``'s upstream. A gateway that runs relaying there on that
        network, its proxy holding ``request``'s egress for it, costs one listing of the
        gateway, and waits on no other request. Otherwise, one request at a time and having
        looked again, it creates the egress network and the workspace's run network if they're
        missing, starts the gateway, connects it to that network, or restarts it relaying
        elsewhere, as it needs, and writes into it what its proxy allows each run network,
        ``request``'s egress for its own, whenever that changed or the gateway started.

        Raises ``ContainerRefused`` when the runner's rules refuse ``request``, such as when
        it was given no gateway image, or its pool has no subnet left, and ``PodmanFailed``
        when Podman fails or prints what isn't its list.
        """
        image = self._gateway.image
        check = check_gateway(request, image, self._runner_id)
        if isinstance(check, RunnerRefused):
            raise ContainerRefused(check.reason)
        assert image is not None  # The check refuses a request without one.
        if not await self._is_gateway_ready(request):
            async with self._gateway_lock:
                await self._prepare_gateway(request, image)
        return build_gateway_url(self._runner_id)

    async def _is_gateway_ready(self, request: GatewayTarget) -> bool:
        """Whether the runner's gateway runs relaying to ``request``'s upstream on its
        workspace's run network, its proxy holding ``request``'s egress for it, so nothing needs
        doing.

        Raises ``PodmanFailed`` when Podman fails or prints what isn't its list of containers.
        """
        step = await self._find_gateway_step(request)
        allowances = allow_known_network(self._allowances, request)
        return (
            isinstance(step, GatewayReady)
            and allowances is not None
            and allowances == self._written
        )

    async def _prepare_gateway(self, request: GatewayTarget, image: str) -> None:
        """Have the runner's gateway ready for ``request``, from ``image``, as
        :meth:`ensure_gateway` says, looking at it again first, so what another request did
        meanwhile isn't done twice; held under the gateway lock.

        Raises ``ContainerRefused`` and ``PodmanFailed`` as :meth:`ensure_gateway` does.
        """
        step = await self._find_gateway_step(request)
        known = (
            find_allowed_subnet(self._allowances, request.workspace_id)
            if isinstance(step, GatewayReady)
            else None
        )
        subnet = known if known is not None else await self._make_networks(request.workspace_id)
        if await self._carry_out_gateway_step(step, request, image):
            self._written = None
        network = (
            None if subnet is None else NetworkEgress(subnet, request.workspace_id, request.egress)
        )
        self._allowances = put_allowance(self._allowances, request.report_token, network)
        await self._write_allowances()

    async def _write_allowances(self) -> None:
        """Write what the gateway's proxy allows into the gateway, unless it holds that already.

        Raises ``PodmanFailed`` when Podman fails.
        """
        if self._allowances == self._written:
            return
        written = self._allowances
        await self._run(build_allow_write_arguments(self._runner_id), encode_allowances(written))
        self._written = written

    async def _make_networks(self, workspace_id: str) -> IPv4Network | None:
        """The subnet of the workspace ``workspace_id``'s run network, having created it and the
        runner's egress network, those missing; none when Podman lists it with none.

        Raises ``ContainerRefused`` when its pool has no subnet left or a network with other
        labels holds one's name, and ``PodmanFailed`` when Podman fails or prints what isn't its
        list of networks.
        """
        networks = _parse_networks(await self._run(build_network_list_arguments()))
        plan = choose_network_creations(
            self._gateway.run_subnets, networks, self._runner_id, workspace_id
        )
        if isinstance(plan, SubnetsExhausted | NetworkClash):
            raise ContainerRefused(plan.reason)
        for creation in plan:
            await self._run(build_network_create_arguments(creation))
        return find_run_subnet(networks, plan, self._runner_id, workspace_id)

    async def _find_gateway_step(self, request: GatewayTarget) -> GatewayStep:
        """What the runner does to have its gateway ready for ``request``, as Podman lists it.

        Raises ``PodmanFailed`` when Podman fails or prints what isn't its list of containers.
        """
        listed = await self._run(build_gateway_list_arguments(self._runner_id))
        return choose_gateway_step(_parse_gateways(listed), request, self._runner_id)

    async def _carry_out_gateway_step(
        self, step: GatewayStep, request: GatewayTarget, image: str
    ) -> bool:
        """Whether the runner's gateway was started afresh, from ``image``, taking ``step`` to
        have it relay to ``request``'s upstream from its workspace's run network.

        Raises ``PodmanFailed`` when Podman fails.
        """
        match step:
            case GatewayReady():
                return False
            case GatewayConnect(container_id=container_id):
                network = name_run_network(self._runner_id, request.workspace_id)
                await self._run(build_network_connect_arguments(network, container_id))
                return False
            case GatewayStart(removed=removed, networks=networks):
                if removed:
                    await self._run(build_remove_arguments(removed))
                await self._run(
                    build_gateway_run_arguments(request, image, self._runner_id, networks)
                )
                return True
            case _:
                assert_never(step)

    async def remove_network(self, workspace_id: str) -> NetworkRemoval:
        """What became of the workspace ``workspace_id``'s run network: removed, having
        disconnected the runner's gateway from it, or gone already; or left in place, the
        gateway still on it, as one a container other than the gateway is on. One request at a
        time, with those changing the gateway.

        Raises ``ContainerRefused`` when the runner's rules refuse the workspace's id, and
        ``PodmanFailed`` when Podman fails otherwise or prints what isn't its list.
        """
        reasons = check_run_network(RunNetwork(workspace_id), self._runner_id)
        if reasons:
            raise ContainerRefused(reasons[0])
        network = name_run_network(self._runner_id, workspace_id)
        async with self._gateway_lock:
            listed = _parse_listing(await self._run(build_network_users_arguments(network)))
            users = [NetworkUser(info.id, info.labels) for info in listed]
            detach = choose_network_detach(users, self._runner_id)
            if isinstance(detach, NetworkInUse):
                return NetworkRemoval.IN_USE
            for container_id in detach.container_ids:
                await self._run(build_network_disconnect_arguments(network, container_id))
            removal = await self._remove_network(network)
            if removal is NetworkRemoval.REMOVED:
                self._allowances = drop_allowance(self._allowances, workspace_id)
            return removal

    async def _remove_network(self, network: str) -> NetworkRemoval:
        """What became of ``network``: removed or gone already, or left in place as one a
        container is on.

        Raises ``PodmanFailed`` when Podman fails otherwise.
        """
        arguments = build_network_remove_arguments(network)
        status, _, errors = await self._run_with_status(arguments)
        removal = read_network_removal(status, errors.decode(errors="replace"))
        match removal:
            case NetworkRemoval.REMOVED | NetworkRemoval.IN_USE:
                return removal
            case NetworkRemoval.FAILED:
                raise PodmanFailed(_word_failure(arguments, status, errors))
            case _:
                assert_never(removal)

    async def remove_leftovers(self) -> None:
        """Remove every pod and container carrying the runner's label, such as those a runner
        with its id left behind when it crashed.

        Raises ``PodmanFailed`` when Podman fails.
        """
        await self.prune({})

    async def _check_own(self, container_id: str) -> None:
        """Refuse ``container_id`` unless it's one of the runner's containers.

        Raises ``ContainerRefused`` when it isn't, and ``PodmanFailed`` when Podman fails.
        """
        listed = _parse_listing(await self._run(build_own_arguments(container_id, self._runner_id)))
        # Podman lists every container whose id begins with the one asked for.
        own = select_own(listed, _read_labels, {}, self._runner_id)
        if container_id not in {info.id for info in own}:
            raise ContainerRefused(word_not_own(container_id, self._runner_id))

    async def _list_pods(self, labels: Mapping[str, str]) -> list[str]:
        """The ids of the runner's pods carrying every one of ``labels``.

        Raises ``ContainerRefused`` when the runner's rules refuse a label, and
        ``PodmanFailed`` when Podman fails or prints what isn't its list of pods.
        """
        listing = build_pod_list_arguments(labels, self._runner_id)
        if isinstance(listing, RunnerRefused):
            raise ContainerRefused(listing.reason)
        pods = _parse_pods(await self._run(listing.arguments))
        return [pod.id for pod in select_own(pods, _read_pod_labels, labels, self._runner_id)]

    async def _check_own_pod(self, pod_id: str) -> None:
        """Refuse ``pod_id`` unless it's one of the runner's pods.

        Raises ``ContainerRefused`` when it isn't, and ``PodmanFailed`` when Podman fails or
        prints what isn't its list of pods.
        """
        listed = _parse_pods(await self._run(build_own_pod_arguments(pod_id, self._runner_id)))
        own = select_own(listed, _read_pod_labels, {}, self._runner_id)
        if pod_id not in {pod.id for pod in own}:
            raise ContainerRefused(word_not_own_pod(pod_id, self._runner_id))

    async def _kill_recorded(self, container_id: str, pid_file: str) -> None:
        """Kill the command in ``container_id`` whose pid ``pid_file`` holds, if it still runs;
        Podman failing, as when the container is gone, leaves nothing to kill."""
        with contextlib.suppress(PodmanFailed):
            await self._run(build_signal_arguments(container_id, signal.SIGKILL, pid_file))

    async def _run(self, arguments: Sequence[str], given: bytes | None = None) -> str:
        """What Podman prints running ``arguments`` with ``given`` as its input, or none.

        Raises ``PodmanFailed`` when it can't start or exits other than 0.
        """
        status, output, errors = await self._run_with_status(arguments, given)
        if status != 0:
            raise PodmanFailed(_word_failure(arguments, status, errors))
        return output.decode(errors="replace")

    async def _run_with_status(
        self, arguments: Sequence[str], given: bytes | None = None
    ) -> tuple[int, bytes, bytes]:
        """The status Podman exits with running ``arguments`` with ``given`` as its input, or
        none, and what it prints to its stdout and its stderr.

        Raises ``PodmanFailed`` when it can't start.
        """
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
    """The message of Podman run with ``arguments`` exiting with ``status``, its stderr
    ``errors`` after it."""
    message = errors.decode(errors="replace").strip()
    return f"podman {arguments[0]} exited with {status}: {message}"


async def _pump_output(
    stream: asyncio.StreamReader, name: OutputStream, on_output: OutputSink
) -> bytes:
    """Hand everything ``stream``, the ``name`` stream, gives to ``on_output``, in chunks of at
    most ``CHUNK`` bytes, until its end, and return the last ``FAILURE_TAIL`` bytes of it."""
    tail = bytearray()
    while chunk := await stream.read(CHUNK):
        await on_output(name, chunk)
        tail += chunk
        del tail[:-FAILURE_TAIL]
    return bytes(tail)


def _read_image_id(image_id_file: Path) -> str:
    """The image id Podman wrote to ``image_id_file``, without ``IMAGE_ID_PREFIX``, as the
    bare id names the image everywhere Podman takes one.

    Raises ``PodmanFailed`` when it wrote none.
    """
    written = image_id_file.read_text().strip() if image_id_file.exists() else ""
    if not written:
        raise PodmanFailed("podman build wrote no image id")
    return written.removeprefix(IMAGE_ID_PREFIX)


def _count(items: Sequence[str]) -> tuple[str, ...]:
    """``items`` led by their number, as the relay reads each group of its arguments."""
    return (str(len(items)), *items)


def _build_podman_env(auth_file: str | None) -> dict[str, str]:
    """Orbit's environment without the variables Podman never gets, naming ``auth_file`` as
    the registry logins Podman reads, if given."""
    inherited = inherit_variables(
        os.environ, InheritedVariables.EVERY_VARIABLE, PODMAN_DROPPED_VARIABLES
    )
    return inherited if auth_file is None else {**inherited, "REGISTRY_AUTH_FILE": auth_file}


def _read_labels(info: ContainerInfo) -> Mapping[str, str]:
    """The labels ``info``'s container carries."""
    return info.labels


def _parse_listing(output: str) -> list[ContainerInfo]:
    """The containers ``podman ps --format json`` printed as ``output``, but pods' infra
    containers.

    Raises ``PodmanFailed`` when it isn't Podman's list of containers.
    """
    return [_describe_container(container) for container in _parse_containers(output)]


def _parse_containers(output: str) -> list[_ListedContainer]:
    """The containers ``podman ps --format json`` printed as ``output``, but pods' infra
    containers, which hold a pod's namespaces and go only with it.

    Raises ``PodmanFailed`` when it isn't Podman's list of containers.
    """
    try:
        containers = _LISTED.validate_json(output)
    except ValidationError as error:
        raise PodmanFailed(
            f"podman ps printed what isn't its list of containers: {error}"
        ) from None
    return [container for container in containers if not container.is_infra]


def _read_listed_labels(container: _ListedContainer) -> Mapping[str, str]:
    """The labels ``container`` carries."""
    return container.labels or {}


def _describe_container(container: _ListedContainer) -> ContainerInfo:
    """``container`` as the runner's port describes one."""
    return ContainerInfo(container.id, container.image, container.labels or {}, container.state)


def _read_pod_labels(pod: _ListedPod) -> Mapping[str, str]:
    """The labels ``pod`` carries."""
    return pod.labels or {}


def _parse_pods(output: str) -> list[_ListedPod]:
    """The pods ``podman pod ps --format json`` printed as ``output``.

    Raises ``PodmanFailed`` when it isn't Podman's list of pods.
    """
    try:
        return _LISTED_PODS.validate_json(output)
    except ValidationError as error:
        raise PodmanFailed(f"podman pod ps printed what isn't its list of pods: {error}") from None


def _parse_networks(output: str) -> list[ListedNetwork]:
    """The networks ``podman network ls --format json`` printed as ``output``.

    Raises ``PodmanFailed`` when it isn't Podman's list of networks.
    """
    try:
        networks = _LISTED_NETWORKS.validate_json(output)
    except ValidationError as error:
        raise PodmanFailed(
            f"podman network ls printed what isn't its list of networks: {error}"
        ) from None
    return [
        ListedNetwork(
            network.name,
            network.labels or {},
            tuple(subnet.subnet for subnet in network.subnets or ()),
        )
        for network in networks
    ]


def _parse_gateways(output: str) -> list[ListedGateway]:
    """The gateways ``podman ps --format json`` printed as ``output``.

    Raises ``PodmanFailed`` when it isn't Podman's list of containers.
    """
    try:
        containers = _LISTED_GATEWAYS.validate_json(output)
    except ValidationError as error:
        raise PodmanFailed(
            f"podman ps printed what isn't its list of containers: {error}"
        ) from None
    return [
        ListedGateway(
            container.id,
            (container.labels or {}).get(GATEWAY_LABEL, ""),
            container.state,
            tuple(container.networks or ()),
        )
        for container in containers
    ]


def _parse_images(output: str) -> list[ListedImage]:
    """The images ``podman images --format json`` printed as ``output``.

    Raises ``PodmanFailed`` when it isn't Podman's list of images.
    """
    try:
        images = _LISTED_IMAGES.validate_json(output)
    except ValidationError as error:
        raise PodmanFailed(
            f"podman images printed what isn't its list of images: {error}"
        ) from None
    return [
        ListedImage(image.id, image.labels or {}, image.created, image.parent or "")
        for image in images
    ]
