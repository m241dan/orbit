from asyncio import StreamReader
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, Protocol

from orbit.agent.domain.agents import Agent
from orbit.agent.domain.background_findings import FindingsRead
from orbit.agent.domain.background_tests import RoundEnding
from orbit.agent.domain.certificate_list import ListedCertificate
from orbit.agent.domain.cgroup_memory import MemoryPeaks, MemoryWatch, ProcessEnding
from orbit.agent.domain.checks import ConfiguredChecks, Setup
from orbit.agent.domain.command_endings import FileEnds
from orbit.agent.domain.commits import Commit
from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.containers import BuildSpec, ContainerSpec
from orbit.agent.domain.file_patches import FilePatch
from orbit.agent.domain.finding_details import FindingDetail, KeptFinding
from orbit.agent.domain.finding_list import Landing
from orbit.agent.domain.habitat_proofs import HabitatProof
from orbit.agent.domain.habitat_proposals import HabitatProposal, ProposalVerdict
from orbit.agent.domain.habitat_waits import HabitatNeed, NeedEnding
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.listings import FoundDirectory
from orbit.agent.domain.mcp_proxy import ProxiedTool, UpstreamTool
from orbit.agent.domain.mcp_servers import McpServer
from orbit.agent.domain.memory import Memory
from orbit.agent.domain.merge_holds import AnyHold
from orbit.agent.domain.mounts import RunKey, SpecMount
from orbit.agent.domain.ownership import WorkspaceOwner
from orbit.agent.domain.page_fetching import FetchedPage
from orbit.agent.domain.pairs import Contract, PeerMessage, TaskPair, TaskRef, VersionedPair
from orbit.agent.domain.proofs import (
    FindingKey,
    HiddenVariant,
    OfferedCommand,
    Proof,
    ProofFiling,
    ProofRecordState,
    StoredProof,
)
from orbit.agent.domain.proving import ProofAttachment
from orbit.agent.domain.purging import Purged, PurgeLosses
from orbit.agent.domain.recipes import RecipeImage
from orbit.agent.domain.registries_conf import RegistryPlan
from orbit.agent.domain.replay import LogBounds, LogPage, PagedRole, PageLimit, SizedEvent
from orbit.agent.domain.reports import NewReport
from orbit.agent.domain.reviews import SuperReviewCount
from orbit.agent.domain.roles import Role
from orbit.agent.domain.runner_networks import GatewayTarget
from orbit.agent.domain.runtimes import Capabilities, Failure
from orbit.agent.domain.scenario_history import ScenarioStep
from orbit.agent.domain.scenario_judging import ScenarioJudgement
from orbit.agent.domain.scenarios import (
    LastRun,
    LoadedScenario,
    Scenario,
    ScenarioCommand,
    ScenarioFiles,
    StoredScenario,
)
from orbit.agent.domain.sessions import SessionRecord, Unreadable
from orbit.agent.domain.spec_folder import SpecExclusion, TrackedFile
from orbit.agent.domain.step_images import StepImage
from orbit.agent.domain.storage_halt import StorageErrorKind
from orbit.agent.domain.stray_processes import ProcessIdentity
from orbit.agent.domain.task_rows import TaskRows
from orbit.agent.domain.tools import OrbitToolNames
from orbit.agent.domain.trees import ListedPaths, WrittenTree
from orbit.agent.domain.turn_memory import TurnMemory
from orbit.agent.domain.usage import UsageFetch
from orbit.agent.domain.usage_totals import SpendFill, UsageRow, UsageTotalsData
from orbit.agent.domain.verification import StepOutcome, VerificationStep
from orbit.agent.domain.workspaces import RegisteredWorkspace
from orbit.execution import ignore_awaited, ignore_change
from orbit.protocol import (
    Event,
    EventEnvelope,
    MergeResult,
    PairState,
    ReportShown,
    ReportSummary,
    Settings,
    TaskState,
    WorkspaceCloning,
)
from orbit.protocol.batches import BatchSummary

Publish = Callable[[Event], Awaitable[None]]


@dataclass(frozen=True)
class ContainerPlace:
    """``folders`` are those outside ``cwd`` a runtime confining its agent to ``cwd`` must also let
    it read; a step run with an ``output_file`` writes its output and errors to that path in the
    container rather than returning them."""

    container_id: str
    cwd: str
    folders: tuple[str, ...] = ()
    output_file: str | None = None


StepRunner = Callable[[VerificationStep, str, ContainerPlace], Awaitable[StepOutcome]]

RunStep = Callable[[VerificationStep, str], Awaitable[StepOutcome]]


@dataclass(frozen=True)
class RoundRequest:
    workspace_id: str
    set_name: str
    steps: tuple[VerificationStep, ...]
    length: timedelta


@dataclass(frozen=True)
class RoundStart:
    commit: str
    at: datetime


@dataclass(frozen=True)
class RoundEnd:
    """``commit`` is none when the round never started; ``reason`` is the output of the step, or
    the setup, that found the round ``broken``, empty otherwise."""

    ending: RoundEnding
    commit: str | None
    reason: str = ""


RunRound = Callable[[RoundRequest, Callable[[RoundStart], None]], Awaitable[RoundEnd]]
"""Runs one round of the request's steps on the latest commit of the workspace's branch in the
set's kept folder, calls the callback once as the round really starts, and returns how it ended.
Cancelling the call stops the round, leaves nothing running and re-raises the cancellation, whether
it's still waiting for memory or running. Nothing outside an implementation asks about containers
or the machine."""


class FindingsUnread(Exception):
    """Raised when a background set's findings folder exists but can't be listed."""


ReadFindingsFolder = Callable[[str], FindingsRead]
"""Reads the findings folder at a path as untrusted, blocking: a missing one is an empty, whole
read, and a file that can't be read is skipped. Raises :class:`FindingsUnread` when the folder
can't be listed."""

ReadFindings = Callable[[str, str], Awaitable[FindingsRead]]
"""Reads the findings folder in the kept folder of a workspace's background set, given the
workspace id and the set's name. Raises :class:`FindingsUnread` when it can't be listed."""

FileNames = Callable[[str], Collection[str]]
"""The names of the files in a directory; none, rather than an error, when it can't be read, such
as when it doesn't exist."""

ReadChecks = Callable[[str], ConfiguredChecks]
"""Reads the checks the project's config in a directory sets now. Raises
:class:`ChecksUnreadable` when it can't be read or is invalid."""

LoadChecks = Callable[[str, str], ConfiguredChecks]
"""Reads the checks a text sets as the config file of the project in a directory, given the
directory and then the text, opening no file in the directory, since the text is the work's
unreviewed config. Raises :class:`ChecksUnreadable` when it doesn't load."""

FindCapacity = Callable[[], Awaitable[Memory]]
"""Finds the memory the habitat runtime can give containers. Raises :class:`RuntimeFailed` when
it can't find it or the runtime doesn't answer."""

PruneContainers = Callable[[Mapping[str, str]], Awaitable[None]]
"""Removes every container carrying every one of the labels given. Raises :class:`RuntimeFailed`
when it's refused, fails or the runtime doesn't answer."""

ConfigureRegistries = Callable[[], Awaitable[None]]
"""Makes the registries the user config's ``[images]`` names the habitat runtime's. Raises
:class:`RuntimeFailed` when it's refused, as by a runner reaching a remote Podman, fails or the
runtime doesn't answer."""

PlannerRoleReader = Callable[[], Role | ConfigError]

HeldScenarios = Callable[[], Sequence[StoredScenario]]
"""The state of the open session's scenarios as held now, in the order they were added."""

UsageSource = Callable[[], Awaitable[UsageFetch]]


WriteTree = Callable[[str], Awaitable[WrittenTree]]
"""Writes the working tree in a directory as a git tree, the same before and after a task that
changed no files."""

ChangedPaths = Callable[[str, str, str], Awaitable[ListedPaths]]
"""The repository-relative paths that differ between two trees :data:`WriteTree` wrote of the
working tree in a directory, given the directory, then the tree before and after."""

ReadBundle = Callable[[str, str], Awaitable[Mapping[str, str]]]
"""The texts of the docs bundle's files in a tree :data:`WriteTree` wrote of the working tree in a
directory, by repository-relative path, given the directory, then the tree. Raises
:class:`TreeFailed` when git can't list or read them."""


class TreeFiles(Protocol):
    """The files of the trees :data:`WriteTree` wrote of a working tree, and of the commits its
    repository holds. Its methods raise :class:`TreeFailed` when git can't list or read them."""

    async def find_tracked(self, commit: str, paths: Collection[str]) -> frozenset[str]:
        """Those of ``paths`` git tracks as files at ``commit``, each taken literally."""
        ...

    async def read_files(self, commit: str, paths: Sequence[str]) -> Mapping[str, str]:
        """The text of each file at ``paths`` as ``commit`` has it, its ends stripped."""
        ...

    async def read_blobs(self, commit: str, paths: Collection[str]) -> Mapping[str, str]:
        """The text of each of ``paths``, taken literally, that ``commit`` tracks as a file, its
        ends stripped; a path it hasn't, or holds as anything else, such as a submodule, is left
        out."""
        ...

    async def read_tracked(self, commit: str, paths: Collection[str]) -> list[TrackedFile]:
        """Each of ``paths``, taken literally, that ``commit`` tracks, as bytes with its kind; a
        path it hasn't, or holds as a submodule, is left out."""
        ...

    async def list_tracked_under(self, commit: str, folders: Collection[str]) -> list[str]:
        """The paths of everything git tracks under ``folders``, each a folder at the top of the
        tree taken literally, at ``commit``."""
        ...


class WorkFiles(TreeFiles, Protocol):
    """The :class:`TreeFiles` of a working tree, which also tell how its repository's commits
    descend from one another."""

    async def is_ancestor(self, commit: str, descendant: str) -> bool:
        """Whether ``commit`` is ``descendant``, which may be the working tree's ``HEAD``, or one
        of its ancestors."""
        ...


OpenTreeFiles = Callable[[str], WorkFiles]
"""The :class:`WorkFiles` of the working tree in a directory, given the directory."""


@dataclass(frozen=True)
class ProposalTaken:
    task_id: str
    root: str
    proposal: HabitatProposal
    last: bool


TakeProposal = Callable[[ProposalTaken], Awaitable[ProposalVerdict]]


class HeldNeed(Protocol):
    """A running coder's need, asked of the forge smith while its call is held."""

    async def end(self) -> NeedEnding:
        """How the need ended, waiting till it does; cancelled, the need is left as it is."""
        ...

    async def keep(self) -> None:
        """Keep the need as the wait the run pauses for once it ends, without asking the forge
        smith again."""
        ...

    async def write_recipe(self, root: str) -> tuple[str, ...]:
        """Write the recipe proven for the need into the coder's checkout at ``root``, returning
        the paths written. Raises :class:`TreeFailed` when it can't be written or the recipes
        kept can't be read."""
        ...


HoldNeed = Callable[[str, HabitatNeed], AbstractAsyncContextManager[HeldNeed]]
"""Hold the need of the task given, asking the forge smith for it, for the block; the hold lets
go on the way out, however the block ends, unless it was kept."""


class TreeFailed(Exception):
    pass


class CheckoutFailed(TreeFailed):
    """Raised when Orbit can't make a checkout of its own from the workspace's mirror, the mirror's
    sync included, or can't find the base a work is compared with: Orbit's failure, not the
    work's."""


class CopyFileReadFailed(TreeFailed):
    """Raised by :meth:`Checkouts.read_files` when a file among those asked can't be looked at or
    read in the checkout, as against git failing to sync the mirror or list what changed."""


class ContractFilesFailed(TreeFailed):
    """Raised when a pair's contract files can't be written for its task's run, which then fails
    as it would for want of its checkout."""


class SpecCopyFailed(TreeFailed):
    """Raised when Orbit's copy of the spec folder can't be written for a run, or its checkout
    can't hold the folder it's mounted over, which then fails as it would for want of its
    checkout."""


class HostFailed(Exception):
    pass


class ChecksUnreadable(Exception):
    pass


class CloneFailed(Exception):
    """Its message starts ``Couldn't clone <url>: `` and goes on with git's message, perhaps with
    a hint."""


class Cloner(Protocol):
    async def clone(self, url: str, progress: Callable[[WorkspaceCloning], None]) -> str:
        """The path of a new clone of the repository at ``url``. Raises :class:`CloneFailed` if
        it fails, having removed what it cloned; cancelled, it stops git and removes what it
        cloned before the cancellation ends."""
        ...

    async def remove(self, path: str) -> None:
        """Remove the clone at ``path``, one it made that couldn't be served, as far as it can."""
        ...


class WorkspaceDeletion(Protocol):
    """Each method raises ``OSError`` if a file can't be deleted, or what the store raises if it
    fails."""

    async def remove_fallback_files(self, workspace: RegisteredWorkspace) -> int: ...

    async def remove_session_locks(self, workspace_id: str) -> None: ...

    async def remove_uploads(self, path: str) -> int:
        """Delete the uploads directory of the workspace at ``path``, if it's there, and nothing
        else of its orbit files; returns how many files it deleted."""
        ...

    async def remove_clone(self, path: str) -> None:
        """Delete the clone orbit made at ``path``, if it's there."""
        ...

    async def remove_checkouts(self, workspace_id: str) -> None:
        """Delete the checkouts orbit made for the workspace, if they're there."""
        ...

    async def remove_conversations(self, workspace_id: str) -> None:
        """Delete the conversations orbit kept for the workspace's conversational roles, if
        they're there."""
        ...

    async def remove_mirror(self, workspace_id: str) -> None:
        """Delete the workspace's mirror, if it's there."""
        ...

    async def remove_records(self, workspace_id: str) -> int:
        """Delete the workspace's records, its registration last, in one transaction; returns how
        many sessions it had."""
        ...


class WorkspacePurging(Protocol):
    async def find(self, key: str) -> RegisteredWorkspace | None: ...

    def held(self, workspace: RegisteredWorkspace) -> AbstractAsyncContextManager[str | None]:
        """Run the block keeping other orbits from taking ``workspace`` up, giving why another
        orbit already holds it, if one does."""
        ...

    async def losses(self, workspace: RegisteredWorkspace) -> PurgeLosses:
        """What purging ``workspace`` would lose, kept apart: what a clone orbit made holds that
        its remote doesn't, and what the coder's checkout holds that the main repository doesn't."""
        ...

    async def stop(self, workspace: RegisteredWorkspace) -> None:
        """Stop serving ``workspace``, if it's served."""
        ...

    async def delete(self, workspace: RegisteredWorkspace) -> Purged:
        """Delete what orbit keeps of ``workspace``, as :func:`erase` orders it."""
        ...


class DirectoryLister(Protocol):
    async def resolved(self, path: str) -> str:
        """``path``, absolute, with every symlink in it followed, as far as there's anything
        there."""
        ...

    async def directories(self, path: str) -> list[FoundDirectory]:
        """The directories in ``path``, symlinks to directories included. Raises :class:`OSError`
        if it can't be read."""
        ...


class RepositoryLock(Protocol):
    def take(self) -> WorkspaceOwner | None:
        """Take the lock; returns its owner when another orbit holds it instead. Raises
        ``OSError`` when it can't be taken for another reason."""
        ...

    def close(self) -> None:
        """Let go of the lock, if this holds it."""
        ...


@dataclass(frozen=True)
class Reply:
    text: str
    is_error: bool = False


CallHandler = Callable[[str, str, dict[str, Any]], Awaitable[Reply]]
"""Answers an agent's call, given its token, the tool it called and the arguments."""

AttachProof = Callable[[str, ProofAttachment, str], Awaitable[Reply]]
"""Confirms a prover task's proof and replies, given the task's id, the proof and the root of the
task's copy; a cancelled call leaves its finding as it was."""

JudgeScenario = Callable[[ScenarioJudgement], Awaitable[Reply]]
"""Acts on the arbiter's judgement of a hidden scenario and replies; a refusal acts on nothing."""

Tool = Callable[[dict[str, Any]], Awaitable[Reply]]


@dataclass(frozen=True)
class ToolListing:
    orbit: tuple[str, ...]
    proxied: tuple[ProxiedTool, ...] = ()


ToolLister = Callable[[str], Awaitable[ToolListing]]
"""Lists the tools an agent may call, by its token."""

TokenCheck = Callable[[str], bool]
"""Whether a token is one orbit issued to an agent and hasn't revoked."""


@dataclass(frozen=True)
class RefusalReports:
    """Where the gateway's proxy reports the hosts it refused: with the bearer ``token``, each to
    ``record``, given the refused run's address and the host."""

    token: str
    record: Callable[[str, str], None]


class AgentHost(Protocol):
    async def start(self, handler: CallHandler, lister: ToolLister, is_issued: TokenCheck) -> str:
        """Serve calls to ``handler``, listing each agent's tools as ``lister`` says and taking
        requests from beyond loopback only with a token ``is_issued`` accepts; returns the URL
        agents connect to. Raises :class:`HostFailed` when it can't serve."""
        ...

    async def stop(self) -> None: ...


MAX_STREAM_BUFFER_BYTES = 64 * 1024


@dataclass(frozen=True)
class SpawnOptions:
    """How a command starts, carrying ``process_tag``, or a fresh one when it's ``None``, with
    ``stdin``, ``stdout`` and ``stderr`` as ``asyncio.create_subprocess_exec`` takes them; only a
    ``"watched"`` ``memory_watch`` tells a process killed for memory from one that exited."""

    cwd: str
    env: Mapping[str, str]
    process_tag: str | None = None
    stdin: int | None = None
    stdout: int | None = None
    stderr: int | None = None
    limit: int = MAX_STREAM_BUFFER_BYTES
    memory_watch: MemoryWatch = "unwatched"


@dataclass(frozen=True)
class ProcessReading:
    """How a runtime reads a process it spawns: lines of up to ``limit`` bytes, and its
    ``ending`` telling a kill for memory only when ``memory_watch`` is ``"watched"``, at the cost
    of reading the container's memory events before it starts and once it has exited."""

    limit: int = MAX_STREAM_BUFFER_BYTES
    memory_watch: MemoryWatch = "unwatched"


PLAIN_READING = ProcessReading()


class ProcessInput(Protocol):
    def write(self, data: bytes) -> None:
        """Send ``data`` to the process, buffered until :meth:`drain`."""
        ...

    async def drain(self) -> None: ...

    def close(self) -> None: ...


class RunningProcess(Protocol):
    """A started process, its streams ``None`` unless piped."""

    @property
    def stdin(self) -> ProcessInput | None: ...

    @property
    def stdout(self) -> StreamReader | None: ...

    @property
    def stderr(self) -> StreamReader | None: ...

    @property
    def returncode(self) -> int | None: ...

    @property
    def ending(self) -> ProcessEnding:
        """How the process ended once ``wait`` has returned: ``"killed_for_memory"`` when it was
        SIGKILLed as its container's memory ran out, else, and until then, ``"exited"``."""
        ...

    async def wait(self) -> int: ...

    async def communicate(self) -> tuple[bytes, bytes]:
        """Everything the process writes to its stdout and its stderr until it exits, its stdin
        closed."""
        ...

    def send_signal(self, signal: int) -> None: ...


class Spawner(Protocol):
    def spawn(
        self, command: Sequence[str], place: ContainerPlace, options: SpawnOptions
    ) -> AbstractAsyncContextManager[RunningProcess]:
        """``command`` started in ``place`` as ``options`` say; leaving the block stops it and
        whatever it started. Raises ``OSError`` when the program can't start."""
        ...


class RuntimeFailed(RuntimeError):
    """Raised when the habitat runtime refuses a request, fails carrying it out (Podman's
    message), or doesn't answer; the message says which."""


@dataclass(frozen=True)
class ContainerInfo:
    id: str
    image: str
    labels: Mapping[str, str]
    state: str


@dataclass(frozen=True)
class StartedContainer:
    """The container ``container_id`` a runtime started, at ``address`` on its workspace's run
    network, none on any other network."""

    container_id: str
    address: str | None = None


@dataclass(frozen=True)
class StartedPod:
    """The pod ``pod_id`` a runtime started, holding ``container_ids`` in the order of the specs
    they were started from."""

    pod_id: str
    container_ids: tuple[str, ...]


class HabitatRuntime(Protocol):
    """Every method but :meth:`spawn` raises :class:`RuntimeFailed` when a request is refused,
    fails or the runtime doesn't answer."""

    async def start(self, spec: ContainerSpec) -> StartedContainer: ...

    async def start_pod(
        self, specs: Sequence[ContainerSpec], labels: Mapping[str, str]
    ) -> StartedPod:
        """Start a pod labelled ``labels``, on no network, its containers reaching each other on
        ``localhost`` and nothing else; one that fails to start is removed with what it started."""
        ...

    async def stop_pod(self, pod_id: str) -> None:
        """Remove the pod ``pod_id`` and its containers, killing what runs in them."""
        ...

    def spawn(
        self,
        container_id: str,
        command: Sequence[str],
        cwd: str,
        env: Mapping[str, str],
        reading: ProcessReading = PLAIN_READING,
    ) -> AbstractAsyncContextManager[RunningProcess]:
        """``command`` running in the container, its stdin, stdout and stderr piped and read as
        ``reading`` says; leaving the block kills it if it still runs. Raises
        :class:`RuntimeFailed` when the runtime doesn't answer; the process's ``wait`` and
        ``communicate`` raise it when the command was refused or failed."""
        ...

    async def stop(self, container_id: str) -> None:
        """Remove the container ``container_id``, killing what runs in it."""
        ...

    async def list_containers(self, labels: Mapping[str, str]) -> list[ContainerInfo]:
        """The runtime's containers carrying every one of ``labels``."""
        ...

    async def prune(self, labels: Mapping[str, str]) -> None:
        """Remove every one of the runtime's pods and containers carrying every one of
        ``labels``, killing what runs in them."""
        ...

    async def list_processes(self, container_id: str) -> frozenset[ProcessIdentity]:
        """Every process in the container; refused for a container that isn't the runtime's or is
        gone."""
        ...

    async def build(self, spec: BuildSpec, on_line: Callable[[str], None]) -> str:
        """Build the image ``spec`` asks for, calling ``on_line`` with each line of output as it
        comes; returns the image's id. A failed build's error carries its last lines."""
        ...

    async def add_slice(
        self,
        habitat_image: str,
        tools_image: str,
        labels: Mapping[str, str],
        on_line: Callable[[str], None],
    ) -> str:
        """Build the agent slice from ``tools_image`` onto ``habitat_image``, as :meth:`build`
        builds; returns the image's id."""
        ...

    async def remove_images(self, workspace_id: str, keep: Collection[str]) -> frozenset[str]:
        """Remove the runtime's own images of the workspace but those among ``keep``, those
        they're built on and those a container uses; returns the ids removed, one gone already
        among them."""
        ...

    async def remove_network(self, workspace_id: str) -> None:
        """Remove the workspace's run network, having disconnected its gateway from it; one gone
        already counts as removed, and one a container other than the gateway is on stays."""
        ...

    async def find_capacity(self) -> Memory: ...

    async def read_memory_use(self, container_id: str) -> MemoryPeaks:
        """The highest memory use sampled in the turn container ``container_id`` so far, sampled
        once more first; none for a container that isn't a running turn's, or whose memory
        can't be read."""
        ...

    async def read_cpu_use(self, container_id: str) -> timedelta:
        """The CPU time the container ``container_id`` has used since it started, as its cgroup's
        ``cpu.stat`` counts it; refused for a container that isn't the runtime's or is gone, one
        whose cgroup has no ``cpu.stat``, and by a runtime too old to read it."""
        ...

    async def ensure_gateway(self, target: GatewayTarget) -> str:
        """The MCP URL runs on ``target``'s workspace's run network reach orbit at, through the
        runtime's gateway, started or readied as it needs, its proxy told again each time what
        ``target`` allows; refused when the runtime runs no gateway."""
        ...

    async def configure_registries(self, plan: RegistryPlan) -> None:
        """Make ``plan``'s registries, with their mirrors and those blocked, the ones the
        runtime's images are pulled through, in place of those it set before; refused when the
        runtime can't change its registries."""
        ...


@dataclass(frozen=True)
class LaunchPlan:
    """``traceparent`` and ``tracestate`` are the W3C trace context of the agent's process span,
    if it's traced, for the runtime's own spans to join as its children."""

    agent: Agent
    url: str
    prompt: str
    settings: Settings
    cwd: str
    instructions: str
    tools: tuple[str, ...]
    workspace_id: str
    session_id: str = ""
    traceparent: str | None = None
    tracestate: str | None = None
    process_tag: str = field(kw_only=True)


OwnProcessNote = Callable[[ProcessIdentity], None]
"""Tells the turn of a process Orbit started in its container for it, as the container sees it, so
neither it nor any process under it counts as one the agent left running."""

IncompleteUsageNote = Callable[[str], None]
"""Tells the id of a turn about to be finished with only the usage its runtime reported before
the turn crashed or was stopped, so its cost is marked incomplete."""


@dataclass(frozen=True)
class AgentLaunch(LaunchPlan):
    """A :class:`LaunchPlan` placed in the container the desk houses the agent in; a runtime
    starts only this, so every agent runs in a container, and tells ``note_own_process`` of each
    process it starts there beside the agent's, and ``note_incomplete_usage`` of each turn it
    finishes with only the usage reported before the turn crashed or was stopped."""

    place: ContainerPlace = field(kw_only=True)
    note_own_process: OwnProcessNote = field(default=ignore_change, kw_only=True, compare=False)
    note_incomplete_usage: IncompleteUsageNote = field(
        default=ignore_change, kw_only=True, compare=False
    )

    @property
    def workdir(self) -> str:
        return self.place.cwd


class ProcessScanFailed(RuntimeError):
    pass


ContainerScan = Callable[[], Awaitable[frozenset[ProcessIdentity]]]
"""Every live process in an agent's turn's container. Raises :class:`ProcessScanFailed` when it
can't tell, as when the container is gone."""

ContainerScanner = Callable[[str], ContainerScan]


class ResumeFailed(RuntimeError):
    """Raised when the launcher can't carry a conversation on from its handle, as when the
    conversation the handle names is gone."""


class KilledForMemory(RuntimeError):
    """Raised when the agent's process was killed because its container ran out of memory."""


class AgentLauncher(Protocol):
    @property
    def capabilities(self) -> Capabilities: ...

    @property
    def orbit_tools(self) -> OrbitToolNames:
        """Orbit's own name for each of its tools, by the name the runtime's stream reports it
        by."""
        ...

    @property
    def read_only_tools(self) -> tuple[str, ...]:
        """The runtime's built-in tools that can't write files or start processes, by the names
        its stream reports them by."""
        ...

    def run_agent(self, launch: AgentLaunch) -> AsyncIterator[Event]:
        """Start the agent and yield what it does until its process exits: ``TurnStarted`` first,
        ``TurnFinished`` last. Raising signals a crash; cancelled, the launcher must stop the
        process and re-raise. Either way, a launcher that knows what the unfinished turn spent
        may yield a ``TurnFinished`` carrying it first."""
        ...

    def resume_agent(self, launch: AgentLaunch) -> AsyncIterator[Event]:
        """Carry the agent's conversation on from the session its :meth:`run_agent` reported,
        with ``launch.prompt`` as the next message. Yields and stops like :meth:`run_agent`, and
        raises :class:`ResumeFailed` when there's no session to resume or the runtime can't
        load it."""
        ...

    def converse(self, turn_id: str, launch: AgentLaunch) -> AsyncIterator[Event]:
        """Run turn ``turn_id`` of the agent's conversation: the first turn starts it, and later
        ones carry it on. Yields and stops like :meth:`run_agent`, and raises
        :class:`ResumeFailed` when it can't carry it on from its handle."""
        ...

    def conversation(self, agent_id: str) -> str | None:
        """The handle of the conversation agent ``agent_id``'s turns carry on, which only the
        launcher understands; ``None`` before one has started it."""
        ...

    def set_conversation(self, agent_id: str, handle: str | None) -> None:
        """Have agent ``agent_id``'s next turn carry on the conversation ``handle``, or start a
        new one when it's ``None``."""
        ...

    def failure(self, message: str) -> Failure | None:
        """The failure an agent's error ``message`` tells: its usage limit or its API not
        answering; ``None`` for any other error."""
        ...

    def build_home_files(self, launch: LaunchPlan) -> Mapping[str, str]:
        """The files written fresh into the home of the container the agent runs in, each one's
        text by its path from the home."""
        ...


@dataclass(frozen=True)
class CopyChanges:
    """The ``files`` a copy changed since the ``start`` commit it shares with a base, committed
    or not, untracked ones included, each one's text by its path, or ``None`` for one deleted."""

    start: str
    files: Mapping[str, str | None] = field(hash=False)


@dataclass(frozen=True)
class FilesTooLarge:
    """The files asked of a copy hold ``size`` bytes, past the cap, as far as they were read."""

    size: int


@dataclass(frozen=True)
class Merge:
    result: MergeResult
    detail: str = ""


Replay = Literal["replayed", "dropped"]
"""``replayed`` where the commits set aside started, or ``dropped`` with them, as they conflicted
without them."""

Restore = Literal["replayed", "applied", "refused"]
"""``replayed`` as they were; ``applied``, as they didn't replay cleanly, as uncommitted changes
with their conflicts marked; or ``refused``, the tree left as it was."""


@dataclass(frozen=True)
class SetAside:
    ref: str
    replay: Replay


class IdentityStateFailed(Exception):
    """Its message names paths but never what a file holds."""


class IdentityStates(Protocol):
    async def prepare(self, identity: str, runtime: str) -> str:
        """The root of ``identity``'s runtime state, made and, while it holds no login, seeded
        from orbit's own user's. Raises :class:`IdentityStateFailed` when it can't be."""
        ...

    async def prepare_conversations(
        self, identity: str, runtime: str, workspace_id: str, role: str
    ) -> str:
        """The folder keeping ``role``'s ``runtime`` conversations in ``workspace_id``, made private
        to orbit's user with the sources its conversation binds bind from; racing calls for one
        folder all succeed. Raises :class:`IdentityStateFailed` when ``workspace_id`` or ``role``
        isn't one path segment, or the folder can't be made."""
        ...

    async def prepare_run_conversation(self, identity: str, runtime: str, run: RunKey) -> str:
        """The folder keeping ``run``'s ``runtime`` conversation until the run ends, apart from
        every other orbit's runs, made as :meth:`prepare_conversations` makes its folder. Raises
        :class:`IdentityStateFailed` when ``run``'s orbit, workspace or run id isn't one path
        segment, or the folder can't be made."""
        ...

    async def remove_run_conversation(self, identity: str, run: RunKey) -> None:
        """Remove ``run``'s folder, for every runtime, if there is one. Raises
        :class:`IdentityStateFailed` when ``run``'s orbit, workspace or run id isn't one path
        segment, or the folder can't be removed."""
        ...

    async def remove_run_conversations(self, identity: str, orbit_id: str) -> None:
        """Remove the folder of every run of orbit ``orbit_id``, in every workspace, if there are
        any, leaving other orbits' runs. Raises :class:`IdentityStateFailed` when ``orbit_id``
        isn't one path segment, or they can't be removed."""
        ...

    async def remove_dead_run_conversations(self, identity: str) -> None:
        """Remove the folders of every chat's runs that no live process holds, as a killed
        read-only chat leaves them, keeping every folder a live orbit's run holds, this process's
        included. Raises :class:`IdentityStateFailed` when they can't be read or removed."""
        ...


WriteContract = Callable[[Contract], Awaitable[str]]
"""The directory holding the files of a version of a pair's contract, written once, never over
files already written. Raises :class:`ContractFilesFailed` when they can't be written."""

MountContract = Callable[[Contract], Awaitable[None]]
"""Write a contract version's files as :data:`WriteContract` does, telling of a failure rather
than raising it, as the next run that mounts them tries again."""


class SpecCopies(Protocol):
    """Orbit's copies of a project's spec folder, and the folders they're mounted over. Its methods
    raise :class:`SpecCopyFailed`."""

    async def write(self, directory: str, spec: SpecMount) -> None:
        """Write ``spec``'s files into the empty ``directory``, each by its path inside the
        folder, none leaving it nor passing through a symlink: the base's as git tracks them, as
        bytes, executables and symlinks, then the carried proofs' text, leaving out each its
        files name ``None``."""
        ...

    async def seat(self, checkout: str, folder: str, exclusion: SpecExclusion) -> None:
        """Make ``folder`` at the top of the checkout at ``checkout`` for the copy to be mounted
        over, if it's missing; when ``exclusion`` is ``excluded``, git there ignores it, whatever
        it holds. A folder that is a symlink or not a directory fails."""
        ...

    async def unseat(self, checkout: str, folder: str, exclusion: SpecExclusion) -> None:
        """Undo what seating ``folder`` in the checkout at ``checkout`` added to git's ignores when
        ``exclusion`` is ``excluded``, leaving ignores the checkout had of its own; the folder
        itself stays."""
        ...

    async def clear(self, checkout: str, excludes: Collection[str]) -> None:
        """Remove ``excludes`` from under Orbit's header in git's ignores of the checkout at
        ``checkout``, as an earlier process killed before unseating may have left them, leaving
        ignores the checkout had of its own."""
        ...

    async def put(self, checkout: str, folder: str, files: Mapping[str, str | None]) -> None:
        """Write ``files``, each by its path from the project's top level, into ``folder`` of the
        checkout at ``checkout`` for its next commit to hold them, over any there, deleting each
        whose text is ``None``, none leaving the folder nor passing through a symlink, once git
        there no longer ignores the folder for a seat; a failure partway leaves the files written
        before it."""
        ...

    async def write_variant(self, directory: str, source: str, variant: HiddenVariant) -> None:
        """Write into the empty ``directory`` the spec folder a hidden ``variant`` runs over: the
        files of the folder at ``source``, if it's a directory and not a symlink, symlinks inside
        it kept as symlinks, less the proof's files the variant replaces, then the variant's
        files, each by its path inside the folder, none leaving it nor passing through a
        symlink."""
        ...

    async def write_hidden(self, directory: str, files: Mapping[str, str]) -> None:
        """Write a hidden set's ``files`` into the empty ``directory``, each by its path inside
        the hidden folder, none leaving it nor passing through a symlink; a failure names the OS
        reason but never a file's text."""
        ...


class HiddenFilesUnread(Exception):
    """Raised when a hidden set's files can't be read."""


ReadHiddenFiles = Callable[[str, VerificationStep], Awaitable[Mapping[str, str]]]
"""The hidden files of the set named first, for the step second, the very step of the set its
run took, each by its path inside the hidden folder to its text. Raises
:class:`HiddenFilesUnread` when they can't be read."""


async def read_no_hidden_files(name: str, step: VerificationStep) -> Mapping[str, str]:
    return {}


ReadHiddenVariables = Callable[[str, VerificationStep], Mapping[str, str]]
"""The variables of the set named first's step second, the very step of the set its run took,
read once its files are: the only ones its sealed container gets. Raises
:class:`HiddenFilesUnread` when the step isn't one they can be read for."""


def read_no_hidden_variables(name: str, step: VerificationStep) -> Mapping[str, str]:
    return {}


DrawSeed = Callable[[], int]
"""A fresh random unsigned seed, ``SCENARIO_SEED_BITS`` wide (``orbit.agent.domain.scenario_runs``),
for a scenario's step to draw its example values from."""


MakeUploads = Callable[[], Awaitable[str | None]]
"""The workspace's uploads folder, made if it's missing, if it's a real directory inside the
workspace; none when it can't be made there, is or lies through a symlink, or can't be looked at."""


class UploadFailed(Exception):
    """The files a message carries couldn't all be stored; none of them was kept."""


@dataclass(frozen=True)
class Upload:
    name: str
    data: bytes
    text: str | None = None


@dataclass(frozen=True)
class StoredUpload:
    name: str
    text: str | None = None


class Uploads(Protocol):
    async def store(self, uploads: Sequence[Upload], day: date) -> tuple[StoredUpload, ...]:
        """Store each of ``uploads`` whole, named by
        :func:`~orbit.agent.domain.uploads.name_upload` on ``day``, its text beside it, having
        git ignore the directory; returns them as stored, in order. Raises :class:`UploadFailed`
        if any can't be stored, having removed those it wrote."""
        ...

    async def remove(self, stored: Sequence[StoredUpload]) -> None:
        """Remove each of ``stored`` with its text, skipping those already gone. Raises
        :class:`UploadFailed` if any can't be removed."""
        ...


class PdfUnreadable(Exception):
    pass


class PdfReader(Protocol):
    """Its methods raise :class:`PdfUnreadable` for content they can't read."""

    async def count_pages(self, data: bytes) -> int: ...

    async def extract_text(self, data: bytes) -> str: ...


class PageRefused(Exception):
    """Raised when a page's URL, a redirect, its host's address or the page itself is refused, or
    fetching it fails; the message is for the agent."""


PageFetcher = Callable[[str, Collection[str]], Awaitable[FetchedPage]]
"""The page at a URL, fetched over HTTPS from public addresses alone, following redirects, the
blocked hosts given refused wherever the fetch goes. Raises :class:`PageRefused` when it's
refused or fails."""


class Checkouts(Protocol):
    """Shared checkouts made from a workspace's mirror, apart from the repository. Workspace ids
    and checkout names are single path segments; its methods raise :class:`TreeFailed` when git
    or a checkout fails, or a name isn't one."""

    async def make(self, workspace_id: str, commit: str, name: str) -> str:
        """Make the checkout ``name`` at ``commit``, from the mirror caught up with the
        repository; returns its path. A name already in use fails. Raises
        :class:`CheckoutFailed` when it can't be made."""
        ...

    async def move(self, path: str, commit: str) -> None:
        """Check out ``commit`` detached in the checkout at ``path``, keeping its path, from the
        mirror caught up with the repository; one that fails or is cancelled partway leaves the
        checkout at its old commit or at ``commit``, never between, with its ref naming
        ``commit`` when it's there, else the commit the ref named before, even when the
        checkout's HEAD is a commit only it has. Raises :class:`TreeFailed`
        when the mirror lacks ``commit`` or git fails."""
        ...

    async def make_workroom(self, workspace_id: str, name: str) -> str:
        """Make the empty directory ``name`` among the checkouts, replacing one an earlier orbit
        left; returns its path, which :meth:`drop` deletes."""
        ...

    async def make_tmp_workroom(self, workspace_id: str, name: str) -> str:
        """Make the workroom ``name`` as :meth:`make_workroom` does, with a /tmp's mode, so every
        user may write in it and remove only their own files; returns its path."""
        ...

    async def keep_directory(self, workspace_id: str, name: str) -> str:
        """The path of the directory ``name`` among the checkouts, made empty the first time and
        left with its files after."""
        ...

    async def collect(self, path: str, message: str) -> str | None:
        """Commit everything in the checkout with ``message`` and keep the commit in the mirror;
        returns it, or ``None`` when there was nothing to commit."""
        ...

    async def read_changes(self, path: str, base: str) -> CopyChanges: ...

    async def read_files(
        self, path: str, base: str, names: Collection[str], max_bytes: int
    ) -> CopyChanges | FilesTooLarge:
        """The files among ``names`` the checkout at ``path`` changed since the commit its
        ``HEAD`` shares with ``base``, as :meth:`read_changes` tells them, listing and reading no
        other file; or, when they hold more than ``max_bytes`` in all, their size, found before
        any is read whole. Raises :class:`CopyFileReadFailed` when one of them can't be looked
        at or read, and :class:`TreeFailed` when the mirror can't be synced or the changes
        listed."""
        ...

    async def read_files_since(
        self, path: str, start: str, names: Collection[str], max_bytes: int
    ) -> CopyChanges | FilesTooLarge:
        """The files among ``names`` the checkout at ``path`` changed since ``start``, a commit
        its mirror already holds, such as the ``start`` of :meth:`read_files`, as
        :meth:`read_files` tells and bounds them, without catching the mirror up first. Raises
        as :meth:`read_files` does."""
        ...

    async def read_committed_file(
        self, path: str, commit: str, name: str, max_bytes: int
    ) -> str | FilesTooLarge | None:
        """The text of the file ``name`` as ``commit``, such as the ``start`` of
        :meth:`read_files`, has it in the repository of the checkout at ``path``, its ends
        stripped; none when ``commit`` doesn't hold it as a regular file, or its size when it
        holds more than ``max_bytes``, found before it's read."""
        ...

    async def write_files(self, path: str, files: Mapping[str, str | None]) -> None:
        """Write ``files`` into the checkout by their paths from its root, deleting those mapped
        to ``None``."""
        ...

    async def read_file_ends(self, path: str, name: str, end_bytes: int) -> FileEnds | None:
        """At most ``end_bytes`` from the start of the regular file ``name`` in the directory at
        ``path`` and at most ``end_bytes`` after them from its end, with its size, never reading
        more; none when it isn't there. Raises :class:`TreeFailed` when it's a symlink, isn't a
        regular file or can't be read."""
        ...

    async def drop(self, path: str) -> None:
        """Delete the checkout at ``path``, if it's there, and the refs the mirror kept for it."""
        ...

    async def find(self, workspace_id: str, name: str) -> str | None: ...


RunSetup = Callable[[Setup, str], Awaitable[str | None]]
"""Runs a setup in the tree at a path; returns why it failed, none once it's done. Raises
:class:`TreeFailed` when it can't be started."""

PrepareTree = Callable[[str], Awaitable[StepImage | None]]
"""Readies the coder's tree at a path before its setup chooses its image and runs; returns the
image proven for the recipe it wrote into the tree, none when it wrote none. Raises
:class:`TreeFailed` when it can't."""

MarkSetup = Callable[[str], Awaitable[str | None]]
"""Readies the coder's tree at a path for its setup and returns what the setup's stamp records of
the image it runs on, none for the workspace's own. Raises :class:`TreeFailed` when it can't."""


@dataclass(frozen=True)
class SetupRunners:
    tree: RunSetup
    copy: RunSetup
    mark: MarkSetup = ignore_awaited


class CoderTree(Protocol):
    """Its methods raise :class:`TreeFailed` when git or the tree fails."""

    setup: Setup | None
    branch: str

    async def prepare(self, keep: bool) -> str:
        """Get the tree ready for a task, caught up with the base branch, and return its path;
        unless ``keep``, changes left in it are put aside, never deleted, first."""
        ...

    async def set_up(self) -> None:
        """Run the setup again in the prepared tree, unless its record shows it ran with the same
        command, watched files and image, as after a recipe is written into it mid-run."""
        ...

    async def commit(self, message: str) -> bool:
        """Commit everything in the tree; returns whether there was anything to commit."""
        ...

    async def integrate(self) -> Merge:
        """Merge the tree's commits into the base branch, fast-forward only."""
        ...

    async def land(self, path: str, commit: str) -> Merge:
        """Land ``commit``, the head of the checkout at ``path``, on the base branch by
        :meth:`integrate`'s fast-forward, ``blocked`` when the base moved past where it starts or
        the user's checkout can't take it; it's kept under a ref of the repository's either way."""
        ...

    async def has_changes(self) -> bool:
        """Whether the tree has changes not committed, untracked files included."""
        ...

    async def head(self) -> str: ...

    async def base_commit(self) -> str:
        """The base branch's latest commit, or the main checkout's ``HEAD`` while there's no base
        branch; works before the tree exists."""
        ...

    async def find_work_base(self) -> str:
        """The base commit the tree's work sits on: the latest commit its ``HEAD`` shares with
        the base branch, which may have moved on since the tree caught up with it."""
        ...

    async def show(self, commits: Sequence[str]) -> str: ...

    async def read_patches(self, commits: Sequence[str]) -> list[FilePatch]:
        """What each of ``commits`` did to each file it changed, in the order given, read the
        same whatever the repository's diff config; a merge's own changes are left out."""
        ...

    async def messages(self, commits: Sequence[str]) -> list[str]:
        """Each of ``commits``' whole message, subject and body, in the order given."""
        ...

    async def landed_since(self, commit: str, until: str | None = None) -> list[str]:
        """The subjects of the commits after ``commit``, up to ``until`` or, without it, on the
        base, oldest first."""
        ...

    async def find_commit_time(self, commit: str) -> datetime | None:
        """When the one commit ``commit`` names was committed; none when git knows no such
        commit, or more than one."""
        ...

    async def changed_files(self, start: str, end: str) -> list[str]:
        """The paths the commits after ``start`` up to ``end`` changed; a moved file changed both
        its old path and its new one."""
        ...

    async def list_commits(self, start: str, end: str) -> list[Commit]:
        """The commits after ``start`` up to ``end``, oldest first."""
        ...

    async def set_aside(self, start: str, end: str) -> SetAside:
        """Take the commits after ``start`` up to ``end`` off the branch, its tip kept under a
        ref of its own, and replay those after ``end`` onto ``start``, taking them off too if
        they conflict."""
        ...

    async def replay_aside(self, start: str, end: str) -> Replay:
        """Replay the commits :meth:`set_aside` kept onto the tree's head; ``dropped``, the tree
        left as it was, if they don't replay cleanly."""
        ...

    async def restore_aside(self, start: str, end: str) -> Restore:
        """Bring the commits :meth:`set_aside` kept back onto the tree's head for a fix: replayed
        if they replay cleanly, or else applied, not committed, with their conflicts left in the
        files."""
        ...

    async def tracked_files(self, commit: str) -> list[str]: ...

    async def find_tracked(self, commit: str, paths: Collection[str]) -> frozenset[str]:
        """Those of ``paths`` git tracks as files at ``commit``, each taken literally, never as a
        pattern; asked in proportion to ``paths``, not to the tree."""
        ...

    async def read_blob_ids(self, commit: str) -> Mapping[str, str]:
        """The blob id of every file git tracks at ``commit``, by path, listed in one go."""
        ...

    async def read_files(self, commit: str, paths: Sequence[str]) -> Mapping[str, str]:
        """The text of each file at ``paths`` as ``commit`` has it, its ends stripped, read in
        one go. Raises :class:`TreeFailed` when one of them isn't a file at ``commit``, or git
        can't read them."""
        ...

    async def read_blobs(self, commit: str, paths: Collection[str]) -> Mapping[str, str]:
        """The text of each of ``paths``, taken literally, that ``commit`` tracks as a file, its
        ends stripped, read in one go; a path it hasn't, or holds as anything else, such as a
        submodule, is left out. Raises :class:`TreeFailed` when git can't list or read them."""
        ...

    async def read_tracked(self, commit: str, paths: Collection[str]) -> list[TrackedFile]:
        """Each of ``paths``, taken literally, that ``commit`` tracks, as bytes with its kind,
        read in one go; a path it hasn't, or holds as a submodule, is left out. Raises
        :class:`TreeFailed` when git can't list or read them."""
        ...

    async def list_tracked_under(self, commit: str, folders: Collection[str]) -> list[str]:
        """The paths of everything git tracks under ``folders``, each a folder at the top of the
        tree taken literally, at ``commit``; nothing outside them is listed."""
        ...

    async def read_tracked_under(self, commit: str, folder: str) -> list[TrackedFile]:
        """Every file git tracks under ``folder`` at the top of the tree at ``commit``, as bytes
        with its kind, read in one go; a submodule under it is left out. Raises
        :class:`TreeFailed` when git can't list or read them."""
        ...

    async def copy(self, commit: str) -> str:
        """A separate, writable, detached tree at ``commit``, set up as the tree is, in the
        copies' folder; returns its path."""
        ...

    async def save_work(self, ref: str) -> str:
        """Commit the tree's ``HEAD`` with every change in it, untracked files included, and keep
        the commit under ``ref`` in the repository and in the mirror checkouts are made from,
        leaving the tree, its index and its branch as they were; returns the commit."""
        ...

    async def list_work_refs(self) -> list[str]:
        """The refs under which :meth:`save_work` kept work, in the repository or the mirror."""
        ...

    async def drop_work(self, ref: str) -> None:
        """Delete ``ref`` from the repository and the mirror; one that isn't there is no
        failure."""
        ...

    async def drop_copy(self, path: str) -> None: ...

    async def copies(self) -> list[str]:
        """The paths of the copies in the copies' folder that this tree didn't make."""
        ...

    async def untracked(self) -> frozenset[str]:
        """Files in the tree git neither tracks nor ignores, a new directory as one entry."""
        ...

    async def ignore(self, paths: Collection[str]) -> None:
        """Have git ignore ``paths`` from now on, without changing any tracked file."""
        ...

    async def leftovers(self) -> list[str]:
        """Notes on work earlier runs left: unmerged commits, put-aside changes, and the
        snapshots an older orbit left, left in place for the user to remove."""
        ...

    def use_setup(self, setup: Setup | None) -> None:
        """Set the tree up with ``setup`` from the next :meth:`prepare` on."""
        ...

    def use_setup_runners(self, runners: SetupRunners) -> None: ...


@dataclass(frozen=True)
class StoredSession:
    id: str
    record: SessionRecord | Unreadable
    locked: bool


@dataclass(frozen=True)
class SavedTasks:
    id: str
    tasks: tuple[TaskState, ...] | Unreadable


class StoreFailed(Exception):
    pass


class ReadFailed(StoreFailed):
    pass


class LockLeft(StoreFailed):
    pass


class StorageFailed(StoreFailed):
    def __init__(self, message: str, database: str, error: str, kind: StorageErrorKind) -> None:
        super().__init__(message)
        self.database = database
        self.error = error
        self.kind = kind


class Fallback(Protocol):
    async def write(self, session_id: str, envelopes: Sequence[EventEnvelope]) -> str | None:
        """Add ``envelopes`` to the session's fallback file, made owner-only in the first place
        that can be written; returns its path, or ``None`` when no place could be written."""
        ...

    async def remove(self, session_id: str) -> None:
        """Delete the session's fallback files, wherever they are; one that can't be deleted is
        left, to be imported again at the next start."""
        ...


@dataclass(frozen=True)
class ParkedFile:
    path: str
    session_id: str


class ParkedEvents(Protocol):
    async def parked(self) -> list[ParkedFile]:
        """Every fallback file of this workspace."""
        ...

    async def read(self, file: ParkedFile) -> list[EventEnvelope]:
        """The envelopes in ``file``, in the order written, skipping types this orbit doesn't
        know. Raises :class:`ReadFailed` when it can't be read or holds something else."""
        ...

    async def delete(self, file: ParkedFile) -> None:
        """Delete ``file``; raises :class:`StoreFailed` when it can't."""
        ...


class SeqMark(Protocol):
    def max_seq(self) -> int:
        """The highest ``seq`` logged or reserved; 0 when none is."""
        ...

    async def reserve(self, seq: int) -> None:
        """Note that every ``seq`` up to ``seq`` may be handed out, logged or not, so none of
        them is handed out again. Raises :class:`StoreFailed`, a :class:`StorageFailed` when the
        database failed, when it can't."""
        ...


class EventLog(SeqMark, Protocol):
    async def latest_seq(self) -> int:
        """The highest ``seq`` logged or reserved now, by this orbit or another; 0 when none is.
        Raises :class:`ReadFailed` when it can't be read."""
        ...

    async def append(self, session_id: str, envelopes: Sequence[EventEnvelope]) -> int:
        """Add ``envelopes`` to the session's log, all of them or none, skipping those whose
        ``seq`` it holds already; returns how many it added. Raises :class:`StoreFailed`, a
        :class:`StorageFailed` when the database failed, when it can't."""
        ...

    async def read_recent_events(self, session_id: str, limit: PageLimit) -> list[SizedEvent]:
        """The last events logged of the session of the types frontends show, each with the size
        it was logged with, as many as fit ``limit`` by those sizes, the newest always, oldest
        first. Raises :class:`ReadFailed` when they can't
        be read."""
        ...

    async def read_events_before(
        self, session_id: str, before_seq: int, limit: PageLimit, role: PagedRole | None = None
    ) -> LogPage[SizedEvent]:
        """The page of the last shown events of the session before ``before_seq``, each with the
        size it was logged with, that fit ``limit`` by those sizes, the newest always, with a
        ``resume_seq`` when it was cut; with a ``role``, only its events, as
        :func:`~orbit.agent.domain.replay.select_role_events` picks them, in a page that may stop
        short of them and reads none before the role's ``first_seq``. Raises :class:`ReadFailed`
        when they can't be read."""
        ...

    async def read_role(self, session_id: str, role: str) -> PagedRole:
        """The ids of the agents the session's logged ``AgentStarted`` events started in
        ``role``, and the ``seq`` of its oldest logged event naming it as its own. Raises
        :class:`ReadFailed` when they can't be read."""
        ...

    async def read_events_after(self, session_id: str, after_seq: int) -> list[EventEnvelope]:
        """The events logged of the session after ``after_seq``, oldest first. Raises
        :class:`ReadFailed` when they can't be read."""
        ...

    async def read_log_bounds(self, session_id: str, since: int) -> LogBounds:
        """Where the session's log stands in its workspace's, for a frontend that saw the events
        up to ``since``. Raises :class:`ReadFailed` when that can't be read."""
        ...

    async def trim(self, session_id: str, limit: int, target: int) -> None:
        """When the session's log holds more than ``limit`` bytes, delete its oldest events until
        it holds less than ``target``, noting the trim; its newest event is always kept, so the
        log may stay over ``target``. Raises :class:`StorageFailed` when it can't."""
        ...

    async def is_trimmed(self, session_id: str) -> bool:
        """Whether events of the session were trimmed from its log. Raises :class:`ReadFailed`
        when that can't be read."""
        ...

    def log_size(self) -> int:
        """The bytes the sessions' logs hold, as last known; never waits for the log, so it may
        be read from any thread."""
        ...

    async def forget(self, session_id: str) -> None:
        """Delete the session's events and its log; raises :class:`StorageFailed` when it can't."""
        ...


class TurnMemoryStore(Protocol):
    """The memory each workspace's newest :data:`TURN_MEMORY_KEPT` turns used."""

    async def record_turn_memory(self, memory: TurnMemory, kept: int) -> None:
        """Record ``memory``, dropping its workspace's turns older than the newest ``kept``,
        :data:`TURN_MEMORY_KEPT` as orbit records them, in the same write. Raises
        :class:`StoreFailed`, a :class:`StorageFailed` when the database failed, when it can't,
        recording nothing."""
        ...

    async def list_turn_memory(self, workspace_ids: Collection[str]) -> list[TurnMemory]:
        """The turns recorded of the workspaces ``workspace_ids``, oldest first. Raises
        :class:`ReadFailed` when they can't be read."""
        ...


class RecipeImageStore(Protocol):
    """The images proven for a task's own recipe in the workspace, one per recipe."""

    async def save_recipe_image(self, image: RecipeImage) -> None:
        """Keep ``image`` as the workspace's newest recipe image, in place of the one kept for
        the same recipe; raises :class:`StoreFailed`, a :class:`StorageFailed` when the database
        failed, when it can't be kept."""
        ...

    async def list_recipe_images(self) -> list[RecipeImage]:
        """The workspace's recipe images, oldest kept first. Raises :class:`ReadFailed` when they
        can't be read or one isn't valid."""
        ...

    async def delete_recipe_images(self, names: Collection[str]) -> None:
        """Delete the workspace's images of the recipes ``names``, any not kept ignored; raises
        :class:`StoreFailed`, a :class:`StorageFailed` when the database failed, when they can't
        be deleted, deleting none."""
        ...


class SessionStore(EventLog, TurnMemoryStore, RecipeImageStore, Protocol):
    async def save(self, record: SessionRecord, changed: TaskRows | None = None) -> None:
        """Save ``record`` in place of the one saved with its id; raises :class:`StoreFailed`, a
        :class:`StorageFailed` when the database failed, when it can't. Given ``changed``, its
        tasks differ from those saved only in the rows ``changed`` writes and removes."""
        ...

    async def load(self, session_id: str) -> SessionRecord | Unreadable:
        """The record saved as ``session_id``, or why it can't be read, missing included."""
        ...

    async def list_sessions(self, only: str | None = None) -> list[StoredSession]:
        """Every saved session, or just the one whose id is ``only`` if it's saved, unreadable
        ones included. Raises :class:`ReadFailed` when the
        sessions can't be listed."""
        ...

    async def list_task_states(
        self, excluding: str, active_after: datetime | None
    ) -> list[SavedTasks]:
        """Each saved session with tasks but ``excluding``, by id, with its tasks in run order or
        why they can't be read, reading neither the sessions' records nor ``excluding``'s tasks.
        Given ``active_after``, only sessions last active after it are listed, along with any
        last active in the millisecond it falls in. Raises :class:`ReadFailed` when they can't
        be listed."""
        ...

    async def list_landings(self, excluding: str, prefix: str) -> list[Landing]:
        """Each task of the saved sessions but ``excluding`` that landed as a commit starting
        with ``prefix`` and has an end time, leaving out rows that can't be read. Raises
        :class:`ReadFailed` when they can't be listed."""
        ...

    async def delete(self, session_id: str) -> None:
        """Delete the session, its events and its lock, readable or not; raises
        :class:`StoreFailed`, a :class:`StorageFailed` when the database failed, when it can't,
        or :class:`LockLeft` when its lock file wasn't removed."""
        ...

    async def acquire(self, session_id: str) -> bool:
        """Lock the session for this orbit, taking over a lock left by one that ended; returns
        ``False`` when another running orbit has it locked. Raises :class:`StoreFailed` when the
        lock can't be taken."""
        ...

    async def release(self, session_id: str) -> None:
        """Unlock the session, if this orbit holds its lock; raises :class:`StoreFailed` when it
        can't."""
        ...

    async def load_review_count(self) -> SuperReviewCount:
        """The saved count of super reviews, empty when none is saved. Raises :class:`ReadFailed`
        when the store can't be read."""
        ...

    async def save_review_count(self, count: SuperReviewCount) -> None:
        """Save ``count``; raises :class:`StoreFailed`, a :class:`StorageFailed` when the
        database failed, when it can't."""
        ...

    async def load_fired_times(self) -> dict[str, datetime]:
        """The time each ``schedule`` trigger last fired, by name. Raises :class:`ReadFailed`
        when they can't be read."""
        ...

    async def save_fired_times(self, fired: Mapping[str, datetime]) -> None:
        """Save ``fired``, replacing those saved; raises :class:`StoreFailed`, a
        :class:`StorageFailed` when the database failed, when they can't be saved."""
        ...

    async def load_merge_holds(self) -> tuple[AnyHold, ...]:
        """The holds on merges into the user's branch, in the order they started. Raises
        :class:`ReadFailed` when they can't be read."""
        ...

    async def save_merge_holds(self, holds: Sequence[AnyHold]) -> None:
        """Save ``holds``, replacing those saved; raises :class:`StoreFailed`, a
        :class:`StorageFailed` when the database failed, when they can't be saved."""
        ...

    async def load_record_moves(self) -> dict[str, str]:
        """Each path tasks named a requirements record by, mapped to the path orbit moved it to
        when another record took its number. Raises :class:`ReadFailed` when they can't be read."""
        ...

    async def save_record_moves(self, moves: Mapping[str, str]) -> None:
        """Keep ``moves``, replacing a move kept from the same old path; raises
        :class:`StoreFailed`, a :class:`StorageFailed` when the database failed, when they can't
        be saved."""
        ...

    async def save_report(self, report: NewReport) -> int:
        """Save ``report``, numbered after the highest id ever given; returns its id. Raises
        :class:`StoreFailed`, a :class:`StorageFailed` when the database failed, when it can't be
        saved."""
        ...

    async def list_reports(self) -> list[ReportSummary]:
        """The reports kept, newest first. Raises :class:`ReadFailed` when they can't be read."""
        ...

    async def load_report(self, report_id: int) -> ReportShown | None:
        """The report ``report_id``, if one is kept. Raises :class:`ReadFailed` when it can't be
        read."""
        ...

    async def delete_report(self, report_id: int) -> bool:
        """Delete the report ``report_id``; returns whether one was kept. Raises
        :class:`StoreFailed`, a :class:`StorageFailed` when the database failed, when it can't."""
        ...

    async def load_habitat(self) -> HabitatRecord | None:
        """The workspace's habitat record, if one is saved. Raises :class:`ReadFailed` when it
        can't be read."""
        ...

    async def save_habitat(self, record: HabitatRecord) -> None:
        """Save ``record`` in place of the one saved; raises :class:`StoreFailed`, a
        :class:`StorageFailed` when the database failed, when it can't, and refuses with
        :class:`StoreFailed`, writing nothing, a record whose ``workspace_id`` isn't this
        workspace's."""
        ...

    async def save_habitat_proof(self, proof: HabitatProof) -> int:
        """Store ``proof``, numbered after the highest ever given, keeping only the newest
        :data:`PROOFS_KEPT`; returns its number. Raises :class:`StoreFailed`, a
        :class:`StorageFailed` when the database failed, when it can't be stored."""
        ...

    async def save_proof(self, proof: Proof) -> int:
        """Store ``proof``, numbered after the highest id the workspace holds; returns its id.
        Raises :class:`StoreFailed`, a :class:`StorageFailed` when the database failed, when it
        can't be stored."""
        ...

    async def load_proof(self, proof_id: int) -> StoredProof | None:
        """The workspace's proof ``proof_id``, if it has one. Raises :class:`ReadFailed` when it
        can't be read or isn't a valid proof."""
        ...

    async def list_kept_proof_paths(self, session_id: str) -> list[str]:
        """The file paths of the workspace's confirmed or landed proofs of the session
        ``session_id``, oldest proof first, read without the files' text or anything else of the
        proofs. Raises :class:`ReadFailed` when they can't be read."""
        ...

    async def list_path_proofs(self, session_id: str, path: str) -> list[StoredProof]:
        """The workspace's proofs of the session ``session_id`` holding a file at ``path``,
        whatever their state, oldest first. Raises :class:`ReadFailed` when they can't be read or
        one isn't a valid proof."""
        ...

    async def list_offered_commands(self, session_id: str) -> list[OfferedCommand]:
        """The folder command each of the workspace's confirmed or landed proofs of the session
        ``session_id`` offers, oldest first, read without the proofs' files, output or hidden
        variants. Raises :class:`ReadFailed` when they can't be read or one isn't valid."""
        ...

    async def list_newest_proofs(
        self, session_id: str, findings: Collection[FindingKey]
    ) -> list[StoredProof]:
        """The newest of the workspace's proofs of the session ``session_id`` of each of
        ``findings``, by batch and finding, whatever its state, oldest first; nothing for a
        finding without one. Raises :class:`ReadFailed` when they can't be read or one isn't a
        valid proof."""
        ...

    async def set_proof_state(self, proof_id: int, state: ProofRecordState) -> bool:
        """Set the state of the workspace's proof ``proof_id``; returns whether the workspace had
        it. Raises :class:`StoreFailed`, a :class:`StorageFailed` when the database failed, when
        it can't."""
        ...

    async def set_proof_hidden(self, proof_id: int, hidden: Mapping[str, str]) -> bool:
        """Give the workspace's proof ``proof_id`` the hidden variant of ``hidden``'s files, none
        to drop it, its old one deleted; returns whether the workspace had it. Raises
        :class:`StoreFailed`, a :class:`StorageFailed` when the database failed, when it can't."""
        ...

    async def add_scenario(self, scenario: Scenario, steps: Sequence[ScenarioStep] = ()) -> int:
        """Store ``scenario``, numbered after the highest id the workspace ever gave, so no id is
        given twice, with ``steps`` as the start of its history; returns its id. Raises
        :class:`StoreFailed`, a :class:`StorageFailed` when the database failed, when it can't
        be stored, storing neither."""
        ...

    async def update_scenario(self, stored: StoredScenario) -> bool:
        """Set the state of the workspace's scenario ``stored.id`` of ``stored``'s session to
        ``stored``'s, leaving its files and command as they are, and add the steps of a
        :class:`ChangedScenario` to its history, as
        :func:`~orbit.agent.domain.scenario_history.add_steps` adds them, in one write; returns
        whether the workspace had it. Raises :class:`StoreFailed`, a :class:`StorageFailed` when
        the database failed, when it can't, saving neither."""
        ...

    async def update_scenarios(self, changed: Collection[StoredScenario]) -> frozenset[int]:
        """Set the state of each of the workspace's scenarios ``changed`` holds, of its session,
        to its state, and add the steps of each :class:`ChangedScenario` to its history, in one
        write that touches only those, leaving their files and command as they are; returns the
        ids of those the workspace had. Raises :class:`StoreFailed`, a :class:`StorageFailed`
        when the database failed, when it can't, saving none of them."""
        ...

    async def save_scenario_files(self, stored: StoredScenario, written: ScenarioFiles) -> bool:
        """Set the state of the workspace's scenario ``stored.id`` of ``stored``'s session to
        ``stored``'s and its files and command to ``written``, and add the steps of a
        :class:`ChangedScenario` to its history, in one write; returns whether the workspace had
        it. Raises :class:`StoreFailed`, a :class:`StorageFailed` when the database failed, when
        it can't, saving neither."""
        ...

    async def add_scenario_steps(self, scenario_id: int, steps: Sequence[ScenarioStep]) -> bool:
        """Add ``steps`` to the history of the workspace's scenario ``scenario_id``, as
        :func:`~orbit.agent.domain.scenario_history.add_steps` adds them, in one write; returns
        whether the workspace had it. Raises :class:`StoreFailed`, a :class:`StorageFailed` when
        the database failed, when it can't, adding none of them."""
        ...

    async def list_scenario_steps(
        self, session_id: str, scenario_id: int
    ) -> tuple[ScenarioStep, ...]:
        """The history of the workspace's scenario ``scenario_id`` of the session
        ``session_id``, oldest first, none for one it hasn't. Raises :class:`ReadFailed` when it
        can't be read or a step isn't valid."""
        ...

    async def save_scenario_outputs(self, outputs: Mapping[int, LastRun | None]) -> int:
        """Set the last output and seed of each of the workspace's scenarios ``outputs`` names
        to its value, none to clear both, in one write that touches only those it has whose
        output or seed changes, leaving their state, files and command as they are; returns how
        many changed.
        Raises :class:`StoreFailed`, a :class:`StorageFailed` when the database failed, when it
        can't, saving none of them."""
        ...

    async def load_scenario(self, scenario_id: int) -> LoadedScenario | None:
        """The workspace's scenario ``scenario_id`` with its files, command, last output and last
        seed, if it has one. Raises :class:`ReadFailed`, naming the scenario but none of its files'
        text, when it can't be read or isn't a valid scenario."""
        ...

    async def read_scenario_commands(
        self, scenario_ids: Collection[int]
    ) -> tuple[ScenarioCommand, ...]:
        """The state and command of each of the workspace's scenarios ``scenario_ids`` that it
        has, by id, read at once without their files. Raises :class:`ReadFailed`, naming no
        file's text, when they can't be read or one isn't a valid scenario."""
        ...

    async def list_scenarios(self, session_id: str) -> tuple[StoredScenario, ...]:
        """The state of each of the workspace's scenarios of the session ``session_id``, oldest
        first, without their files and command. Raises
        :class:`ReadFailed`, naming the scenario but none of its files' text, when they can't be
        read or one isn't a valid scenario."""
        ...

    async def give_proofs_task(self, filing: ProofFiling) -> int:
        """Give the workspace's ``confirmed`` proofs of ``filing``'s findings, in its session's
        batch, the task they were filed to, in one write; returns how many it gave it. Raises
        :class:`StoreFailed`, a :class:`StorageFailed` when the database failed, when it
        can't."""
        ...

    async def list_task_proofs(
        self, session_id: str, task_ids: Collection[str]
    ) -> list[StoredProof]:
        """The workspace's proofs of the session ``session_id`` whose task is one of
        ``task_ids``, confirmed or landed, oldest first. Raises :class:`ReadFailed` when they
        can't be read or one isn't a valid proof."""
        ...

    async def save_finding_details(self, details: Sequence[FindingDetail]) -> None:
        """Keep ``details``, each in place of the one kept of the same finding of its session,
        in one write. Raises :class:`StoreFailed`, a :class:`StorageFailed` when the database
        failed, when it can't, keeping none of them."""
        ...

    async def load_finding(self, session_id: str, task_id: str, finding: str) -> KeptFinding | None:
        """The detail of finding ``finding`` of lens review task ``task_id`` of the session
        ``session_id`` with the newest proof of it, if any, read without its hidden variant's
        files; none when the workspace keeps no detail of it. Raises :class:`ReadFailed` when it
        can't be read or its proof isn't valid."""
        ...


class BackgroundFindingStore(Protocol):
    """The keys of the problems each background set of each workspace has reported, so each is
    reported once."""

    async def list_reported_findings(self, workspace_id: str, set_name: str) -> frozenset[str]:
        """The keys reported for the set ``set_name`` of the workspace ``workspace_id``. Raises
        :class:`ReadFailed`, a :class:`StoreFailed`, when they can't be read."""
        ...

    async def mark_findings_reported(
        self, workspace_id: str, set_name: str, keys: Collection[str], at: datetime
    ) -> None:
        """Record ``keys`` reported for the set ``set_name`` of the workspace ``workspace_id`` at
        ``at``, keeping the first time of a key already recorded. Raises :class:`StoreFailed`, a
        :class:`StorageFailed` when the database failed, when it can't, recording none of them."""
        ...

    async def forget_findings(
        self, workspace_id: str, set_name: str, keys: Collection[str]
    ) -> None:
        """Forget ``keys`` for the set ``set_name`` of the workspace ``workspace_id``, skipping
        those not recorded. Raises :class:`StoreFailed`, a :class:`StorageFailed` when the
        database failed, when it can't, forgetting none of them."""
        ...


class UsageLedger(Protocol):
    async def record(self, row: UsageRow) -> None:
        """Record ``row``; raises :class:`StoreFailed`, a :class:`StorageFailed` when the
        database failed, when it can't."""
        ...

    async def fill_spend(self, fill: SpendFill) -> UsageRow | None:
        """Record what ``fill.spent`` holds beyond the rows of its session as one row of no role
        and no model at :data:`EARLIER_AT`, and return it; none when the rows hold it all. Raises
        :class:`StoreFailed`, a :class:`StorageFailed` when the database failed, when it can't."""
        ...

    async def read_usage_totals(self, today_start: datetime) -> UsageTotalsData:
        """Today's totals, of the rows at or after ``today_start``, and lifetime ones, with what
        sessions spent before turns were recorded, per workspace and in all. Raises
        :class:`ReadFailed` when they can't be read."""
        ...


class BatchStore(Protocol):
    async def save_batch(self, batch: BatchSummary) -> None:
        """Keep ``batch`` in place of the batch of its name, if there is one, which keeps its
        place in the list; raises :class:`StorageFailed` when the database failed."""
        ...

    async def list_batches(self) -> list[BatchSummary]:
        """Every batch kept, in the order they were first kept; raises :class:`ReadFailed` when
        they can't be read."""
        ...

    async def delete_batch(self, name: str) -> None:
        """Forget the batch named ``name``, if there is one; raises :class:`StorageFailed` when
        the database failed."""
        ...


class PairStore(Protocol):
    """Each read raises :class:`ReadFailed` when it can't be read, and each write
    :class:`StorageFailed` when the database failed."""

    async def save_pair(self, pair: TaskPair) -> None:
        """Keep ``pair`` in place of the pair of its id, if there is one."""
        ...

    async def load_pair(self, pair_id: str) -> TaskPair | None: ...

    async def find_pairs_of_workspace(
        self, workspace_id: str, states: Collection[PairState]
    ) -> list[TaskPair]:
        """The pairs with a side in, or owned by, the workspace, in ``states``, in the order they
        were first kept."""
        ...

    async def find_versioned_pairs_of_workspace(self, workspace_id: str) -> list[VersionedPair]:
        """The pairs with a side in, or owned by, the workspace, each with its contract's latest
        version, in the order they were first kept, in one read."""
        ...

    async def find_pair_of_task(self, task: TaskRef) -> TaskPair | None: ...

    async def save_contract(self, contract: Contract) -> None:
        """Keep ``contract`` in place of the same version of its contract, if there is one."""
        ...

    async def save_counted_contract(self, contract: Contract, pair: TaskPair) -> None:
        """Keep ``contract``, a new version, and ``pair``, the pair counting it, together: either
        both are kept or neither is."""
        ...

    async def load_contract(self, contract_id: str, version: int) -> Contract | None: ...

    async def load_latest_contract(self, contract_id: str) -> Contract | None: ...

    async def add_peer_message(self, message: PeerMessage) -> None:
        """Keep ``message``, unread, after those already sent."""
        ...

    async def add_counted_message(self, message: PeerMessage, pair: TaskPair) -> None:
        """Keep ``message``, unread, after those already sent, and ``pair``, the pair counting
        it, together: either both are kept or neither is."""
        ...

    async def list_unread_messages(self, task: TaskRef) -> list[PeerMessage]:
        """The messages to ``task`` it hasn't read, in the order they were sent."""
        ...

    async def count_unread_messages(self, task: TaskRef) -> int: ...

    async def mark_messages_read(self, message_ids: list[str]) -> None:
        """Mark the messages ``message_ids`` read, skipping those not kept."""
        ...


class UpstreamFailed(Exception):
    """Raised when an external MCP server can't start or be reached, crashes, times out on a
    call, or drops the connection; the message says why, without the server's name."""


class CredentialsRefused(UpstreamFailed):
    def __init__(self, status: int) -> None:
        super().__init__(f"it refused orbit's credentials (HTTP {status})")
        self.status = status


class UpstreamSession(Protocol):
    async def list_tools(self) -> tuple[UpstreamTool, ...]:
        """The tools the server offers, every page of them, in its order. Raises
        :class:`UpstreamFailed` when the server fails."""
        ...

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Reply:
        """The server's answer to a call to its tool ``name``, an error if the tool says so.
        Raises :class:`UpstreamFailed` when the server fails."""
        ...

    async def close(self) -> None:
        """Close the connection, stopping the server if it was started for it."""
        ...


class McpConnector(Protocol):
    async def open(
        self, server: McpServer, cwd: str, env: Mapping[str, str], headers: Mapping[str, str]
    ) -> UpstreamSession:
        """A connection to ``server``: started in ``cwd``, made if it's missing, with ``env`` as
        its environment's own variables, if it has a command; sending ``headers`` with every
        request, if it has a URL. Raises :class:`UpstreamFailed` when it can't connect."""
        ...


class CredentialsUnreadable(Exception):
    pass


Credentials = Callable[[str], str | None]
"""The value of the variable named; ``None`` when it isn't set. Raises
:class:`CredentialsUnreadable` when they can't be read."""


class CertificateError(Exception):
    """Its message says why a certificate can't be made or its files written, and the fix."""


KeyType = Literal["ed25519", "p256"]

ReadServerPort = Callable[[], int]

ReadRevokedPort = Callable[[], Collection[str]]
"""The fingerprints of the client certificates the config's ``[server]`` revokes."""


class CertificateFiles[P](Protocol):
    """Each certificate is issued with its key as a ``P``; every method raises
    :class:`CertificateError` when a certificate can't be made, read, set aside or written."""

    @property
    def path(self) -> Path: ...

    @property
    def ca(self) -> Path: ...

    @property
    def ca_key(self) -> Path: ...

    @property
    def server(self) -> Path: ...

    @property
    def server_key(self) -> Path: ...

    def client(self, name: str) -> Path:
        """Where the certificate of the client ``name`` is; raises if ``name`` isn't a safe file
        name."""
        ...

    def client_key(self, name: str) -> Path:
        """Where the key of the client ``name`` is; raises if ``name`` isn't a safe file name."""
        ...

    def has_file(self, path: Path) -> bool: ...

    def read_server_name(self) -> str:
        """The first name the server's certificate was made for; raises if there's none."""
        ...

    def read_server_names(self) -> tuple[str, ...]:
        """The names the server's certificate holds, in order; raises if there's none."""
        ...

    def read_fingerprint(self, path: Path) -> str:
        """The SHA-256 fingerprint of the certificate at ``path``."""
        ...

    def listed(self) -> tuple[ListedCertificate, ...]:
        """The certificates there are, not those set aside."""
        ...

    def make_ca(self, hostname: str, key_type: KeyType) -> P: ...

    def issuer(self, key: Path | None) -> P:
        """The CA there is, its key read from ``key`` or else :attr:`ca_key`; raises if either is
        missing or the key isn't the CA's."""
        ...

    def issue_server(self, issuer: P, names: Sequence[str], key_type: KeyType, days: int) -> P:
        """A new server certificate for ``names`` that ``issuer`` signs; raises if a name is
        neither a hostname nor an IP address."""
        ...

    def issue_client(self, issuer: P, name: str, key_type: KeyType, days: int) -> P: ...

    def fingerprint(self, issued: P) -> str:
        """The SHA-256 fingerprint of the certificate of ``issued``."""
        ...

    def set_aside(self, paths: Sequence[Path]) -> Path:
        """Move the files at ``paths`` to a new directory, and return it."""
        ...

    def write_pair(self, certificate: Path, key: Path, issued: P) -> None:
        """Write the key of ``issued`` to ``key``, then its certificate to ``certificate``."""
        ...

    def write_client_bundle(self, path: Path, name: str, issuer: P, issued: P, url: str) -> None:
        """Write to ``path`` the bundle of the client ``name``: ``issued``, the certificate of
        ``issuer`` and a remote connecting to ``url`` with them."""
        ...
