"""A habitat runtime that builds, slices and runs containers on paper, and one whose starts wait
at a gate, checkouts that are only names, an uploads folder found where it's told, a step runner
recording where each proof step ran, and a span noting the events recorded on it."""

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field

from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.application.ports import (
    ASYNCIO_STREAM_LIMIT,
    ContainerInfo,
    ContainerPlace,
    CopyChanges,
    MakeUploads,
    RunningProcess,
    RuntimeFailed,
    StartedContainer,
    StartedPod,
    TreeFailed,
)
from orbit.agent.domain.containers import (
    RUNNER_LABEL,
    WORKSPACE_LABEL,
    BuildSpec,
    ContainerSpec,
    RunNetwork,
)
from orbit.agent.domain.memory import Memory, convert_megabytes
from orbit.agent.domain.registries_conf import RegistryPlan
from orbit.agent.domain.runner_networks import GatewayTarget
from orbit.agent.domain.stray_processes import ProcessIdentity
from orbit.agent.domain.verification import StepOutcome, StepPassed, VerificationStep
from orbit.tracing import Attributes, AttributeValue, NoSpan
from tests.waiting import eventually

HABITAT_ID = "sha256:habitat"
"""The id of the image :class:`FakeBuildRuntime` builds."""

SLICE_ID = "sha256:slice"
"""The id of the slice :class:`FakeBuildRuntime` adds."""

GATEWAY_URL = "http://orbit-gateway-fake:8080/mcp"
"""The MCP URL :class:`FakeBuildRuntime`'s gateway answers."""

BUILD_LINES = ("STEP 1/2: FROM debian", "STEP 2/2: RUN true")
"""The lines :class:`FakeBuildRuntime`'s builds print."""

SLICE_LINES = ("COPY /opt/orbit-tools/bin",)
"""The lines :class:`FakeBuildRuntime`'s slices print."""

FAKE_RUNNER_ID = "fake-runner"
"""The runner :class:`FakeBuildRuntime` takes images labelled with as its own."""


@dataclass(frozen=True)
class FakeImage:
    """An image :class:`FakeBuildRuntime` holds, carrying ``labels``, used by a container when
    ``in_use``, built on the image ``parent``, if any."""

    labels: Mapping[str, str]
    in_use: bool = False
    parent: str | None = None


@dataclass(frozen=True)
class SliceAsked:
    """A slice the runtime was asked to add: from ``tools_image`` onto ``habitat_image``,
    labelled ``labels``."""

    habitat_image: str
    tools_image: str
    labels: Mapping[str, str]


@dataclass(frozen=True)
class Answer:
    """How a command a fake runtime spawns comes out: it exits with ``status``, at once, or
    keeps running while that's none, printing ``output``."""

    status: int | None
    output: str = ""


@dataclass(frozen=True)
class Spawned:
    """A command a fake runtime was asked to spawn: ``command``, in the container
    ``container_id``, in ``cwd``, with the variables ``env``, its streams reading lines of up
    to ``limit`` bytes."""

    container_id: str
    command: tuple[str, ...]
    cwd: str
    env: Mapping[str, str]
    limit: int


Answers = Callable[[Spawned], Answer]
"""How each command a fake runtime spawns comes out."""


class AnsweredProcess:
    """A process that came out as ``answer`` says: exited, or running until it's killed, as
    leaving its spawn does."""

    def __init__(self, answer: Answer) -> None:
        self.answer = answer
        self.killed = False

    @property
    def stdin(self) -> None:
        return None

    @property
    def stdout(self) -> None:
        return None

    @property
    def stderr(self) -> None:
        return None

    @property
    def returncode(self) -> int | None:
        return self.answer.status

    async def wait(self) -> int:
        assert self.answer.status is not None, "a running process was waited on"
        return self.answer.status

    async def communicate(self) -> tuple[bytes, bytes]:
        await self.wait()
        return self.answer.output.encode(), b""

    def send_signal(self, signal: int) -> None:
        self.killed = True


FAKE_CAPACITY = convert_megabytes(16384)
"""The memory a :class:`FakeBuildRuntime` can give containers at first."""


class FakeBuildRuntime:
    """Records each build in :attr:`builds`, each slice in :attr:`slices`, each container it
    starts in :attr:`started`, numbered ``container-<n>``, at ``10.213.1.<n + 1>`` when it's on a
    run network, and each it stops in
    :attr:`stopped`. A build prints :data:`BUILD_LINES` and gives :attr:`habitat_id`, at first
    :data:`HABITAT_ID`, or, given a ``build_failure``, raises :class:`RuntimeFailed` with it; a
    slice prints :data:`SLICE_LINES` and gives :attr:`slice_id`, at first :data:`SLICE_ID`, or,
    given a ``slice_failure``, raises with it; each image built or sliced is held in
    :attr:`images`, labelled as its own and as asked, a slice built on its habitat image; given
    a :attr:`slice_gate`, a slice, once recorded, waits for it to be set. Given a
    ``start_failure``, starting raises with it, starting nothing; given a ``stop_failure``,
    stopping raises with it, leaving the container running. It lists the containers running,
    and a prune, recorded in :attr:`prunes`, stops those of them carrying its labels, or, while
    :attr:`prune_failure` is set, raises with it, stopping none. Removing images takes from
    :attr:`images`, by id, those labelled as :data:`FAKE_RUNNER_ID`'s and the workspace's, not
    kept, not built on by a kept one, directly or through others, and not in use; given a
    ``remove_failure``, it raises with it, removing none. Each gateway asked for is recorded in
    :attr:`gateways` and answered with :attr:`gateway_url`, at first :data:`GATEWAY_URL`, or,
    while :attr:`gateway_failure` is set, raises with it. Each workspace whose run network it's
    asked to remove is recorded in :attr:`removed_networks`, unless :attr:`network_failure` is
    set, when it raises with it. Its capacity is :attr:`memory_capacity`, at first
    :data:`FAKE_CAPACITY`. Each registry plan it's asked to make its registries is recorded in
    :attr:`registries`, unless :attr:`registries_failure` is set, when it raises with it. It
    runs no commands, until :attr:`answers` is set: each it's asked
    to spawn then, recorded in :attr:`spawned`, comes out as that says, those running killed as
    their spawn is left. It lists no processes; each pod it starts is in :attr:`pods`, with
    the containers it holds, and each it stops in :attr:`stopped_pods`."""

    def __init__(
        self,
        build_failure: str | None = None,
        *,
        slice_failure: str | None = None,
        start_failure: str | None = None,
        stop_failure: str | None = None,
        remove_failure: str | None = None,
    ) -> None:
        self.build_failure = build_failure
        self.slice_failure = slice_failure
        self.start_failure = start_failure
        self.stop_failure = stop_failure
        self.remove_failure = remove_failure
        self.gateway_failure: str | None = None
        self.gateway_url = GATEWAY_URL
        self.gateways: list[GatewayTarget] = []
        self.network_failure: str | None = None
        self.removed_networks: list[str] = []
        self.memory_capacity = FAKE_CAPACITY
        self.registries: list[RegistryPlan] = []
        self.registries_failure: str | None = None
        self.slice_gate: asyncio.Event | None = None
        self.images: dict[str, FakeImage] = {}
        self.habitat_id = HABITAT_ID
        self.slice_id = SLICE_ID
        self.builds: list[BuildSpec] = []
        self.slices: list[SliceAsked] = []
        self.started: list[tuple[str, ContainerSpec]] = []
        self.stopped: list[str] = []
        self.pods: dict[str, tuple[str, ...]] = {}
        self.pod_labels: dict[str, Mapping[str, str]] = {}
        self.stopped_pods: list[str] = []
        self.answers: Answers | None = None
        self.spawned: list[Spawned] = []
        self.prunes: list[Mapping[str, str]] = []
        self.prune_failure: str | None = None

    @property
    def running(self) -> list[str]:
        """The containers started and not stopped."""
        return [name for name, _ in self.started if name not in self.stopped]

    async def start(self, spec: ContainerSpec) -> StartedContainer:
        if self.start_failure is not None:
            raise RuntimeFailed(self.start_failure)
        number = len(self.started) + 1
        name = f"container-{number}"
        self.started.append((name, spec))
        address = f"10.213.1.{number + 1}" if isinstance(spec.network, RunNetwork) else None
        return StartedContainer(name, address)

    async def start_pod(
        self, specs: Sequence[ContainerSpec], labels: Mapping[str, str]
    ) -> StartedPod:
        """Start a container of each of ``specs``, as :meth:`start` does, as one pod."""
        container_ids = tuple([(await self.start(spec)).container_id for spec in specs])
        pod_id = f"pod-{len(self.pods) + 1}"
        self.pods[pod_id] = container_ids
        self.pod_labels[pod_id] = dict(labels)
        return StartedPod(pod_id, container_ids)

    async def stop_pod(self, pod_id: str) -> None:
        """Stop the pod's containers, as :meth:`stop` does."""
        for container_id in self.pods[pod_id]:
            await self.stop(container_id)
        self.stopped_pods.append(pod_id)

    def specs_of(self, pod_id: str) -> list[ContainerSpec]:
        """The specs of the containers the pod ``pod_id`` holds, in order."""
        started = dict(self.started)
        return [started[container_id] for container_id in self.pods[pod_id]]

    @contextlib.asynccontextmanager
    async def spawn(
        self,
        container_id: str,
        command: Sequence[str],
        cwd: str,
        env: Mapping[str, str],
        limit: int = ASYNCIO_STREAM_LIMIT,
    ) -> AsyncIterator[RunningProcess]:
        if self.answers is None:
            raise RuntimeFailed("the fake runtime runs no commands")
        spawned = Spawned(container_id, tuple(command), cwd, dict(env), limit)
        self.spawned.append(spawned)
        process = AnsweredProcess(self.answers(spawned))
        try:
            yield process
        finally:
            process.send_signal(9)

    async def stop(self, container_id: str) -> None:
        await asyncio.sleep(0)  # Stopping takes a while, as asking Podman does.
        if self.stop_failure is not None:
            raise RuntimeFailed(self.stop_failure)
        self.stopped.append(container_id)

    async def list_containers(self, labels: Mapping[str, str]) -> list[ContainerInfo]:
        return [
            ContainerInfo(name, spec.image, dict(spec.labels), "running")
            for name, spec in self.started
            if name in self.running and labels.items() <= spec.labels.items()
        ]

    async def prune(self, labels: Mapping[str, str]) -> None:
        self.prunes.append(dict(labels))
        if self.prune_failure is not None:
            raise RuntimeFailed(self.prune_failure)
        self.stopped.extend(info.id for info in await self.list_containers(labels))

    async def list_processes(self, container_id: str) -> frozenset[ProcessIdentity]:
        raise RuntimeFailed("the fake build runtime lists no processes")

    async def build(self, spec: BuildSpec, on_line: Callable[[str], None]) -> str:
        self.builds.append(spec)
        for line in BUILD_LINES:
            on_line(line)
        if self.build_failure is not None:
            raise RuntimeFailed(self.build_failure)
        self.images[self.habitat_id] = FakeImage({**spec.labels, RUNNER_LABEL: FAKE_RUNNER_ID})
        return self.habitat_id

    async def add_slice(
        self,
        habitat_image: str,
        tools_image: str,
        labels: Mapping[str, str],
        on_line: Callable[[str], None],
    ) -> str:
        self.slices.append(SliceAsked(habitat_image, tools_image, labels))
        if self.slice_gate is not None:
            await self.slice_gate.wait()
        for line in SLICE_LINES:
            on_line(line)
        if self.slice_failure is not None:
            raise RuntimeFailed(self.slice_failure)
        self.images[self.slice_id] = FakeImage(
            {**labels, RUNNER_LABEL: FAKE_RUNNER_ID}, parent=habitat_image
        )
        return self.slice_id

    async def ensure_gateway(self, target: GatewayTarget) -> str:
        await asyncio.sleep(0)  # Readying it takes a while, as asking Podman does.
        self.gateways.append(target)
        if self.gateway_failure is not None:
            raise RuntimeFailed(self.gateway_failure)
        return self.gateway_url

    async def find_capacity(self) -> Memory:
        return self.memory_capacity

    async def configure_registries(self, plan: RegistryPlan) -> None:
        if self.registries_failure is not None:
            raise RuntimeFailed(self.registries_failure)
        self.registries.append(plan)

    async def remove_network(self, workspace_id: str) -> None:
        await asyncio.sleep(0)  # Removing it takes a while, as asking Podman does.
        if self.network_failure is not None:
            raise RuntimeFailed(self.network_failure)
        self.removed_networks.append(workspace_id)

    async def remove_images(self, workspace_id: str, keep: Collection[str]) -> frozenset[str]:
        if self.remove_failure is not None:
            raise RuntimeFailed(self.remove_failure)
        kept = {*keep, *find_ancestors(self.images, keep)}
        removed = frozenset(
            image_id
            for image_id, image in self.images.items()
            if is_removable(image_id, image, workspace_id, kept)
        )
        self.images = {
            image_id: image for image_id, image in self.images.items() if image_id not in removed
        }
        return removed


async def is_gating(memory: ContainerMemory, limit: Memory) -> bool:
    """Whether ``memory`` holds a second container limited to ``limit`` waiting while a first
    holds as much, rather than letting it start at once."""
    async with memory.hold("w", "s", "t1", limit):
        entered = asyncio.Event()

        async def hold_second() -> None:
            async with memory.hold("w", "s", "t2", limit):
                entered.set()

        second = asyncio.create_task(hold_second())
        await eventually(lambda: entered.is_set() or memory.find_waits("w", "s"))
        waiting = not entered.is_set()
        second.cancel()
        await asyncio.gather(second, return_exceptions=True)
    return waiting


def find_ancestors(
    images: Mapping[str, FakeImage], keep: Collection[str], seen: frozenset[str] = frozenset()
) -> frozenset[str]:
    """The ids of the images among ``images`` that those of ``keep`` are built on, directly or
    through others, but those in ``seen``."""
    parents = {image.parent for image_id, image in images.items() if image_id in keep}
    found = frozenset(parent for parent in parents if parent is not None) - seen - set(keep)
    return found | find_ancestors(images, found, seen | found | set(keep)) if found else found


def is_removable(image_id: str, image: FakeImage, workspace_id: str, keep: Collection[str]) -> bool:
    """Whether :class:`FakeBuildRuntime` may remove ``image``, ``image_id``, with the images of
    the workspace ``workspace_id`` but ``keep``: it's labelled as :data:`FAKE_RUNNER_ID`'s and
    the workspace's, isn't kept, and no container uses it."""
    own = {RUNNER_LABEL: FAKE_RUNNER_ID, WORKSPACE_LABEL: workspace_id}
    return own.items() <= image.labels.items() and image_id not in keep and not image.in_use


class GatedStartRuntime(FakeBuildRuntime):
    """A build runtime whose starts wait for :attr:`gate`, :attr:`starting` set once one does."""

    def __init__(self, start_failure: str | None = None) -> None:
        super().__init__(start_failure=start_failure)
        self.gate = asyncio.Event()
        self.starting = asyncio.Event()

    async def start(self, spec: ContainerSpec) -> StartedContainer:
        self.starting.set()
        await self.gate.wait()
        return await super().start(spec)


HOMES = "/state/homes/orbit-agent"
"""Where :class:`FakeIdentityStates` keeps identities' states."""


class FakeIdentityStates:
    """Identity states kept at :data:`HOMES`, recording each identity and runtime prepared."""

    def __init__(self) -> None:
        self.prepared: list[tuple[str, str]] = []

    async def prepare(self, identity: str, runtime: str) -> str:
        self.prepared.append((identity, runtime))
        return HOMES


CHECKOUTS = "/state/checkouts"
"""Where :class:`FakeCheckouts` says its checkouts are."""


class FakeCheckouts:
    """Checkouts that are only paths, ``/state/checkouts/<workspace>/<name>``: each made is in
    :attr:`made`, with its commit, each dropped in :attr:`dropped`, both in order in
    :attr:`calls`, and those in :attr:`left`, by name, are found as left from earlier; the files
    written into each are in :attr:`written`, and each workroom made is in :attr:`workrooms`.
    :attr:`copy_changes` holds the files changed in each, by path, as :meth:`read_changes` tells
    them, and a ``read_failure`` has it raise :class:`TreeFailed` instead.
    Given a ``make_failure``, making raises :class:`TreeFailed` with it, recording nothing; given
    a ``drop_failure``, dropping raises :class:`TreeFailed` with it once the drop is recorded."""

    def __init__(self, drop_failure: str | None = None, make_failure: str | None = None) -> None:
        self.drop_failure = drop_failure
        self.make_failure = make_failure
        self.calls: list[tuple[str, str]] = []
        self.made: list[tuple[str, str]] = []
        self.dropped: list[str] = []
        self.left: dict[str, str] = {}
        self.written: list[tuple[str, dict[str, str | None]]] = []
        self.workrooms: list[str] = []
        self.copy_changes: dict[str, dict[str, str | None]] = {}
        self.read_failure: str | None = None

    async def make(self, workspace_id: str, commit: str, name: str) -> str:
        if self.make_failure is not None:
            raise TreeFailed(self.make_failure)
        path = f"{CHECKOUTS}/{workspace_id}/{name}"
        self.calls.append(("make", path))
        self.made.append((path, commit))
        return path

    async def make_workroom(self, workspace_id: str, name: str) -> str:
        if self.make_failure is not None:
            raise TreeFailed(self.make_failure)
        path = f"{CHECKOUTS}/{workspace_id}/{name}"
        self.calls.append(("make", path))
        self.workrooms.append(path)
        return path

    async def collect(self, path: str, message: str) -> str | None:
        return None

    async def read_changes(self, path: str, base: str) -> CopyChanges:
        if self.read_failure is not None:
            raise TreeFailed(self.read_failure)
        return CopyChanges(base, dict(self.copy_changes.get(path, {})))

    async def write_files(self, path: str, files: Mapping[str, str | None]) -> None:
        self.written.append((path, dict(files)))

    async def drop(self, path: str) -> None:
        await asyncio.sleep(0)  # Dropping takes a while, as deleting a tree does.
        self.calls.append(("drop", path))
        self.dropped.append(path)
        if self.drop_failure is not None:
            raise TreeFailed(self.drop_failure)

    async def find(self, workspace_id: str, name: str) -> str | None:
        return self.left.get(name)


@dataclass(frozen=True)
class StepRun:
    """A step run: the step ``name``, in ``root``, in ``place``."""

    name: str
    root: str
    place: ContainerPlace


class PlacedSteps:
    """A step runner recording each run in :attr:`runs`; a step passes printing ``ok`` unless
    ``outcomes`` gives its outcome by name. While :attr:`gate` is set, each run waits for it
    first."""

    def __init__(self, outcomes: Mapping[str, StepOutcome] | None = None) -> None:
        self.outcomes = dict(outcomes or {})
        self.runs: list[StepRun] = []
        self.gate: asyncio.Event | None = None

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.runs.append(StepRun(step.name, root, place))
        if self.gate is not None:
            await self.gate.wait()
        return self.outcomes.get(step.name, StepPassed("ok"))


def uploads_at(path: str | None) -> MakeUploads:
    """Finds the uploads folder at ``path`` each time it's asked, or never, when it's none."""

    async def find() -> str | None:
        return path

    return find


@dataclass(frozen=True, eq=False)
class EventSpan(NoSpan):
    """A span noting the ``events`` recorded on it, each by its name with its attributes."""

    events: list[tuple[str, dict[str, AttributeValue]]] = field(default_factory=list)

    def event(self, name: str, attributes: Attributes | None = None) -> None:
        self.events.append((name, dict(attributes or {})))
