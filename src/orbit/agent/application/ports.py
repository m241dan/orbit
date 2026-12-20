"""Ports: what the application needs from the outside world. Adapters in
:mod:`orbit.agent.external` (or tests) implement them; the CLI picks which.
"""

from asyncio import StreamReader
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal, Protocol

from orbit.agent.domain.agents import Agent
from orbit.agent.domain.certificate_list import ListedCertificate
from orbit.agent.domain.checks import ConfiguredChecks, Setup
from orbit.agent.domain.commits import Commit
from orbit.agent.domain.config_errors import ConfigError
from orbit.agent.domain.containers import BuildSpec, ContainerSpec
from orbit.agent.domain.habitat_proofs import HabitatProof
from orbit.agent.domain.habitat_proposals import HabitatProposal, ProposalVerdict
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.listings import FoundDirectory
from orbit.agent.domain.mcp_proxy import ProxiedTool, UpstreamTool
from orbit.agent.domain.mcp_servers import McpServer
from orbit.agent.domain.memory import Memory
from orbit.agent.domain.merge_holds import AnyHold
from orbit.agent.domain.ownership import WorkspaceOwner
from orbit.agent.domain.page_fetching import FetchedPage
from orbit.agent.domain.pairs import Contract, PeerMessage, TaskPair, TaskRef, VersionedPair
from orbit.agent.domain.purging import Purged, PurgeLosses
from orbit.agent.domain.registries_conf import RegistryPlan
from orbit.agent.domain.replay import LogBounds, LogPage, PagedRole
from orbit.agent.domain.reports import NewReport
from orbit.agent.domain.reviews import SuperReviewCount
from orbit.agent.domain.roles import Role
from orbit.agent.domain.runner_networks import GatewayTarget
from orbit.agent.domain.runtimes import Capabilities, Failure
from orbit.agent.domain.sessions import SessionRecord, Unreadable
from orbit.agent.domain.storage_halt import StorageErrorKind
from orbit.agent.domain.stray_processes import ProcessIdentity
from orbit.agent.domain.task_rows import TaskRows
from orbit.agent.domain.tools import OrbitToolNames
from orbit.agent.domain.usage import UsageFetch
from orbit.agent.domain.usage_totals import UsageRow, UsageTotalsData
from orbit.agent.domain.verification import StepOutcome, VerificationStep
from orbit.agent.domain.workspaces import RegisteredWorkspace
from orbit.protocol import (
    Event,
    EventEnvelope,
    MergeResult,
    PairState,
    ReportShown,
    ReportSummary,
    Settings,
    WorkspaceCloning,
)
from orbit.protocol.batches import BatchSummary

Publish = Callable[[Event], Awaitable[None]]
"""Publishes an event to the frontend."""


@dataclass(frozen=True)
class ContainerPlace:
    """A process runs in the container ``container_id``, in its directory ``cwd``."""

    container_id: str
    cwd: str


StepRunner = Callable[[VerificationStep, str, ContainerPlace], Awaitable[StepOutcome]]
"""Runs a verification step in a directory, in a container; returns how it came out."""

RunStep = Callable[[VerificationStep, str], Awaitable[StepOutcome]]
"""Runs a verification step in a checkout, wherever the habitat says steps run now; returns how
it came out."""

FileNames = Callable[[str], Collection[str]]
"""The names of the files in a directory; none when it can't be read, such as when it doesn't
exist."""

ReadChecks = Callable[[str], ConfiguredChecks]
"""Reads the checks the project's config in a directory sets now: its task checks, named sets,
setup and triggers; raises :class:`ChecksUnreadable` when it can't be read or is invalid."""

ReadAvailableMemory = Callable[[], Memory | None]
"""Reads the memory free for new work now; none where that can't be read."""

FindCapacity = Callable[[], Awaitable[Memory]]
"""Finds the memory the habitat runtime can give containers. Raises
:class:`RuntimeFailed` when it can't find it or the runtime doesn't answer."""

PruneContainers = Callable[[Mapping[str, str]], Awaitable[None]]
"""Removes every one of the habitat runtime's containers carrying every one of the labels given.
Raises :class:`RuntimeFailed` when it's refused, fails or the runtime doesn't answer."""

ConfigureRegistries = Callable[[], Awaitable[None]]
"""Makes the registries the user config's ``[images]`` names the habitat runtime's. Raises
:class:`RuntimeFailed` when it's refused, as by a runner reaching a remote Podman, fails or the
runtime doesn't answer."""

PlannerRoleReader = Callable[[], Role | ConfigError]
"""Reads the planner's role from the project's config again: the role, or why the config is
invalid."""

UsageSource = Callable[[], Awaitable[UsageFetch]]
"""Fetches the subscription's usage limits once."""

Workspace = Callable[[str], Awaitable[object]]
"""A fingerprint of the working tree in a directory, equal before and after a task that
changed no files; ``None`` when it can't be told."""

ChangedPaths = Callable[[str, str, str], Awaitable[list[str] | None]]
"""The repository-relative paths that differ between two fingerprints of the working tree in a
directory, as :data:`Workspace` gives them: the directory, then the tree before and the tree
after; ``None`` when that can't be told."""


@dataclass(frozen=True)
class ProposalTaken:
    """A habitat the builder proposed for task ``task_id``: its ``proposal``, the files of
    which are changed in the copy at ``root``, and whether it's the ``last`` the builder may
    make."""

    task_id: str
    root: str
    proposal: HabitatProposal
    last: bool


TakeProposal = Callable[[ProposalTaken], Awaitable[ProposalVerdict]]
"""Checks, builds, proves and lands a habitat the builder proposed, returning how that went."""


class TreeFailed(Exception):
    """Git, or the coder's tree, failed, as the message says."""


class ContractFilesFailed(TreeFailed):
    """The files of a pair's contract couldn't be written for its task's run, as the message
    says; its run fails as it would for want of its checkout."""


class HostFailed(Exception):
    """A server orbit runs, such as the host agents reach it through, couldn't serve, as the
    message says."""


class ChecksUnreadable(Exception):
    """The project's config couldn't be read, or is invalid, as the message says."""


class TempDirFailed(Exception):
    """A temporary directory for an agent to work in couldn't be made, as the message says."""


class CloneFailed(Exception):
    """Cloning a repository failed, as the message says, starting ``Couldn't clone <url>: ``:
    git's message, perhaps with a hint."""


class Cloner(Protocol):
    """What clones the repositories frontends ask a server to serve."""

    async def clone(self, url: str, progress: Callable[[WorkspaceCloning], None]) -> str:
        """The path of a new clone of the repository at ``url``, telling ``progress`` of git's
        progress as it clones. Raises :class:`CloneFailed` if it fails, having removed what it
        cloned; cancelled, it stops git and removes what it cloned before the cancellation
        ends."""
        ...

    async def remove(self, path: str) -> None:
        """Remove the clone at ``path``, one it made that couldn't be served, as far as it can."""
        ...


class WorkspaceDeletion(Protocol):
    """What deletes what orbit keeps of a workspace being purged, each part raising
    ``OSError`` if a file can't be deleted, or what the store raises if it fails."""

    async def remove_fallback_files(self, workspace: RegisteredWorkspace) -> int:
        """Delete the fallback files of ``workspace``; returns how many it deleted."""
        ...

    async def remove_session_locks(self, workspace_id: str) -> None:
        """Let go of the session locks of the workspace ``workspace_id`` and remove them."""
        ...

    async def remove_uploads(self, path: str) -> int:
        """Delete the uploads directory of the workspace at ``path`` and all it holds, if it's
        there, and nothing else of its orbit files; returns how many files it deleted."""
        ...

    async def remove_clone(self, path: str) -> None:
        """Delete the directory of the clone orbit made at ``path``, if it's there."""
        ...

    async def remove_checkouts(self, workspace_id: str) -> None:
        """Delete the checkouts orbit made for the workspace ``workspace_id``, if they're
        there."""
        ...

    async def remove_mirror(self, workspace_id: str) -> None:
        """Delete the mirror orbit keeps of the workspace ``workspace_id``'s repository, if it's
        there."""
        ...

    async def remove_records(self, workspace_id: str) -> int:
        """Delete the records of the workspace ``workspace_id``, its registration last, in one
        transaction; returns how many sessions it had."""
        ...


class WorkspacePurging(Protocol):
    """What purging a workspace needs from where it's registered and whoever serves it."""

    async def find(self, key: str) -> RegisteredWorkspace | None:
        """The workspace whose path or id is ``key``; ``None`` if none is registered so."""
        ...

    def held(self, workspace: RegisteredWorkspace) -> AbstractAsyncContextManager[str | None]:
        """Run the block keeping other orbits from taking ``workspace`` up, giving why another
        orbit already holds it, if one does."""
        ...

    async def losses(self, workspace: RegisteredWorkspace) -> PurgeLosses:
        """What purging ``workspace`` would lose, kept apart: what the directory of a clone
        orbit made holds that its remote doesn't, and what the coder's checkout holds that the
        main repository doesn't; none for a workspace with neither."""
        ...

    async def stop(self, workspace: RegisteredWorkspace) -> None:
        """Stop serving ``workspace``, if it's served, before what orbit keeps of it goes."""
        ...

    async def delete(self, workspace: RegisteredWorkspace) -> Purged:
        """Delete what orbit keeps of ``workspace``, as :func:`erase` orders it; returns what it
        deleted."""
        ...


class DirectoryLister(Protocol):
    """What reads the directories on the server's host for frontends browsing them."""

    async def resolved(self, path: str) -> str:
        """``path``, absolute, with every symlink in it followed, as far as there's anything
        there."""
        ...

    async def directories(self, path: str) -> list[FoundDirectory]:
        """The directories in the directory at ``path``, symlinks to directories included.
        Raises :class:`OSError`, such as :class:`FileNotFoundError` or
        :class:`PermissionError`, if it can't be read."""
        ...


class RepositoryLock(Protocol):
    """The lock the orbit owning a repository holds."""

    def take(self) -> WorkspaceOwner | None:
        """Take the lock; returns its owner when another orbit holds it instead. Raises
        ``OSError`` when it can't be taken for another reason."""
        ...

    def close(self) -> None:
        """Let go of the lock, if this holds it."""
        ...


@dataclass(frozen=True)
class Reply:
    """What orbit answers an agent's call with. ``is_error`` marks a refused or failed call."""

    text: str
    is_error: bool = False


CallHandler = Callable[[str, str, dict[str, Any]], Awaitable[Reply]]
"""Answers an agent's call: its token, the tool it called and the arguments."""

Tool = Callable[[dict[str, Any]], Awaitable[Reply]]
"""Answers a call to one of orbit's tools, given its arguments."""


@dataclass(frozen=True)
class ToolListing:
    """The tools an agent's ``tools/list`` shows: the ``orbit`` tools it may call, by name, and
    the ``proxied`` tools of MCP servers its role allows."""

    orbit: tuple[str, ...]
    proxied: tuple[ProxiedTool, ...] = ()


ToolLister = Callable[[str], Awaitable[ToolListing]]
"""Lists the tools an agent may call, by its token."""

TokenCheck = Callable[[str], bool]
"""Whether a token is one orbit issued to an agent and hasn't revoked."""


@dataclass(frozen=True)
class RefusalReports:
    """Where the gateway's proxy reports the hosts it refused: with the bearer ``token`` orbit
    gave it, each to ``record``, given the refused run's address and the host."""

    token: str
    record: Callable[[str, str], None]


class AgentHost(Protocol):
    """Where agents reach orbit: a server that passes their tool calls to a handler, lists
    each agent's tools as a lister says, and takes requests from beyond loopback only with a
    token a check says orbit issued."""

    async def start(self, handler: CallHandler, lister: ToolLister, is_issued: TokenCheck) -> str:
        """Start serving calls to ``handler``, listing each agent's tools as ``lister`` says and
        taking requests from beyond loopback only with a token ``is_issued`` accepts; returns
        the URL agents connect to. Raises :class:`HostFailed` when it can't serve."""
        ...

    async def stop(self) -> None:
        """Stop serving."""
        ...


# asyncio's own limit on a line its streams read.
STREAM_LIMIT = 64 * 1024


@dataclass(frozen=True)
class SpawnOptions:
    """How a command starts: in the directory ``cwd`` with the environment ``env``, carrying the
    process tag ``process_tag`` (a fresh one when ``None``), with ``stdin``, ``stdout`` and
    ``stderr`` as ``asyncio.create_subprocess_exec`` takes them, its streams reading lines of up
    to ``limit`` bytes."""

    cwd: str
    env: Mapping[str, str]
    process_tag: str | None = None
    stdin: int | None = None
    stdout: int | None = None
    stderr: int | None = None
    limit: int = STREAM_LIMIT


class ProcessInput(Protocol):
    """A running process's stdin, as Orbit's callers write to it."""

    def write(self, data: bytes) -> None:
        """Send ``data`` to the process, buffered until :meth:`drain`."""
        ...

    async def drain(self) -> None:
        """Wait until what was written can be sent on."""
        ...

    def close(self) -> None:
        """End the process's stdin."""
        ...


class RunningProcess(Protocol):
    """A started process, as Orbit's callers use it: its streams, those piped when it started
    and ``None`` otherwise, its exit, and the signals sent to it. ``asyncio.subprocess.Process``
    is one."""

    @property
    def stdin(self) -> ProcessInput | None:
        """The process's stdin, when piped."""
        ...

    @property
    def stdout(self) -> StreamReader | None:
        """The process's stdout, when piped."""
        ...

    @property
    def stderr(self) -> StreamReader | None:
        """The process's stderr, when piped."""
        ...

    @property
    def returncode(self) -> int | None:
        """The process's exit status, once it has exited."""
        ...

    async def wait(self) -> int:
        """The process's exit status, once it exits."""
        ...

    async def communicate(self) -> tuple[bytes, bytes]:
        """Everything the process writes to its stdout and its stderr until it exits, its stdin
        closed."""
        ...

    def send_signal(self, signal: int) -> None:
        """Send the process the signal numbered ``signal``."""
        ...


class Spawner(Protocol):
    """Starts commands in a container."""

    def spawn(
        self, command: Sequence[str], place: ContainerPlace, options: SpawnOptions
    ) -> AbstractAsyncContextManager[RunningProcess]:
        """``command`` started in ``place`` as ``options`` say; leaving the block stops it and
        whatever it started.

        Raises ``OSError`` when the program can't start.
        """
        ...


class RuntimeFailed(RuntimeError):
    """The habitat runtime refused a request, failed carrying it out (Podman's message), or
    didn't answer; the message says which."""


@dataclass(frozen=True)
class ContainerInfo:
    """The container ``id``, started from ``image``, carrying ``labels``, in ``state`` (such as
    ``running`` or ``exited``) as Podman names it."""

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
    """The pod ``pod_id`` a runtime started, holding the containers ``container_ids``, in the
    order of the specs they were started from."""

    pod_id: str
    container_ids: tuple[str, ...]


class HabitatRuntime(Protocol):
    """Starts containers, alone or together in pods, runs commands in them, lists the processes
    in them, and stops, lists and prunes them; builds images, adds the agent slice to them, and
    removes them; readies the gateway through which runs reach orbit, removes a workspace's run
    network, says how much memory it can give containers, and sets the registries its images
    are pulled through."""

    async def start(self, spec: ContainerSpec) -> StartedContainer:
        """Start a container from ``spec`` and return it, with its address on its workspace's
        run network.

        Raises :class:`RuntimeFailed` when it's refused, fails or the runtime doesn't answer.
        """
        ...

    async def start_pod(
        self, specs: Sequence[ContainerSpec], labels: Mapping[str, str]
    ) -> StartedPod:
        """Start a pod labelled ``labels``, on no network, holding a container from each of
        ``specs``, which reach each other on ``localhost`` and nothing else, and return it; one
        that fails to start is removed with what it started.

        Raises :class:`RuntimeFailed` when it's refused, fails or the runtime doesn't answer.
        """
        ...

    async def stop_pod(self, pod_id: str) -> None:
        """Remove the pod ``pod_id`` and its containers, killing what runs in them.

        Raises :class:`RuntimeFailed` when it's refused, fails or the runtime doesn't answer.
        """
        ...

    def spawn(
        self,
        container_id: str,
        command: Sequence[str],
        cwd: str,
        env: Mapping[str, str],
        limit: int = STREAM_LIMIT,
    ) -> AbstractAsyncContextManager[RunningProcess]:
        """``command`` running in the container ``container_id``, in ``cwd`` with the variables
        ``env``, its stdin, stdout and stderr piped, its streams reading lines of up to ``limit``
        bytes; leaving the block kills it if it still runs.

        Raises :class:`RuntimeFailed` when the runtime doesn't answer; the process's
        ``wait`` and ``communicate`` raise it when the command was refused or failed.
        """
        ...

    async def stop(self, container_id: str) -> None:
        """Remove the container ``container_id``, killing what runs in it.

        Raises :class:`RuntimeFailed` when it's refused, fails or the runtime doesn't answer.
        """
        ...

    async def list_containers(self, labels: Mapping[str, str]) -> list[ContainerInfo]:
        """The runtime's containers carrying every one of ``labels``.

        Raises :class:`RuntimeFailed` when it's refused, fails or the runtime doesn't answer.
        """
        ...

    async def prune(self, labels: Mapping[str, str]) -> None:
        """Remove every one of the runtime's pods and containers carrying every one of
        ``labels``, killing what runs in them.

        Raises :class:`RuntimeFailed` when it's refused, fails or the runtime doesn't answer.
        """
        ...

    async def list_processes(self, container_id: str) -> frozenset[ProcessIdentity]:
        """Every process in the container ``container_id``, each by its pid and start time.

        Raises :class:`RuntimeFailed` when it's refused, as for a container that isn't the
        runtime's or is gone, fails or the runtime doesn't answer.
        """
        ...

    async def build(self, spec: BuildSpec, on_line: Callable[[str], None]) -> str:
        """Build the image ``spec`` asks for, calling ``on_line`` with each line of the build's
        output as it comes, and return the image's id.

        Raises :class:`RuntimeFailed` when it's refused, fails (with the build's last lines) or
        the runtime doesn't answer.
        """
        ...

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

        Raises :class:`RuntimeFailed` when it's refused, fails (with the build's last lines) or
        the runtime doesn't answer.
        """
        ...

    async def remove_images(self, workspace_id: str, keep: Collection[str]) -> frozenset[str]:
        """Remove the runtime's own images of the workspace ``workspace_id``, but those whose
        ids are among ``keep`` and those they're built on, and return the ids of those
        removed, one gone already among them; one a container uses stays, and so does every
        kept one.

        Raises :class:`RuntimeFailed` when it's refused, a removal fails or the runtime doesn't
        answer.
        """
        ...

    async def remove_network(self, workspace_id: str) -> None:
        """Remove the runtime's run network of the workspace ``workspace_id``, having
        disconnected its gateway from it, so its subnet is free again; one gone already counts
        as removed, and one a container other than the gateway is on stays.

        Raises :class:`RuntimeFailed` when it's refused, the removal fails or the runtime
        doesn't answer.
        """
        ...

    async def find_capacity(self) -> Memory:
        """The memory the runtime can give containers.

        Raises :class:`RuntimeFailed` when it can't find it or the runtime doesn't answer.
        """
        ...

    async def ensure_gateway(self, target: GatewayTarget) -> str:
        """The MCP URL runs on ``target``'s workspace's run network reach orbit at, through the
        runtime's gateway relaying to ``orbit serve`` at its upstream, started or readied as it
        needs, its proxy letting them reach what ``target`` allows, told again each time.

        Raises :class:`RuntimeFailed` when it's refused, as when the runtime runs no gateway,
        fails or the runtime doesn't answer.
        """
        ...

    async def configure_registries(self, plan: RegistryPlan) -> None:
        """Make the registries ``plan`` says, each registry's mirrors and those blocked, the
        registries the runtime's images are pulled through, in place of those it set before.

        Raises :class:`RuntimeFailed` when it's refused, as when the runtime can't change its
        registries, fails or the runtime doesn't answer.
        """
        ...


@dataclass(frozen=True)
class AgentLaunch:
    """How to start ``agent``: connected to orbit at ``url``, told ``prompt``, with ``settings``,
    working in the directory ``cwd`` for the workspace ``workspace_id``, in its session
    ``session_id``. ``instructions`` describe its role, and ``tools`` are the orbit tools it may
    call. ``traceparent`` and ``tracestate`` are the W3C trace context of the agent's process
    span, if it's traced, for the runtime's own spans to join as its children. ``process_tag`` is
    the tag every process the agent starts carries, drawn by whoever makes the launch. ``place``
    is the container its process runs in, in the directory :attr:`workdir` names, once the
    desk houses it; none before, as for a launch no container houses, which no runtime
    starts."""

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
    place: ContainerPlace | None = None

    @property
    def workdir(self) -> str:
        """The directory the agent works in, as its process sees it: its container's, when it
        runs in one, else ``cwd``."""
        return self.cwd if self.place is None else self.place.cwd


class ProcessScanFailed(RuntimeError):
    """The live processes couldn't be listed, so which an agent left running can't be told."""


ContainerScan = Callable[[], Awaitable[frozenset[ProcessIdentity]]]
"""Every live process in an agent's turn's container. Raises :class:`ProcessScanFailed` when it
can't tell, as when the container is gone."""

ContainerScanner = Callable[[str], ContainerScan]
"""The scan of the container with an id, an agent's turn's."""


class ResumeFailed(RuntimeError):
    """The launcher couldn't carry a conversation on from its handle, as when the conversation
    the handle names is gone."""


class AgentLauncher(Protocol):
    """Starts agents as processes of a runtime, which can do what its :attr:`capabilities`
    say."""

    @property
    def capabilities(self) -> Capabilities:
        """What the launcher's runtime can do."""
        ...

    @property
    def orbit_tools(self) -> OrbitToolNames:
        """Orbit's own name for each of its tools, by the name the runtime's stream reports it
        by."""
        ...

    def run_agent(self, launch: AgentLaunch) -> AsyncIterator[Event]:
        """Start the agent as ``launch`` says, and yield what it does until its process
        exits: ``TurnStarted`` first, ``TurnFinished`` last.

        Raising signals a crash. Cancellation arrives as ``asyncio.CancelledError``; the
        launcher must stop the process and re-raise.
        """
        ...

    def converse(self, turn_id: str, launch: AgentLaunch) -> AsyncIterator[Event]:
        """Run one turn, ``turn_id``, of the agent's ongoing conversation, ``launch.prompt``
        being what it's told: the first turn starts it, and later ones carry it on. Yields and
        stops like :meth:`run_agent`; a turn that can't carry it on from its handle raises
        :class:`ResumeFailed`."""
        ...

    def conversation(self, agent_id: str) -> str | None:
        """The handle of the conversation agent ``agent_id``'s turns carry on, which only the
        launcher understands; ``None`` before one has started it."""
        ...

    def set_conversation(self, agent_id: str, handle: str | None) -> None:
        """Have agent ``agent_id``'s next turn carry on the conversation ``handle``, one this
        launcher's :meth:`conversation` gave, or start a new one when it's ``None``."""
        ...

    def failure(self, message: str) -> Failure | None:
        """The failure an agent's error ``message`` tells, as the launcher's runtime words it:
        its usage limit or its API not answering; ``None`` for any other error."""
        ...

    def build_home_files(self, launch: AgentLaunch) -> Mapping[str, str]:
        """The files written fresh into the home of the container ``launch``'s agent runs in,
        by path from the home, each one's text: its runtime's settings, and the agent's config
        where the runtime reads it from there."""
        ...


@dataclass(frozen=True)
class CopyChanges:
    """What a copy changed: the ``files`` it changed since the ``start`` commit it shares with
    a base, committed or not, untracked ones included, by path from its root, each one's text,
    or ``None`` for one deleted."""

    start: str
    files: Mapping[str, str | None] = field(hash=False)


@dataclass(frozen=True)
class Merge:
    result: MergeResult
    detail: str = ""


Replay = Literal["replayed", "dropped"]
"""What came of the commits after those set aside: ``replayed`` where the set aside ones started,
or ``dropped`` with them, as they conflicted without them."""

Restore = Literal["replayed", "applied", "refused"]
"""What came of bringing commits set aside back for a fix to work on: ``replayed`` as they
were; ``applied``, as they didn't replay cleanly, as changes on the tree's head not committed,
their conflicts marked in its files for the fix to resolve; or ``refused``, the tree left as it
was, as git couldn't bring them back either way."""


@dataclass(frozen=True)
class SetAside:
    """Commits taken off the coder's branch, kept under the ref ``ref``, and what came of the
    commits after them, ``replay``."""

    ref: str
    replay: Replay


class TempDirs(Protocol):
    """Makes the empty temporary directories agents whose role works in none work in, and
    removes them."""

    async def make(self) -> str:
        """A new, empty temporary directory's path. Raises :class:`TempDirFailed` if one can't be
        made; cancelled, it removes the one it was making before the cancellation ends."""
        ...

    async def remove(self, path: str) -> None:
        """Remove the temporary directory at ``path``, with everything in it, as far as it can."""
        ...


class IdentityStateFailed(Exception):
    """An identity's runtime state couldn't be made or seeded; the message says why, naming
    paths but never what a file holds."""


class IdentityStates(Protocol):
    """Keeps each identity's runtime state, under orbit's state directory, from which its
    containers bind their runtime's login and conversations."""

    async def prepare(self, identity: str, runtime: str) -> str:
        """The root of ``identity``'s runtime state, with what ``runtime`` keeps there made and,
        while it holds no login, seeded from orbit's own user's. Raises
        :class:`IdentityStateFailed` when it can't be."""
        ...


WriteContract = Callable[[Contract], Awaitable[str]]
"""The directory holding the files of a version of a pair's contract, written once, never over
files already written. Raises :class:`ContractFilesFailed` when they can't be written."""

MountContract = Callable[[Contract], Awaitable[None]]
"""Write the files of a version of a pair's contract for a workspace's runs to mount, as
:data:`WriteContract` does, telling of a failure rather than raising it, as the next run that
mounts them tries again."""

MakeUploads = Callable[[], Awaitable[str | None]]
"""The path of the workspace's uploads folder, made now if it's missing, if it's a real
directory inside the workspace; none when it can't be made there, is a symlink, lies through
one, or can't be looked at."""


class UploadFailed(Exception):
    """The files a message carries couldn't all be stored; none of them was kept."""


@dataclass(frozen=True)
class Upload:
    """A file to store: its ``name`` as sent, its content, ``data``, and the ``text`` to store
    beside it, a PDF's for a planner that can't read PDFs, if any."""

    name: str
    data: bytes
    text: str | None = None


@dataclass(frozen=True)
class StoredUpload:
    """A file as stored, by the ``name`` it's stored under, and the name of the ``text`` stored
    beside it, if any."""

    name: str
    text: str | None = None


class Uploads(Protocol):
    """Stores the files messages to the planner carry, in the workspace's uploads directory,
    which git ignores."""

    async def store(self, uploads: Sequence[Upload], day: date) -> tuple[StoredUpload, ...]:
        """Store each of ``uploads`` whole, under the name
        :func:`~orbit.agent.domain.uploads.name_upload` gives it on ``day``, with its text
        beside it, if any, having git ignore the directory; returns them as stored, in order.
        Raises :class:`UploadFailed` if any can't be stored, having removed those it wrote."""
        ...

    async def remove(self, stored: Sequence[StoredUpload]) -> None:
        """Remove each of ``stored``, with its text beside it, if any, skipping those already
        gone. Raises :class:`UploadFailed` if any can't be removed."""
        ...


class PdfUnreadable(Exception):
    """A PDF's pages couldn't be read."""


class PdfReader(Protocol):
    """Reads PDFs. Its methods raise :class:`PdfUnreadable` for content they can't read."""

    async def count_pages(self, data: bytes) -> int:
        """The number of pages of the PDF ``data``."""
        ...

    async def extract_text(self, data: bytes) -> str:
        """The text of the PDF ``data``, page by page."""
        ...


class PageRefused(Exception):
    """A page wasn't fetched: its URL, a redirect, the address its host resolves to or the page
    itself was refused, or fetching it failed, as the message says, to the agent."""


PageFetcher = Callable[[str, Collection[str]], Awaitable[FetchedPage]]
"""The page at a URL, fetched over HTTPS from a public address alone, following redirects, the
owner's blocked hosts, the second argument, refused wherever the fetch goes, as
:mod:`orbit.agent.domain.page_fetching` says.
Raises :class:`PageRefused` when it's refused or fails."""


class Copies(Protocol):
    """Makes the writable copies of the workspace agents whose role works in a copy work in, set
    up, never the user's checkout, and removes them. Its methods raise :class:`TreeFailed` when
    a copy can't be made, listed or removed."""

    async def make(self) -> str:
        """A new copy's path."""
        ...

    async def remove(self, path: str) -> None:
        """Remove the copy at ``path``."""
        ...

    async def leftovers(self) -> list[str]:
        """The paths of the copies there are that this one didn't make: those earlier runs, or
        another orbit, made."""
        ...


class Checkouts(Protocol):
    """Trees made from a workspace's mirror of its repository, apart from the repository
    itself: shared checkouts, which borrow the mirror's objects and name nothing of the
    repository's.

    Workspace ids and checkout names are single path segments. Its methods raise
    :class:`TreeFailed` when git or a checkout fails, or a name isn't one.
    """

    async def make(self, workspace_id: str, commit: str, name: str) -> str:
        """Make the checkout ``name`` of the workspace ``workspace_id`` at ``commit``, from
        its mirror caught up with the repository; returns its path. A name already in use
        fails."""
        ...

    async def make_workroom(self, workspace_id: str, name: str) -> str:
        """Make the empty directory ``name`` among the workspace ``workspace_id``'s checkouts,
        for a run that works in no checkout, one left under its name by an earlier orbit
        replaced; returns its path, which :meth:`drop` deletes."""
        ...

    async def collect(self, path: str, message: str) -> str | None:
        """Commit everything in the checkout at ``path`` with ``message`` and keep the commit
        in the mirror; returns it, or ``None`` when there was nothing to commit."""
        ...

    async def read_changes(self, path: str, base: str) -> CopyChanges:
        """The files the checkout at ``path`` changed since the commit it shares with ``base``,
        committed or not, untracked ones included, and that commit."""
        ...

    async def write_files(self, path: str, files: Mapping[str, str | None]) -> None:
        """Write ``files`` into the checkout at ``path``: by path from its root, each one's
        text, or ``None`` to delete it."""
        ...

    async def drop(self, path: str) -> None:
        """Delete the checkout at ``path``, if it's there, and the refs the mirror kept for
        it."""
        ...

    async def find(self, workspace_id: str, name: str) -> str | None:
        """The path of the workspace ``workspace_id``'s checkout ``name``, kept from earlier;
        ``None`` when there isn't one."""
        ...


RunSetup = Callable[[Setup, str], Awaitable[str | None]]
"""Runs a setup in the tree at a path; returns why it failed, none once it's done. Raises
:class:`TreeFailed` when it can't be started."""


@dataclass(frozen=True)
class SetupRunners:
    """How a tree's setups run: its own with ``tree``, as :meth:`CoderTree.prepare` readies it,
    and a copy's with ``copy``."""

    tree: RunSetup
    copy: RunSetup


class CoderTree(Protocol):
    """The working tree the coding agent works in, apart from the user's checkout, and the
    branch its commits are merged into from there.

    ``setup`` is what sets it up now; ``branch`` is the branch its commits are made on. Its
    methods raise :class:`TreeFailed` when git or the tree fails.
    """

    setup: Setup | None
    branch: str

    async def prepare(self, keep: bool) -> str:
        """Get the tree ready for a task and return its path. It catches up with the base
        branch; unless ``keep``, changes left in it are put aside (never deleted) first."""
        ...

    async def commit(self, message: str) -> bool:
        """Commit everything in the tree; returns whether there was anything to commit."""
        ...

    async def integrate(self) -> Merge:
        """Merge the tree's commits into the base branch, fast-forward only."""
        ...

    async def land(self, path: str, commit: str) -> Merge:
        """Land ``commit``, the head of the checkout at ``path``, on the base branch, by the
        fast-forward :meth:`integrate` uses, ``blocked`` when the base moved past where it
        starts or the user's checkout can't take it; it's kept under a ref of the repository's
        either way."""
        ...

    async def has_changes(self) -> bool:
        """Whether the tree has changes not committed, untracked files included."""
        ...

    async def head(self) -> str:
        """The tree's latest commit."""
        ...

    async def base_commit(self) -> str:
        """The base's latest commit: the base branch's, or the main checkout's ``HEAD`` while
        there's no base branch. Works before the tree exists."""
        ...

    async def show(self, commits: Sequence[str]) -> str:
        """Each of ``commits``' message and diff."""
        ...

    async def messages(self, commits: Sequence[str]) -> list[str]:
        """Each of ``commits``' whole message, subject and body, in the order given."""
        ...

    async def landed_since(self, commit: str, until: str | None = None) -> list[str]:
        """The subjects of the commits after ``commit``, up to ``until`` or, without it, on the
        base, oldest first."""
        ...

    async def changed_files(self, start: str, end: str) -> list[str]:
        """The paths of the files the commits after ``start`` up to ``end`` changed; a moved
        file changed both its old path and its new one."""
        ...

    async def list_commits(self, start: str, end: str) -> list[Commit]:
        """The commits after ``start`` up to ``end``, oldest first."""
        ...

    async def set_aside(self, start: str, end: str) -> SetAside:
        """Take the commits after ``start`` up to ``end`` off the tree's branch, its tip kept
        under a ref of its own so nothing is lost, and replay those after ``end`` onto
        ``start``; those are taken off too if they conflict."""
        ...

    async def replay_aside(self, start: str, end: str) -> Replay:
        """Replay the commits after ``start`` up to ``end``, as :meth:`set_aside` kept them,
        onto the tree's head; ``dropped``, the tree left as it was, if they don't replay
        cleanly."""
        ...

    async def restore_aside(self, start: str, end: str) -> Restore:
        """Bring the commits after ``start`` up to ``end``, as :meth:`set_aside` kept them, back
        onto the tree's head for a fix to work on: replayed if they replay cleanly, or else
        their changes applied, not committed, with their conflicts left in the files."""
        ...

    async def tracked_files(self, commit: str) -> list[str]:
        """The paths of the files git tracks at ``commit``, from the repository's root."""
        ...

    async def find_tracked(self, commit: str, paths: Collection[str]) -> frozenset[str]:
        """Those of ``paths``, from the repository's root, that git tracks as files at
        ``commit``, each taken literally, never as a pattern; asked in proportion to
        ``paths``, not to the tree."""
        ...

    async def read_blob_ids(self, commit: str) -> Mapping[str, str]:
        """The blob id of every file git tracks at ``commit``, by its path from the
        repository's root; listed in one go."""
        ...

    async def read_files(self, commit: str, paths: Sequence[str]) -> Mapping[str, str]:
        """The text of each file at ``paths``, from the repository's root, as ``commit`` has
        it, its ends stripped, by path; read in one go.

        Raises ``TreeFailed`` when one of them isn't a file at ``commit``, or git can't read
        them.
        """
        ...

    async def snapshot(self, commit: str) -> str:
        """A separate, detached tree at ``commit`` to read, under a name of its own that no
        other snapshot, earlier or in another session, shares; returns its path."""
        ...

    async def drop(self, path: str) -> None:
        """Remove the snapshot at ``path``."""
        ...

    async def copy(self, commit: str) -> str:
        """A separate, writable, detached tree at ``commit``, set up as the tree is, under a name
        of its own in the copies' folder; returns its path."""
        ...

    async def drop_copy(self, path: str) -> None:
        """Remove the copy at ``path``."""
        ...

    async def copies(self) -> list[str]:
        """The paths of the copies in the copies' folder that this tree didn't make."""
        ...

    async def untracked(self) -> frozenset[str]:
        """Files in the tree git neither tracks nor ignores (a new directory as one entry)."""
        ...

    async def ignore(self, paths: Collection[str]) -> None:
        """Have git ignore ``paths`` from now on, without changing any tracked file."""
        ...

    async def leftovers(self) -> list[str]:
        """Notes on work left behind by earlier runs: unmerged commits, put-aside changes, and
        snapshots this tree didn't make (left in place, as another session may be using them)."""
        ...

    def use_setup(self, setup: Setup | None) -> None:
        """Set the tree up with ``setup`` from the next :meth:`prepare` on."""
        ...

    def use_setup_runners(self, runners: SetupRunners) -> None:
        """Run the tree's setup, and its copies', with ``runners`` from now on."""
        ...


@dataclass(frozen=True)
class StoredSession:
    """A saved session: its session ``id``, its ``record`` or why that's unreadable, and whether
    another running orbit has it open (``locked``)."""

    id: str
    record: SessionRecord | Unreadable
    locked: bool


class StoreFailed(Exception):
    """A call to the store failed, as its message says."""


class ReadFailed(StoreFailed):
    """A read from the store failed, as its message says."""


class LockLeft(StoreFailed):
    """A session was deleted, but its lock file couldn't be removed, as the message says."""


class StorageFailed(StoreFailed):
    """A write to the store failed, as ``message`` says: ``database`` is its file, ``error`` the
    error as the database reported it, and ``kind`` what orbit makes of that."""

    def __init__(self, message: str, database: str, error: str, kind: StorageErrorKind) -> None:
        super().__init__(message)
        self.database = database
        self.error = error
        self.kind = kind


class Fallback(Protocol):
    """Where a session's events go when the store can't take them."""

    async def write(self, session_id: str, envelopes: Sequence[EventEnvelope]) -> str | None:
        """Add ``envelopes``, events of the session ``session_id``, to its fallback file, made
        owner-only in the first place that can be written; returns the file's path, or ``None``
        when no place could be written."""
        ...

    async def remove(self, session_id: str) -> None:
        """Delete the session ``session_id``'s fallback files, wherever they are; one that can't
        be deleted is left, to be imported again at the next start, its events skipped as
        stored."""
        ...


@dataclass(frozen=True)
class ParkedFile:
    """A fallback file an earlier run left: its ``path``, holding events of the session
    ``session_id``, and whether it's ``legacy``, named by its session alone as earlier orbits
    named it, so it may be another workspace's."""

    path: str
    session_id: str
    legacy: bool = False


class ParkedEvents(Protocol):
    """The fallback files of this workspace, in every place they go."""

    async def parked(self) -> list[ParkedFile]:
        """Every fallback file of this workspace, by path, and every legacy one that may be."""
        ...

    async def read(self, file: ParkedFile) -> list[EventEnvelope]:
        """The envelopes in ``file``, in the order written, but for those of types this orbit
        doesn't know; raises :class:`ReadFailed` when it can't be read or holds something else."""
        ...

    async def delete(self, file: ParkedFile) -> None:
        """Delete ``file``; raises :class:`StoreFailed` when it can't."""
        ...


class SeqMark(Protocol):
    """Where the highest ``seq`` handed out is marked, logged or not."""

    def max_seq(self) -> int:
        """The highest ``seq`` logged or reserved; 0 when none is."""
        ...

    async def reserve(self, seq: int) -> None:
        """Note that every ``seq`` up to ``seq`` may be handed out, logged or not, so that the
        highest ``seq`` logged counts it from now on and none of them is handed out again. Raises
        :class:`StoreFailed`, a :class:`StorageFailed` when the database failed, when it can't."""
        ...


class EventLog(SeqMark, Protocol):
    """Where sessions' events are kept, each session's in ``seq`` order."""

    async def latest_seq(self) -> int:
        """The highest ``seq`` logged or reserved now, by this orbit or another; 0 when none is.
        Raises :class:`ReadFailed` when it can't be read."""
        ...

    async def append(self, session_id: str, envelopes: Sequence[EventEnvelope]) -> int:
        """Add ``envelopes``, events of the session ``session_id``, to its log, all of them or
        none, skipping those whose ``seq`` it holds already; returns how many it added. Raises
        :class:`StoreFailed`, a :class:`StorageFailed` when the database failed, when it can't."""
        ...

    async def recent(self, session_id: str, limit: int) -> list[EventEnvelope]:
        """The last ``limit`` events logged of the session ``session_id`` of the types frontends
        show, oldest first, leaving out :data:`~orbit.protocol.HIDDEN_EVENT_TYPES`. Raises
        :class:`ReadFailed` when they can't be read."""
        ...

    async def before(
        self, session_id: str, before_seq: int, limit: int, role: PagedRole | None = None
    ) -> LogPage:
        """The page of the last ``limit`` events logged of the session ``session_id`` before
        ``before_seq`` of the types frontends show, and where earlier shown ones remain to be
        read from, if they may; with a ``role``, only that role's events, as
        :func:`~orbit.agent.domain.replay.select_role_events` picks them, given its agents, a
        page that may stop short of them, with fewer events than ``limit`` or none, to bound
        the log a page reads, and that reads none before the role's ``first_seq``. Raises
        :class:`ReadFailed` when they can't be read."""
        ...

    async def read_role(self, session_id: str, role: str) -> PagedRole:
        """The role ``role`` as the session ``session_id``'s log knows it: the ids of the agents
        its logged ``AgentStarted`` events started in it, and the ``seq`` of its oldest logged
        event naming it as its own. Raises :class:`ReadFailed` when they can't be read."""
        ...

    async def after(self, session_id: str, after_seq: int) -> list[EventEnvelope]:
        """The events logged of the session ``session_id`` after ``after_seq``, oldest first.
        Raises :class:`ReadFailed` when they can't be read."""
        ...

    async def bounds(self, session_id: str, since: int) -> LogBounds:
        """Where the log of the session ``session_id`` stands in its workspace's, for a frontend
        that saw the events up to ``since``. Raises :class:`ReadFailed` when that can't be
        read."""
        ...

    async def trim(self, session_id: str, limit: int, target: int) -> None:
        """When the log of the session ``session_id`` holds more than ``limit`` bytes, delete
        its oldest events until it holds less than ``target``, noting that it was trimmed;
        its newest event is always kept, so one of ``target`` bytes or more leaves the log over
        ``target``, or even ``limit``, until a later event is appended. Raises
        :class:`StorageFailed` when it can't."""
        ...

    async def trimmed(self, session_id: str) -> bool:
        """Whether events of the session ``session_id`` were trimmed from its log. Raises
        :class:`ReadFailed` when that can't be read."""
        ...

    def log_size(self) -> int:
        """The bytes the logs of the sessions hold, as last known: when the log was opened, or
        since it last wrote them; never waits for the log, so it may be read from any thread."""
        ...

    async def forget(self, session_id: str) -> None:
        """Delete the events of the session ``session_id`` from its log, and its log with them;
        raises :class:`StorageFailed` when it can't."""
        ...


class SessionStore(EventLog, Protocol):
    """Where saved sessions are kept, each locked while an orbit has it open, with their events'
    log and the repository's count of commits since the last super review."""

    async def save(self, record: SessionRecord, changed: TaskRows | None = None) -> None:
        """Save ``record``, replacing the one saved with its id; raises :class:`StoreFailed`, a
        :class:`StorageFailed` when the database failed, when it can't. Given ``changed``, the
        tasks ``record`` holds differ from those saved with its id only in the rows ``changed``
        writes and removes, so a store keeping each task apart need write no other."""
        ...

    async def load(self, session_id: str) -> SessionRecord | Unreadable:
        """The record saved as ``session_id``, or why it can't be read (missing included)."""
        ...

    async def sessions(self) -> list[StoredSession]:
        """Every saved session, unreadable ones included, by id; none when none is saved. Raises
        :class:`ReadFailed` when the sessions can't be listed."""
        ...

    async def delete(self, session_id: str) -> None:
        """Delete the session ``session_id``, its events and its lock, readable or not; raises
        :class:`StoreFailed`, a :class:`StorageFailed` when the database failed, when it can't,
        or :class:`LockLeft` when the session was deleted but its lock file wasn't removed."""
        ...

    async def acquire(self, session_id: str) -> bool:
        """Lock the session ``session_id`` for this orbit; returns ``False`` when another
        running orbit has it locked. A lock left by one that ended is taken over. Raises
        :class:`StoreFailed` when the lock can't be taken."""
        ...

    async def release(self, session_id: str) -> None:
        """Unlock the session ``session_id``, if this orbit holds its lock; raises
        :class:`StoreFailed` when it can't."""
        ...

    async def review_count(self) -> SuperReviewCount:
        """The commits since the last super review and the commit it reviewed, with the super
        reviews so far, the number of the one that last sampled each file, and the knowledge
        reviews' count; none of any when none is saved. Raises :class:`ReadFailed` when the
        store can't be read."""
        ...

    async def save_review_count(self, count: SuperReviewCount) -> None:
        """Save ``count`` as the commits since the last super review and the commit it
        reviewed, with the super reviews so far, the files they sampled, and the knowledge
        reviews' count; raises
        :class:`StoreFailed`, a :class:`StorageFailed` when the database failed, when it
        can't."""
        ...

    async def fired_times(self) -> dict[str, datetime]:
        """The time each ``schedule`` trigger last fired, by name; none when none is saved.
        Raises :class:`ReadFailed` when they can't be read."""
        ...

    async def save_fired_times(self, fired: Mapping[str, datetime]) -> None:
        """Save ``fired`` as the time each ``schedule`` trigger last fired, by name, replacing
        those saved; raises :class:`StoreFailed`, a :class:`StorageFailed` when the database
        failed, when they can't be saved."""
        ...

    async def merge_holds(self) -> tuple[AnyHold, ...]:
        """The holds on merges into the user's branch, the named sets' and the blocking
        findings', in the order they started; none when none is saved. Raises
        :class:`ReadFailed` when they can't be read."""
        ...

    async def save_merge_holds(self, holds: Sequence[AnyHold]) -> None:
        """Save ``holds`` as the holds on merges, replacing those saved; raises
        :class:`StoreFailed`, a :class:`StorageFailed` when the database failed, when they
        can't be saved."""
        ...

    async def record_moves(self) -> dict[str, str]:
        """Where orbit moved each requirements record whose number another record took: each
        path tasks named it by mapped to the path it moved to. Raises :class:`ReadFailed` when
        they can't be read."""
        ...

    async def save_record_moves(self, moves: Mapping[str, str]) -> None:
        """Keep ``moves``, each record's old path mapped to its new one, replacing a move kept
        from the same old path; raises :class:`StoreFailed`, a :class:`StorageFailed` when the
        database failed, when they can't be saved."""
        ...

    async def save_report(self, report: NewReport) -> int:
        """Save ``report``, numbered after the highest id ever given; returns its id. Raises
        :class:`StoreFailed`, a :class:`StorageFailed` when the database failed, when it can't
        be saved."""
        ...

    async def reports(self) -> list[ReportSummary]:
        """The reports kept, newest first. Raises :class:`ReadFailed` when they can't be
        read."""
        ...

    async def report(self, report_id: int) -> ReportShown | None:
        """The report ``report_id``, if one is kept. Raises :class:`ReadFailed` when it can't be
        read."""
        ...

    async def delete_report(self, report_id: int) -> bool:
        """Delete the report ``report_id``; returns whether one was kept. Raises
        :class:`StoreFailed`, a :class:`StorageFailed` when the database failed, when it
        can't."""
        ...

    async def load_habitat(self) -> HabitatRecord | None:
        """The workspace's habitat record, if one is saved. Raises :class:`ReadFailed` when it
        can't be read."""
        ...

    async def save_habitat(self, record: HabitatRecord) -> None:
        """Save ``record`` as the workspace's habitat record, replacing the one saved; raises
        :class:`StoreFailed`, a :class:`StorageFailed` when the database failed, when it can't
        be saved, and refuses with :class:`StoreFailed`, writing nothing, a record whose
        ``workspace_id`` isn't this workspace's."""
        ...

    async def save_habitat_proof(self, proof: HabitatProof) -> int:
        """Store ``proof`` as the workspace's next habitat proof, numbered after the highest
        ever given, keeping only the newest :data:`PROOFS_KEPT`; returns its number. Raises
        :class:`StoreFailed`, a :class:`StorageFailed` when the database failed, when it can't
        be stored."""
        ...


class UsageLedger(Protocol):
    """Where each finished turn's usage is recorded, across the workspaces, and added up."""

    async def record(self, row: UsageRow) -> None:
        """Record ``row``; raises :class:`StoreFailed`, a :class:`StorageFailed` when the
        database failed, when it can't."""
        ...

    async def totals(self, today_start: datetime) -> UsageTotalsData:
        """The totals per workspace and in all: today's, of the rows at or after
        ``today_start``, and lifetime, of every row plus what sessions spent before turns were
        recorded, as :func:`usage_totals` adds them up. Raises :class:`ReadFailed` when they
        can't be read."""
        ...


class BatchStore(Protocol):
    """Where the server keeps its batches, by name, across restarts."""

    async def save_batch(self, batch: BatchSummary) -> None:
        """Keep ``batch``, in place of the batch of its name, if there is one, which keeps its
        place in the list; raises :class:`StorageFailed` when the database failed."""
        ...

    async def load_batch(self, name: str) -> BatchSummary | None:
        """The batch named ``name``, if there is one; raises :class:`ReadFailed` when it can't
        be read."""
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
    """Where the server keeps pairs of tasks, the versions of their contracts and the messages
    their sides send, across restarts; they belong to no single workspace. Each read raises
    :class:`ReadFailed` when it can't be read, and each write :class:`StorageFailed` when the
    database failed."""

    async def save_pair(self, pair: TaskPair) -> None:
        """Keep ``pair``, in place of the pair of its id, if there is one."""
        ...

    async def load_pair(self, pair_id: str) -> TaskPair | None:
        """The pair ``pair_id``, if there is one."""
        ...

    async def find_pairs_of_workspace(
        self, workspace_id: str, states: Collection[PairState]
    ) -> list[TaskPair]:
        """The pairs with a side in, or owned by, the workspace ``workspace_id``, in ``states``,
        in the order they were first kept."""
        ...

    async def find_versioned_pairs_of_workspace(self, workspace_id: str) -> list[VersionedPair]:
        """The pairs with a side in, or owned by, the workspace ``workspace_id``, each with the
        latest version of its contract, in the order they were first kept, in one read."""
        ...

    async def find_pair_of_task(self, task: TaskRef) -> TaskPair | None:
        """The pair ``task`` is a side of, if there is one."""
        ...

    async def save_contract(self, contract: Contract) -> None:
        """Keep ``contract``, in place of the same version of its contract, if there is one."""
        ...

    async def save_counted_contract(self, contract: Contract, pair: TaskPair) -> None:
        """Keep ``contract``, a new version, and ``pair``, the pair counting it, in place of the
        pair of its id, together: either both are kept or neither is."""
        ...

    async def load_contract(self, contract_id: str, version: int) -> Contract | None:
        """The ``version`` of the contract ``contract_id``, if there is one."""
        ...

    async def load_latest_contract(self, contract_id: str) -> Contract | None:
        """The latest version of the contract ``contract_id``, if there is one."""
        ...

    async def add_peer_message(self, message: PeerMessage) -> None:
        """Keep ``message``, unread, after those already sent."""
        ...

    async def add_counted_message(self, message: PeerMessage, pair: TaskPair) -> None:
        """Keep ``message``, unread, after those already sent, and ``pair``, the pair counting
        it, in place of the pair of its id, together: either both are kept or neither is."""
        ...

    async def list_unread_messages(self, task: TaskRef) -> list[PeerMessage]:
        """The messages to ``task`` it hasn't read, in the order they were sent."""
        ...

    async def count_unread_messages(self, task: TaskRef) -> int:
        """How many messages to ``task`` it hasn't read."""
        ...

    async def mark_messages_read(self, message_ids: list[str]) -> None:
        """Mark the messages ``message_ids`` read, skipping those not kept."""
        ...


class UpstreamFailed(Exception):
    """An external MCP server failed: it couldn't start or be reached, it crashed, a call to it
    timed out, or the connection to it dropped. The message says why, without the server's
    name."""


class CredentialsRefused(UpstreamFailed):
    """An external MCP server refused orbit's credentials, answering with HTTP ``status``, 401
    or 403."""

    def __init__(self, status: int) -> None:
        super().__init__(f"it refused orbit's credentials (HTTP {status})")
        self.status = status


class UpstreamSession(Protocol):
    """A connection to an external MCP server, open until closed."""

    async def list_tools(self) -> tuple[UpstreamTool, ...]:
        """The tools the server offers, every page of them, in its order. Raises
        :class:`UpstreamFailed` when the server fails."""
        ...

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Reply:
        """The server's answer to a call to its tool ``name`` with ``arguments``, an error if the
        tool says so. Raises :class:`UpstreamFailed` when the server fails."""
        ...

    async def close(self) -> None:
        """Close the connection, stopping the server if it was started for it."""
        ...


class McpConnector(Protocol):
    """Connects to external MCP servers."""

    async def open(
        self, server: McpServer, cwd: str, env: Mapping[str, str], headers: Mapping[str, str]
    ) -> UpstreamSession:
        """A connection to ``server``: started in the directory ``cwd``, made if it's missing,
        with ``env`` as its environment's own variables, if it has a command; sending
        ``headers`` with every request, if it has a URL. Raises :class:`UpstreamFailed` when it
        can't connect."""
        ...


class CredentialsUnreadable(Exception):
    """The credentials can't be read; the message says why."""


Credentials = Callable[[str], str | None]
"""The value of the variable named, for a server's environment or headers; ``None`` when it isn't
set.
Raises :class:`CredentialsUnreadable` when they can't be read."""


class CertificateError(Exception):
    """A certificate can't be made or its files written; the message says why and the fix."""


KeyType = Literal["ed25519", "p256"]
"""The kind of key a certificate is made for: Ed25519, or ECDSA on P-256 for a browser or load
balancer in front that needs it."""

ReadServerPort = Callable[[], int]
"""The port in the config's ``[server]``, that a bundle's remote connects to by default."""

ReadRevokedPort = Callable[[], Collection[str]]
"""The fingerprints of the client certificates the config's ``[server]`` revokes."""


class CertificateFiles[P](Protocol):
    """The certificates and keys orbit keeps, the CA's, the server's and each client's, and
    what issues them, each certificate issued with its key as a ``P``. Every method raises
    :class:`CertificateError` when a certificate can't be made, read, set aside or written."""

    @property
    def path(self) -> Path:
        """The directory the files are in."""
        ...

    @property
    def ca(self) -> Path:
        """Where the CA's certificate is."""
        ...

    @property
    def ca_key(self) -> Path:
        """Where the CA's key is."""
        ...

    @property
    def server(self) -> Path:
        """Where the server's certificate is."""
        ...

    @property
    def server_key(self) -> Path:
        """Where the server's key is."""
        ...

    def client(self, name: str) -> Path:
        """Where the certificate of the client ``name`` is; raises if ``name`` isn't a safe
        file name."""
        ...

    def client_key(self, name: str) -> Path:
        """Where the key of the client ``name`` is; raises if ``name`` isn't a safe file
        name."""
        ...

    def has_file(self, path: Path) -> bool:
        """Whether there's a file at ``path``."""
        ...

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
        """The certificates there are, not those set aside: the CA's, the server's and each
        client's by name."""
        ...

    def make_ca(self, hostname: str, key_type: KeyType) -> P:
        """A new CA of the machine ``hostname``, with a ``key_type`` key."""
        ...

    def issuer(self, key: Path | None) -> P:
        """The CA there is, with its key read from ``key`` (default: :attr:`ca_key`); raises
        if either is missing or the key isn't the CA's."""
        ...

    def issue_server(self, issuer: P, names: Sequence[str], key_type: KeyType, days: int) -> P:
        """A new server certificate for ``names`` that ``issuer`` signs, with a ``key_type``
        key, valid for ``days``; raises if a name is neither a hostname nor an IP address."""
        ...

    def issue_client(self, issuer: P, name: str, key_type: KeyType, days: int) -> P:
        """A new certificate for the client ``name`` that ``issuer`` signs, with a
        ``key_type`` key, valid for ``days``."""
        ...

    def fingerprint(self, issued: P) -> str:
        """The SHA-256 fingerprint of the certificate of ``issued``."""
        ...

    def set_aside(self, paths: Sequence[Path]) -> Path:
        """The new directory the files at ``paths`` are moved to."""
        ...

    def write_pair(self, certificate: Path, key: Path, issued: P) -> None:
        """Write the key of ``issued`` to ``key``, then its certificate to ``certificate``."""
        ...

    def write_client_bundle(self, path: Path, name: str, issuer: P, issued: P, url: str) -> None:
        """Write to ``path`` the bundle of the client ``name``: ``issued``, the certificate of
        ``issuer`` and a remote connecting to ``url`` with them."""
        ...
