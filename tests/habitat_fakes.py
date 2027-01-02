import asyncio
import contextlib
import posixpath
from collections.abc import AsyncIterator, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta

from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.application.container_steps import RunEnv
from orbit.agent.application.ports import (
    PLAIN_READING,
    CheckoutFailed,
    ContainerInfo,
    ContainerPlace,
    CopyChanges,
    CopyFileReadFailed,
    FilesTooLarge,
    IdentityStateFailed,
    MakeUploads,
    ProcessReading,
    RunningProcess,
    RunStep,
    RuntimeFailed,
    SpecCopyFailed,
    StartedContainer,
    StartedPod,
    StepRunner,
    TreeFailed,
)
from orbit.agent.domain.cgroup_memory import NO_PEAKS, MemoryPeaks, MemoryWatch, ProcessEnding
from orbit.agent.domain.command_endings import FileEnds
from orbit.agent.domain.containers import (
    RUNNER_LABEL,
    WORKSPACE_LABEL,
    BuildSpec,
    ContainerSpec,
    MountMode,
    RunNetwork,
)
from orbit.agent.domain.memory import Memory, convert_megabytes
from orbit.agent.domain.mounts import (
    RunKey,
    SpecMount,
    find_conversation_root,
    find_run_conversation_root,
    find_run_conversations,
    find_run_folder,
    is_run_key_valid,
)
from orbit.agent.domain.path_segments import is_path_segment
from orbit.agent.domain.proofs import HiddenVariant
from orbit.agent.domain.registries_conf import RegistryPlan
from orbit.agent.domain.runner_networks import GatewayTarget
from orbit.agent.domain.spec_folder import SpecExclusion
from orbit.agent.domain.step_images import StepImage
from orbit.agent.domain.stray_processes import ProcessIdentity
from orbit.agent.domain.verification import StepFailed, StepOutcome, StepPassed, VerificationStep
from orbit.tracing import Attributes, AttributeValue, NoSpan
from tests.memory_fakes import as_pod
from tests.waiting import eventually, take_a_while

HABITAT_ID = "sha256:habitat"

SLICE_ID = "sha256:slice"

GATEWAY_URL = "http://orbit-gateway-fake:8080/mcp"

BUILD_LINES = ("STEP 1/2: FROM debian", "STEP 2/2: RUN true")

SLICE_LINES = ("COPY /opt/orbit-tools/bin",)

FAKE_RUNNER_ID = "fake-runner"
"""The runner :class:`FakeBuildRuntime` takes images labelled with as its own."""


@dataclass(frozen=True)
class FakeImage:
    labels: Mapping[str, str]
    in_use: bool = False
    parent: str | None = None


@dataclass(frozen=True)
class SliceAsked:
    habitat_image: str
    tools_image: str
    labels: Mapping[str, str]


@dataclass(frozen=True)
class Answer:
    """How a command a fake runtime spawns comes out: it exits with ``status`` at once, or keeps
    running while that's none, printing ``output``."""

    status: int | None
    output: str = ""


@dataclass(frozen=True)
class Spawned:
    container_id: str
    command: tuple[str, ...]
    cwd: str
    env: Mapping[str, str]
    limit: int
    memory_watch: MemoryWatch = "unwatched"


Answers = Callable[[Spawned], Answer]


class AnsweredProcess:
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

    @property
    def ending(self) -> ProcessEnding:
        return "exited"

    async def wait(self) -> int:
        assert self.answer.status is not None, "a running process was waited on"
        return self.answer.status

    async def communicate(self) -> tuple[bytes, bytes]:
        await self.wait()
        return self.answer.output.encode(), b""

    def send_signal(self, signal: int) -> None:
        self.killed = True


FAKE_CAPACITY = convert_megabytes(16384)


class FakeBuildRuntime:
    """A habitat runtime on paper, noting each build, slice, container started and stopped, prune,
    gateway, network removal, registry plan and pod in its lists, and each run network address it
    gives in :attr:`given_addresses`. Each ``_failure`` given or set is what its operation raises,
    doing nothing; it runs no commands until :attr:`answers` says how each comes out, and given a
    :attr:`slice_gate`, a slice, once recorded, waits for it. Every running container's memory use
    is :attr:`memory_use`, none unless a test sets it, and its CPU use what :attr:`cpu_usage` holds
    for it, none unless a test sets it; each read is noted in :attr:`cpu_reads`, reading a stopped
    container's fails, and every read fails with :attr:`cpu_failure` while that is set."""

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
        self.given_addresses: dict[str, str] = {}
        self.pods: dict[str, tuple[str, ...]] = {}
        self.pod_labels: dict[str, Mapping[str, str]] = {}
        self.stopped_pods: list[str] = []
        self.answers: Answers | None = None
        self.spawned: list[Spawned] = []
        self.prunes: list[Mapping[str, str]] = []
        self.prune_failure: str | None = None
        self.memory_use: MemoryPeaks = NO_PEAKS
        self.memory_failure: str | None = None
        self.cpu_usage: dict[str, timedelta] = {}
        self.cpu_failure: str | None = None
        self.cpu_reads: list[str] = []

    @property
    def running(self) -> list[str]:
        return [name for name, _ in self.started if name not in self.stopped]

    async def start(self, spec: ContainerSpec) -> StartedContainer:
        if self.start_failure is not None:
            raise RuntimeFailed(self.start_failure)
        number = len(self.started) + 1
        name = f"container-{number}"
        self.started.append((name, spec))
        if not isinstance(spec.network, RunNetwork):
            return StartedContainer(name)
        self.given_addresses[name] = f"10.213.1.{number + 1}"
        return StartedContainer(name, self.given_addresses[name])

    async def start_pod(
        self, specs: Sequence[ContainerSpec], labels: Mapping[str, str]
    ) -> StartedPod:
        container_ids = tuple([(await self.start(spec)).container_id for spec in specs])
        pod_id = f"pod-{len(self.pods) + 1}"
        self.pods[pod_id] = container_ids
        self.pod_labels[pod_id] = dict(labels)
        return StartedPod(pod_id, container_ids)

    async def stop_pod(self, pod_id: str) -> None:
        for container_id in self.pods[pod_id]:
            await self.stop(container_id)
        self.stopped_pods.append(pod_id)

    def specs_of(self, pod_id: str) -> list[ContainerSpec]:
        started = dict(self.started)
        return [started[container_id] for container_id in self.pods[pod_id]]

    @contextlib.asynccontextmanager
    async def spawn(
        self,
        container_id: str,
        command: Sequence[str],
        cwd: str,
        env: Mapping[str, str],
        reading: ProcessReading = PLAIN_READING,
    ) -> AsyncIterator[RunningProcess]:
        if self.answers is None:
            raise RuntimeFailed("the fake runtime runs no commands")
        spawned = Spawned(
            container_id, tuple(command), cwd, dict(env), reading.limit, reading.memory_watch
        )
        self.spawned.append(spawned)
        process = AnsweredProcess(self.answers(spawned))
        try:
            yield process
        finally:
            process.send_signal(9)

    async def stop(self, container_id: str) -> None:
        await take_a_while()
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
        await take_a_while()
        self.gateways.append(target)
        if self.gateway_failure is not None:
            raise RuntimeFailed(self.gateway_failure)
        return self.gateway_url

    async def find_capacity(self) -> Memory:
        return self.memory_capacity

    async def read_memory_use(self, container_id: str) -> MemoryPeaks:
        if self.memory_failure is not None:
            raise RuntimeFailed(self.memory_failure)
        return self.memory_use if container_id in self.running else NO_PEAKS

    async def read_cpu_use(self, container_id: str) -> timedelta:
        self.cpu_reads.append(container_id)
        if self.cpu_failure is not None:
            raise RuntimeFailed(self.cpu_failure)
        if container_id not in self.running:
            raise RuntimeFailed(f"no container {container_id}")
        return self.cpu_usage.get(container_id, timedelta())

    async def configure_registries(self, plan: RegistryPlan) -> None:
        if self.registries_failure is not None:
            raise RuntimeFailed(self.registries_failure)
        self.registries.append(plan)

    async def remove_network(self, workspace_id: str) -> None:
        await take_a_while()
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
    async with memory.hold("w", "s", "t1", limit, as_pod("ahead")):
        entered = asyncio.Event()

        async def hold_second() -> None:
            async with memory.hold("w", "s", "t2", limit, as_pod("ahead")):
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
    parents = {image.parent for image_id, image in images.items() if image_id in keep}
    found = frozenset(parent for parent in parents if parent is not None) - seen - set(keep)
    return found | find_ancestors(images, found, seen | found | set(keep)) if found else found


def is_removable(image_id: str, image: FakeImage, workspace_id: str, keep: Collection[str]) -> bool:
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


class FakeIdentityStates:
    """Identity states that are only paths under :data:`HOMES`, noting each prepared; a
    ``conversation_failure`` has preparing conversations raise :class:`IdentityStateFailed`, as
    :attr:`removal_failure` has removing runs' folders. :attr:`run_folders` holds the runs'
    folders prepared and not yet removed, each held by this process, so removing dead runs'
    folders removes none of them."""

    def __init__(self, conversation_failure: str | None = None) -> None:
        self.conversation_failure = conversation_failure
        self.removal_failure: str | None = None
        self.prepared: list[tuple[str, str]] = []
        self.conversations: list[tuple[str, str, str, str]] = []
        self.run_folders: set[str] = set()
        self.removed: list[tuple[str, RunKey]] = []
        self.removed_all: list[tuple[str, str]] = []
        self.removed_dead: list[str] = []

    async def prepare(self, identity: str, runtime: str) -> str:
        self.prepared.append((identity, runtime))
        return HOMES

    async def prepare_conversations(
        self, identity: str, runtime: str, workspace_id: str, role: str
    ) -> str:
        if self.conversation_failure is not None:
            raise IdentityStateFailed(self.conversation_failure)
        self.conversations.append((identity, runtime, workspace_id, role))
        return find_conversation_root(HOMES, workspace_id, role, runtime)

    async def prepare_run_conversation(self, identity: str, runtime: str, run: RunKey) -> str:
        check_run_segments(run)
        if self.conversation_failure is not None:
            raise IdentityStateFailed(self.conversation_failure)
        folder = find_run_conversation_root(HOMES, run, runtime)
        self.run_folders.add(folder)
        return folder

    async def remove_run_conversation(self, identity: str, run: RunKey) -> None:
        check_run_segments(run)
        self.removed.append((identity, run))
        if self.removal_failure is not None:
            raise IdentityStateFailed(self.removal_failure)
        folder = find_run_folder(HOMES, run)
        self.run_folders = {each for each in self.run_folders if posixpath.dirname(each) != folder}

    async def remove_run_conversations(self, identity: str, orbit_id: str) -> None:
        if not is_path_segment(orbit_id):
            raise IdentityStateFailed(f"{orbit_id!r} must be one path segment")
        self.removed_all.append((identity, orbit_id))
        if self.removal_failure is not None:
            raise IdentityStateFailed(self.removal_failure)
        runs = find_run_conversations(HOMES, orbit_id)
        self.run_folders = {each for each in self.run_folders if not each.startswith(f"{runs}/")}

    async def remove_dead_run_conversations(self, identity: str) -> None:
        self.removed_dead.append(identity)
        if self.removal_failure is not None:
            raise IdentityStateFailed(self.removal_failure)


def check_run_segments(run: RunKey) -> None:
    if not is_run_key_valid(run):
        raise IdentityStateFailed(
            f"{run.orbit_id!r}, {run.workspace_id!r} and {run.run_id!r} must each be one path"
            " segment"
        )


CHECKOUTS = "/state/checkouts"


def hold_no_files(commit: str) -> Mapping[str, str]:
    return {}


class FakeCheckouts:
    """Checkouts that are only paths, ``/state/checkouts/<workspace>/<name>``, noting each made,
    dropped and written in its lists; those in :attr:`left` are found as left from earlier. A
    ``make_failure``, ``drop_failure`` or ``read_failure`` has making, dropping (once it's noted) or
    reading changes raise :class:`TreeFailed`, a checkout's make :class:`CheckoutFailed`, as
    :attr:`keep_failure` has keeping a directory and :attr:`ends_failure` reading a file's ends;
    a ``copy_read_failure`` has reading files that changed raise :class:`CopyFileReadFailed`;
    :attr:`asked` notes the names each read of files asked for and :attr:`read_bases` the base
    it was given, :attr:`syncs` the checkout of each read that catches the mirror up and
    :attr:`read_starts` the start each read since a start was given, :attr:`starts` the
    commit each checkout shares with the base by path, the base
    itself for one it doesn't name, :attr:`commit_files` gives the files each commit holds, by
    path, :attr:`committed_reads` notes the commit each read of one of them asked for, and
    :attr:`files` holds the bytes of the files written by path, as :meth:`write_in_tmp` writes
    them. :attr:`heads` holds the commit each checkout is at by path, which each move notes in
    :attr:`moves`; a :attr:`move_failure`, or a commit in :attr:`missing_commits`, has moving
    raise :class:`TreeFailed`, the checkout left where it was."""

    def __init__(self, drop_failure: str | None = None, make_failure: str | None = None) -> None:
        self.drop_failure = drop_failure
        self.make_failure = make_failure
        self.calls: list[tuple[str, str]] = []
        self.made: list[tuple[str, str]] = []
        self.dropped: list[str] = []
        self.left: dict[str, str] = {}
        self.written: list[tuple[str, dict[str, str | None]]] = []
        self.workrooms: list[str] = []
        self.tmp_workrooms: list[str] = []
        self.copy_changes: dict[str, dict[str, str | None]] = {}
        self.starts: dict[str, str] = {}
        self.read_failure: str | None = None
        self.copy_read_failure: str | None = None
        self.keep_failure: str | None = None
        self.asked: list[tuple[str, tuple[str, ...]]] = []
        self.read_bases: list[str] = []
        self.syncs: list[str] = []
        self.read_starts: list[str] = []
        self.commit_files: Callable[[str], Mapping[str, str]] = hold_no_files
        self.committed_reads: list[str] = []
        self.files: dict[str, bytes] = {}
        self.ends_failure: str | None = None
        self.heads: dict[str, str] = {}
        self.moves: list[tuple[str, str]] = []
        self.move_failure: str | None = None
        self.missing_commits: set[str] = set()

    def write_in_tmp(self, path: str, data: bytes) -> None:
        """Write ``data`` to the file a container sees at ``path`` in the last tmp workroom."""
        self.files[f"{self.tmp_workrooms[-1]}/{posixpath.basename(path)}"] = data

    async def make(self, workspace_id: str, commit: str, name: str) -> str:
        if self.make_failure is not None:
            raise CheckoutFailed(self.make_failure)
        path = f"{CHECKOUTS}/{workspace_id}/{name}"
        self.calls.append(("make", path))
        self.made.append((path, commit))
        self.heads[path] = commit
        return path

    async def move(self, path: str, commit: str) -> None:
        if path not in self.heads:
            raise TreeFailed(f"{path} isn't a checkout.")
        if self.move_failure is not None:
            raise TreeFailed(self.move_failure)
        if commit in self.missing_commits:
            raise TreeFailed(f"The mirror has no commit {commit}.")
        self.moves.append((path, commit))
        self.heads[path] = commit

    async def make_workroom(self, workspace_id: str, name: str) -> str:
        if self.make_failure is not None:
            raise TreeFailed(self.make_failure)
        path = f"{CHECKOUTS}/{workspace_id}/{name}"
        self.calls.append(("make", path))
        self.workrooms.append(path)
        return path

    async def make_tmp_workroom(self, workspace_id: str, name: str) -> str:
        path = await self.make_workroom(workspace_id, name)
        self.tmp_workrooms.append(path)
        return path

    async def keep_directory(self, workspace_id: str, name: str) -> str:
        if self.keep_failure is not None:
            raise TreeFailed(self.keep_failure)
        return f"{CHECKOUTS}/{workspace_id}/{name}"

    async def collect(self, path: str, message: str) -> str | None:
        return None

    async def read_changes(self, path: str, base: str) -> CopyChanges:
        self.syncs.append(path)
        return self._read_changes(path, self.starts.get(path, base))

    def _read_changes(self, path: str, start: str) -> CopyChanges:
        if self.read_failure is not None:
            raise TreeFailed(self.read_failure)
        return CopyChanges(start, dict(self.copy_changes.get(path, {})))

    async def read_files(
        self, path: str, base: str, names: Collection[str], max_bytes: int
    ) -> CopyChanges | FilesTooLarge:
        self.read_bases.append(base)
        self.syncs.append(path)
        return self._read_named(path, self.starts.get(path, base), names, max_bytes)

    async def read_files_since(
        self, path: str, start: str, names: Collection[str], max_bytes: int
    ) -> CopyChanges | FilesTooLarge:
        self.read_starts.append(start)
        return self._read_named(path, start, names, max_bytes)

    def _read_named(
        self, path: str, start: str, names: Collection[str], max_bytes: int
    ) -> CopyChanges | FilesTooLarge:
        self.asked.append((path, tuple(names)))
        changes = self._read_changes(path, start)
        files = {name: text for name, text in changes.files.items() if name in names}
        self._fail_copy_read(files)
        size = sum(len(text.encode()) for text in files.values() if text is not None)
        return FilesTooLarge(size) if size > max_bytes else CopyChanges(changes.start, files)

    def _fail_copy_read(self, files: Mapping[str, str | None]) -> None:
        if files and self.copy_read_failure is not None:
            raise CopyFileReadFailed(self.copy_read_failure)

    async def read_committed_file(
        self, path: str, commit: str, name: str, max_bytes: int
    ) -> str | FilesTooLarge | None:
        if self.read_failure is not None:
            raise TreeFailed(self.read_failure)
        self.committed_reads.append(commit)
        text = self.commit_files(commit).get(name)
        if text is None:
            return None
        size = len(text.encode())
        return FilesTooLarge(size) if size > max_bytes else text.strip()

    async def write_files(self, path: str, files: Mapping[str, str | None]) -> None:
        self.written.append((path, dict(files)))

    async def read_file_ends(self, path: str, name: str, end_bytes: int) -> FileEnds | None:
        if self.ends_failure is not None:
            raise TreeFailed(self.ends_failure)
        data = self.files.get(f"{path}/{name}")
        if data is None:
            return None
        head = data[:end_bytes]
        tail_start = max(len(head), len(data) - end_bytes)
        return FileEnds(head, data[tail_start : tail_start + end_bytes], len(data))

    async def drop(self, path: str) -> None:
        await take_a_while()
        self.calls.append(("drop", path))
        self.dropped.append(path)
        if self.drop_failure is not None:
            raise TreeFailed(self.drop_failure)

    async def find(self, workspace_id: str, name: str) -> str | None:
        return self.left.get(name)


class WrittenCheckouts(FakeCheckouts):
    """:class:`FakeCheckouts` whose checkouts read the files written into them among their
    changes from then on, beside those :attr:`copy_changes` holds."""

    async def write_files(self, path: str, files: Mapping[str, str | None]) -> None:
        await super().write_files(path, files)
        self.copy_changes[path] = {**self.copy_changes.get(path, {}), **files}


class FakeSpecCopies:
    """Orbit's copies of a spec folder that are only noted: each written in :attr:`written` and
    each folder seated in :attr:`seated` and unseated in :attr:`unseated`, each clearing in
    :attr:`cleared`, each put in :attr:`puts` and each hidden variant's copy in :attr:`variants`;
    a ``failure`` has writing raise :class:`SpecCopyFailed`, an :attr:`unseat_failure`
    unseating, a :attr:`clear_failure` clearing, a :attr:`put_failure` putting and a
    :attr:`variant_failure` writing a variant's copy; each hidden set's files written are noted in
    :attr:`hidden`, and a :attr:`hidden_failure` has writing them raise; :attr:`on_put`, if set,
    hears each put."""

    def __init__(self, failure: str | None = None) -> None:
        self.failure = failure
        self.written: list[tuple[str, SpecMount]] = []
        self.seated: list[tuple[str, str, SpecExclusion]] = []
        self.unseated: list[tuple[str, str, SpecExclusion]] = []
        self.unseat_failure: str | None = None
        self.cleared: list[tuple[str, tuple[str, ...]]] = []
        self.clear_failure: str | None = None
        self.puts: list[tuple[str, str, dict[str, str | None]]] = []
        self.put_failure: str | None = None
        self.on_put: Callable[[Mapping[str, str | None]], None] | None = None
        self.variants: list[tuple[str, str, HiddenVariant]] = []
        self.variant_failure: str | None = None
        self.hidden: list[tuple[str, dict[str, str]]] = []
        self.hidden_failure: str | None = None

    async def write(self, directory: str, spec: SpecMount) -> None:
        if self.failure is not None:
            raise SpecCopyFailed(self.failure)
        self.written.append((directory, spec))

    async def seat(self, checkout: str, folder: str, exclusion: SpecExclusion) -> None:
        self.seated.append((checkout, folder, exclusion))

    async def unseat(self, checkout: str, folder: str, exclusion: SpecExclusion) -> None:
        self.unseated.append((checkout, folder, exclusion))
        if self.unseat_failure is not None:
            raise SpecCopyFailed(self.unseat_failure)

    async def clear(self, checkout: str, excludes: Collection[str]) -> None:
        if self.clear_failure is not None:
            raise SpecCopyFailed(self.clear_failure)
        self.cleared.append((checkout, tuple(excludes)))

    async def put(self, checkout: str, folder: str, files: Mapping[str, str | None]) -> None:
        if self.put_failure is not None:
            raise SpecCopyFailed(self.put_failure)
        self.puts.append((checkout, folder, dict(files)))
        if self.on_put is not None:
            self.on_put(files)

    async def write_variant(self, directory: str, source: str, variant: HiddenVariant) -> None:
        if self.variant_failure is not None:
            raise SpecCopyFailed(self.variant_failure)
        self.variants.append((directory, source, variant))

    async def write_hidden(self, directory: str, files: Mapping[str, str]) -> None:
        if self.hidden_failure is not None:
            raise SpecCopyFailed(self.hidden_failure)
        self.hidden.append((directory, dict(files)))


@dataclass(frozen=True)
class StepRun:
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


@dataclass(frozen=True)
class ModeRun:
    name: str
    mode: MountMode
    image: StepImage
    root: str


class ModeRuns:
    """A maker of step runners recording each run, with the mode and image its runner was made
    with, in :attr:`runs`; a step passes printing ``ok`` unless ``outcomes`` gives its outcome by
    name."""

    def __init__(self, outcomes: Mapping[str, StepOutcome] | None = None) -> None:
        self.outcomes = dict(outcomes or {})
        self.runs: list[ModeRun] = []

    def __call__(self, image: StepImage, mode: MountMode, env: RunEnv) -> RunStep:
        async def run(step: VerificationStep, root: str) -> StepOutcome:
            self.runs.append(ModeRun(step.name, mode, image, root))
            return self.outcomes.get(step.name, StepPassed("ok"))

        return run


class UnprovenAtBase:
    """A step runner failing the first run of each proof's command, as the base a fix starts from
    fails it, and running every other step with ``steps``; the commands it failed are in
    :attr:`failed`."""

    def __init__(self, steps: StepRunner) -> None:
        self.steps = steps
        self.failed: list[tuple[str, ...]] = []

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        if step.name.startswith("Proof ") and step.command not in self.failed:
            self.failed.append(step.command)
            return StepFailed("1 failed", 1)
        return await self.steps(step, root, place)


def uploads_at(path: str | None) -> MakeUploads:
    async def find() -> str | None:
        return path

    return find


@dataclass(frozen=True, eq=False)
class EventSpan(NoSpan):
    events: list[tuple[str, dict[str, AttributeValue]]] = field(default_factory=list)
    attributes: dict[str, AttributeValue] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def set_attributes(self, attributes: Attributes) -> None:
        self.attributes.update(attributes)

    def event(self, name: str, attributes: Attributes | None = None) -> None:
        self.events.append((name, dict(attributes or {})))

    def error(self, message: str, exception: BaseException | None = None) -> None:
        self.errors.append(message)
