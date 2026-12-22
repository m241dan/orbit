"""Fakes for running tasks through agents: a host and scripted agents stand in for MCP and the
CLI, and a step runner and workspace for verification."""

import asyncio
import functools
import itertools
import logging
import sys
from collections.abc import (
    AsyncIterator,
    Awaitable,
    Callable,
    Collection,
    Iterable,
    Mapping,
    Sequence,
)
from dataclasses import dataclass, fields
from datetime import UTC, datetime, timedelta
from typing import Any, cast, get_args
from weakref import WeakKeyDictionary

from orbit.agent.api import (
    Agents,
    ControlPlane,
    PlaneParts,
    Verification,
    VerificationStep,
    WorkspaceHost,
)
from orbit.agent.application.bootstrap_slices import BootstrapSlices
from orbit.agent.application.coder_slots import CoderSeat, CoderSlots
from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.container_memory import UNLIMITED
from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.gateway_link import GatewayLink
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.habitat_waits import HabitatWaits, WaitParts
from orbit.agent.application.handshake import Handshake, HostGreeting
from orbit.agent.application.lane_runner import LaneRunner, Lanes
from orbit.agent.application.lanes import OPEN_GATE, Background
from orbit.agent.application.log_writer import Failed, Overflow
from orbit.agent.application.memory_gate import MemoryGate, MemorySeat
from orbit.agent.application.merge_holds import MergeHolds
from orbit.agent.application.outbox import Outbox
from orbit.agent.application.page_fetching import PageFetching
from orbit.agent.application.planner import PlannerChat
from orbit.agent.application.planner_seat import SeatHooks
from orbit.agent.application.planner_trace import PlannerTracing
from orbit.agent.application.ports import (
    AgentLaunch,
    CallHandler,
    CoderTree,
    ContainerPlace,
    ContainerScan,
    EventLog,
    Fallback,
    HabitatRuntime,
    HostFailed,
    LockLeft,
    Merge,
    PageRefused,
    ProcessScanFailed,
    Publish,
    ReadFailed,
    Replay,
    Reply,
    Restore,
    SessionStore,
    SetAside,
    SetupRunners,
    StepRunner,
    StoredSession,
    StoreFailed,
    TokenCheck,
    ToolLister,
    ToolListing,
    TreeFailed,
    UsageSource,
    Workspace,
)
from orbit.agent.application.record_moves import MoveHooks, RecordMoves
from orbit.agent.application.review_count import ReviewCount
from orbit.agent.application.review_lane import ReviewHooks, ReviewLane
from orbit.agent.application.review_trace import ReviewTracing
from orbit.agent.application.role_copies import TreeCopies
from orbit.agent.application.run_mounts import RunMounts, RunPlace
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.schedules import ScheduleClock, Schedules
from orbit.agent.application.set_runs import SetRuns
from orbit.agent.application.storage_halt import HaltHooks, Retry, StorageHalt
from orbit.agent.application.switcher import SessionSwitcher
from orbit.agent.application.task_trace import TaskTracing
from orbit.agent.application.tasks import Tasks, unchanged
from orbit.agent.application.tool_proxy import McpProxying
from orbit.agent.application.triggers import TriggerEngine, TriggerHooks
from orbit.agent.application.turn_containers import TurnContainers
from orbit.agent.application.verifier import Verifier
from orbit.agent.application.work_commands import QueuedWork, WorkCommands
from orbit.agent.application.work_lane import Beside, WorkLane
from orbit.agent.application.work_turns import WorkParts, WorkTurns
from orbit.agent.application.workspace_host import UNREGISTERED_WORKSPACE, HostParts
from orbit.agent.domain.agent_task import Limits
from orbit.agent.domain.autopilot import EndedTurn
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.checks import ConfiguredChecks, Setup
from orbit.agent.domain.commits import Commit
from orbit.agent.domain.habitat_proofs import PROOFS_KEPT, HabitatProof
from orbit.agent.domain.habitat_settings import HabitatConfig
from orbit.agent.domain.habitats import ROOT_DOCKERFILES, HabitatRecord
from orbit.agent.domain.merge_holds import AnyHold
from orbit.agent.domain.ownership import WorkspaceOwner
from orbit.agent.domain.page_fetching import FetchedPage
from orbit.agent.domain.pairs import Contract
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.replay import (
    LogBounds,
    LogPage,
    PagedRole,
    find_paged_role,
    in_order,
    join_page,
    select_role_events,
    shown,
)
from orbit.agent.domain.reports import NewReport
from orbit.agent.domain.reviews import ReviewLimits, SuperReviewCount
from orbit.agent.domain.roles import Role, built_in_roles
from orbit.agent.domain.runtimes import (
    CLAUDE,
    KIRO,
    Capabilities,
    Failure,
    ModelAliases,
    RuntimeRules,
    starting_with,
)
from orbit.agent.domain.sessions import SessionRecord, Unreadable
from orbit.agent.domain.storage import StorageSettings
from orbit.agent.domain.storage_halt import FailedWrite
from orbit.agent.domain.stray_processes import ProcessIdentity
from orbit.agent.domain.task_rows import TaskRows
from orbit.agent.domain.tools import name_orbit_tools
from orbit.agent.domain.triggers import Trigger
from orbit.agent.domain.usage import UsageFetch, UsageUnavailable
from orbit.agent.domain.usage_limits import Outages, RuntimeStop, claude_failure
from orbit.agent.domain.usage_totals import UsageRow, UsageTotalsData, usage_totals
from orbit.agent.domain.verification import (
    MAX_FALLBACK_FIXES,
    CheckSet,
    StepFailed,
    StepOutcome,
    StepPassed,
)
from orbit.agent.external.built_in_roles import read_built_in_roles
from orbit.agent.external.built_in_triggers import read_built_in_triggers
from orbit.agent.external.claude_cli import orbit_tool_name
from orbit.agent.external.file_uploads import FileUploads
from orbit.agent.external.kiro_acp_runner import KiroAcpRunner
from orbit.agent.external.mcp_host import is_never_issued, list_every_tool
from orbit.agent.external.pypdf_reader import PypdfReader
from orbit.agent.external.runtimes import list_runtime_names
from orbit.agent.external.sqlite_log import ROLE_SCAN_ROWS
from orbit.execution import ignore_change
from orbit.protocol import (
    AGENT_FAILED,
    BUILT_IN_ROLE_NAMES,
    CODER,
    FINAL_STATUSES,
    LENS_REVIEWERS,
    PLANNER,
    PLANNER_LANE,
    PROTOCOL_VERSION,
    QUEUED_UNTIL_OWNED,
    REVIEWER,
    STORAGE_FAILED,
    SUPER_REVIEW,
    WORK_LANE,
    AddTask,
    AgentExited,
    AgentReply,
    AssistantMessage,
    Attach,
    BusyChanged,
    BusyLane,
    Catalog,
    Command,
    CommandAccepted,
    CommandEnvelope,
    CommandRefused,
    Effort,
    ErrorOccurred,
    Event,
    EventEnvelope,
    HabitatChanged,
    Hello,
    History,
    HistoryPage,
    Notice,
    ReasoningMessage,
    ReportShown,
    ReportSummary,
    ResumeStorage,
    RunTasks,
    SendMessage,
    Session,
    SessionStateChanged,
    SessionSummary,
    Settings,
    SettingsChanged,
    Snapshot,
    TaskChanged,
    TasksChanged,
    TaskSpec,
    TaskState,
    ToolCallStarted,
    TurnEndReason,
    TurnFinished,
    TurnStarted,
    Usage,
    UsageLimit,
    VerificationChanged,
    Welcome,
    WorkspaceLevel,
    encode,
    replace_task,
)
from orbit.protocol.attachments import AttachmentKind
from orbit.protocol.habitats import WorkRefusal
from orbit.tracing import NoTelemetry, Telemetry
from tests.habitat_fakes import FakeCheckouts, FakeIdentityStates
from tests.habitat_path import LOCAL_HABITATS, LOCAL_MIRROR, LOCAL_UPSTREAM, prove_habitat
from tests.local_runtime import LocalRuntime
from tests.loop_quiet import quiet_within
from tests.mcp_fakes import FakeConnector, FakeCredentials
from tests.waiting import eventually

Backend = WorkspaceHost | ControlPlane
"""A workspace host, driven through the control plane around it, or a control plane."""

ROLES = built_in_roles(
    read_built_in_roles(), {name: f"You are orbit's {name}." for name in BUILT_IN_ROLE_NAMES}
)
"""The built-in roles, with stand-in instructions."""


def with_orbit_tools(role: Role, tools: tuple[str, ...], **fields: object) -> Role:
    """``role`` granted the orbit ``tools`` in place of its own, keeping the rest of its tools
    table, with ``fields`` changed too."""
    table = role.tools.model_copy(update={"orbit": tools})
    return role.model_copy(update={**fields, "tools": table})


SURVEYOR = "surveyor"
"""A project's own role that surveys the code without being verified, as no shipped role does."""

SURVEYOR_ROLE = ROLES[CODER].model_copy(
    update={
        "instructions": "You survey this project's code.",
        "skills": (),
        "verify": False,
        "merge": False,
        "tools": ROLES[CODER].tools.model_copy(
            update={"orbit": ("get_task", "report_progress", "give_up"), "workspace": "read"}
        ),
    }
)
""":data:`SURVEYOR`'s role: it works in the worktree, in the work lane, without being verified or
merging."""


ONE_AT_A_TIME = ReviewLimits(slots=1)
"""The review limits with one slot, so the review lane runs its tasks one after another."""

SHIPPED_TRIGGERS = read_built_in_triggers()
"""The shipped triggers, their prompts their templates' text."""

LENS_TRIGGERS = tuple(
    name for name, trigger in SHIPPED_TRIGGERS.items() if trigger.role in LENS_REVIEWERS
)
"""The names of the shipped triggers that queue the lens reviewers, in order."""

REVIEW = "review"
"""The name of the trigger of a project's own single reviewer, in :data:`TRIGGERS`."""

REVIEW_TEMPLATE = (
    "{title}\n\n{missing}\n\nYou may make at most {cap} suggestions.\n\n{queued}\n\n"
    "{landed_since}\n\n{diff}"
)
"""The template of :data:`REVIEW`'s task: the commits to review, and the suggestions allowed."""

REVIEW_TRIGGER = Trigger(
    on="task_landed", role=REVIEWER, prompt=REVIEW_TEMPLATE, guards=("review-rounds",)
)
"""A project's own single reviewer's trigger: the ``reviewer`` queued on each landing that's
reviewed, filing tasks itself with ``suggest_task``."""

TRIGGERS = {
    REVIEW: REVIEW_TRIGGER,
    **{
        name: trigger.model_copy(update={"enabled": name not in LENS_TRIGGERS})
        for name, trigger in SHIPPED_TRIGGERS.items()
    },
}
"""The triggers of a project with a single reviewer of its own, as decision 8 of the lens
reviews' record allows: the shipped ones with the lens triggers disabled, and :data:`REVIEW`
first."""


def super_every(every: int) -> dict[str, Trigger]:
    """:data:`TRIGGERS`, the super review due every ``every`` of the user's commits."""
    shipped = TRIGGERS[SUPER_REVIEW]
    return {**TRIGGERS, SUPER_REVIEW: shipped.model_copy(update={"every": every})}


SCRIPTED_REVIEWERS = frozenset({REVIEWER})
"""The roles whose agents play the ``reviewers`` scripts of :class:`ScriptedLauncher`."""

URL = "http://127.0.0.1:8123/mcp"
"""Where :class:`FakeHost` serves: on a port of its own, as orbit's MCP host does, so a gateway
can relay to it."""

Call = Callable[..., Awaitable[Reply]]
Script = Callable[[Call], Awaitable[TurnEndReason]]


class FakeHost:
    def __init__(self) -> None:
        self.handler: CallHandler | None = None
        self.lister: ToolLister = list_every_tool
        self.is_issued: TokenCheck = is_never_issued
        self.starts = 0
        self.stops = 0

    async def start(
        self,
        handler: CallHandler,
        lister: ToolLister = list_every_tool,
        is_issued: TokenCheck = is_never_issued,
    ) -> str:
        self.starts += 1
        self.handler = handler
        self.lister = lister
        self.is_issued = is_issued
        return URL

    async def stop(self) -> None:
        self.stops += 1

    async def call(self, token: str, tool: str, **arguments: Any) -> Reply:
        assert self.handler is not None
        return await self.handler(token, tool, arguments)

    async def list_tools(self, token: str) -> ToolListing:
        """The tools the agent with ``token`` is listed."""
        return await self.lister(token)


class GatedHost(FakeHost):
    """A host whose start waits for ``gate`` to be set; ``entered`` is set once it's waiting."""

    def __init__(self) -> None:
        super().__init__()
        self.gate = asyncio.Event()
        self.entered = asyncio.Event()

    async def start(
        self,
        handler: CallHandler,
        lister: ToolLister = list_every_tool,
        is_issued: TokenCheck = is_never_issued,
    ) -> str:
        self.entered.set()
        await self.gate.wait()
        return await super().start(handler, lister, is_issued)


class FailingHost(FakeHost):
    """A host whose first ``failures`` starts fail, as uvicorn's might."""

    def __init__(self, failures: int = 1) -> None:
        super().__init__()
        self.failures = failures

    async def start(
        self,
        handler: CallHandler,
        lister: ToolLister = list_every_tool,
        is_issued: TokenCheck = is_never_issued,
    ) -> str:
        if self.failures:
            self.failures -= 1
            raise HostFailed("Orbit's MCP server failed to start.")
        return await super().start(handler, lister, is_issued)


UNBOUND = (
    "Orbit's MCP server couldn't listen on 192.0.2.1: [Errno 99] Cannot assign requested address"
)
"""Why :class:`UnboundHost` can't start."""


class UnboundHost(FakeHost):
    """A host that never starts, as one whose listen address isn't on the machine can't bind
    its sockets."""

    async def start(
        self,
        handler: CallHandler,
        lister: ToolLister = list_every_tool,
        is_issued: TokenCheck = is_never_issued,
    ) -> str:
        self.starts += 1
        raise HostFailed(UNBOUND)


EVERYTHING = Capabilities(
    resume=True,
    usage=True,
    max_turns=True,
    workspace_levels=frozenset(get_args(WorkspaceLevel)),
    web=True,
    effort=frozenset(get_args(Effort)),
    attachments=frozenset(get_args(AttachmentKind)),
)
"""What a runtime that can do everything orbit asks, at every level, can do."""

LIMITED_RUNTIME = "lite"
"""A runtime that can do little, as :data:`LIMITED` says."""

LIMITED = Capabilities(
    resume=False,
    usage=False,
    max_turns=False,
    workspace_levels=frozenset({"read"}),
    web=True,
    effort=frozenset(),
    attachments=frozenset({"text"}),
)
"""What :data:`LIMITED_RUNTIME` can do: run an agent at the workspace level ``read``, with web
access, reading attached text, and nothing more; it carries no conversation on, reports no usage
and takes no effort."""

KNOWN_CAPABILITIES = {CLAUDE: EVERYTHING, LIMITED_RUNTIME: LIMITED}
"""What Claude Code and :data:`LIMITED_RUNTIME` can do, by runtime."""

CLAUDE_MODELS = ModelAliases(
    CLAUDE,
    {"fable": "fable", "opus": "opus", "sonnet": "sonnet", "haiku": "haiku"},
    starting_with("claude-"),
)
"""The models Claude Code takes, as orbit ships its aliases."""

KIRO_MODELS = ModelAliases(
    KIRO,
    {"auto": "auto", "sonnet": "claude-sonnet-4.5", "haiku": "claude-haiku-4.5"},
    KiroAcpRunner.full_model_ids,
)
"""The models Kiro takes, as orbit ships its aliases."""

KNOWN_RULES = RuntimeRules(KNOWN_CAPABILITIES, {CLAUDE: CLAUDE_MODELS})
"""What Claude Code and :data:`LIMITED_RUNTIME` can do, and the models Claude Code takes, by
runtime."""


class ScriptedLauncher:
    """Each launch plays the next script as the agent, calling orbit through the host: of
    ``reviewers`` for the reviewer's agents, else of ``scripts``, the lens reviewers' included,
    per-commit and the super review's. It can do what ``capabilities`` say, everything at first,
    reports Orbit's tools by the ``orbit_tools`` names, Claude's at first, and tells the failure
    each error message in ``failures`` is, and any other as Claude Code's."""

    def __init__(self, host: FakeHost, *scripts: Script, reviewers: Sequence[Script] = ()) -> None:
        self.host = host
        self.capabilities = EVERYTHING
        self.orbit_tools = name_orbit_tools(orbit_tool_name)
        self.failures: dict[str, Failure] = {}
        self.scripts = list(scripts)
        self.reviewers = list(reviewers)
        self.launches: list[AgentLaunch] = []
        self.planner_turns: list[Script] = []  # Played by converse(), one per turn.
        self.planner_replies: list[str] = []  # What the planner says, a turn at a time.
        # The events each planner turn reports after what it says, a turn at a time; none once
        # out.
        self.planner_streams: list[tuple[Event, ...]] = []
        self.planner_usages: list[Usage] = []  # What planner turns cost; unmetered once out.
        # The error each planner turn ends in, one turn at a time, as the CLI reports it; none
        # once out.
        self.planner_errors: list[str] = []
        # What each planner turn does after its TurnFinished, a turn at a time.
        self.planner_afters: list[Callable[[], Awaitable[None]]] = []
        # The usage of each launch's turns, one launch at a time; one unmetered turn if none.
        self.usages: list[tuple[Usage, ...]] = []
        # The tools each launch's agent calls, by name, one launch at a time; none once out.
        self.tool_calls: list[tuple[str, ...]] = []
        # The events each launch's stream reports after its tool calls, one launch at a time;
        # none once out.
        self.streams: list[tuple[Event, ...]] = []
        # The error each launch's turn reports before it finishes, one launch at a time; none
        # once out, as the CLI reports one for a turn that ends in error.
        self.turn_errors: list[str] = []
        self.conversations: dict[str, str] = {}  # Agent id -> its conversation's id.
        self.resumed: list[str | None] = []  # The conversation each converse() carried on.

    async def run_agent(self, launch: AgentLaunch) -> AsyncIterator[Event]:
        self.launches.append(launch)
        agent = launch.agent
        reviewing = agent.role in SCRIPTED_REVIEWERS
        script = (self.reviewers if reviewing else self.scripts).pop(0)
        for event in self._opening(agent.id):
            yield event

        async def call(tool: str, **arguments: Any) -> Reply:
            return await self.host.call(agent.token, tool, **arguments)

        reason = await script(call)
        if self.turn_errors:
            yield ErrorOccurred(
                turn_id=agent.id, code=AGENT_FAILED, message=self.turn_errors.pop(0)
            )
        for usage in self.usages.pop(0) if self.usages else (None,):
            yield TurnFinished(turn_id=agent.id, reason=reason, agent_id=agent.id, usage=usage)

    def _opening(self, agent_id: str) -> list[Event]:
        """What agent ``agent_id``'s turn starts with: its start, a message, and the next
        launch's tool calls, if any."""
        names = self.tool_calls.pop(0) if self.tool_calls else ()
        return [
            TurnStarted(turn_id=agent_id, agent_id=agent_id),
            AssistantMessage(turn_id=agent_id, text="on it", agent_id=agent_id),
            *(
                ToolCallStarted(
                    turn_id=agent_id,
                    agent_id=agent_id,
                    call_id=f"call-{n}",
                    name=name,
                    arguments={},
                )
                for n, name in enumerate(names)
            ),
            *(self.streams.pop(0) if self.streams else ()),
        ]

    def conversation(self, agent_id: str) -> str | None:
        return self.conversations.get(agent_id)

    def set_conversation(self, agent_id: str, handle: str | None) -> None:
        if handle is None:
            self.conversations.pop(agent_id, None)
        else:
            self.conversations[agent_id] = handle

    def failure(self, message: str) -> Failure | None:
        return self.failures.get(message, claude_failure(message))

    def build_home_files(self, launch: AgentLaunch) -> dict[str, str]:
        """The agent's settings, naming the URL it reaches orbit at, as a runtime's config
        does."""
        return {".fake/settings.json": f'{{"url": "{launch.url}"}}\n'}

    def _turn_opening(self, turn_id: str, agent_id: str) -> list[Event]:
        """What planner turn ``turn_id`` of agent ``agent_id`` starts with: its start, the next
        reply, if any, and the next turn's stream, if any."""
        replies = [self.planner_replies.pop(0)] if self.planner_replies else []
        return [
            TurnStarted(turn_id=turn_id, agent_id=agent_id),
            *(AssistantMessage(turn_id=turn_id, text=text, agent_id=agent_id) for text in replies),
            *(self.planner_streams.pop(0) if self.planner_streams else ()),
        ]

    async def converse(self, turn_id: str, launch: AgentLaunch) -> AsyncIterator[Event]:
        """A turn of the next planner script, which starts the conversation
        ``conversation-<agent id>`` unless it carries one on."""
        self.launches.append(launch)
        agent = launch.agent
        self.resumed.append(self.conversations.get(agent.id))
        for event in self._turn_opening(turn_id, agent.id):
            yield event

        async def call(tool: str, **arguments: Any) -> Reply:
            return await self.host.call(agent.token, tool, **arguments)

        reason = await self.planner_turns.pop(0)(call)
        self.conversations.setdefault(agent.id, f"conversation-{agent.id}")
        usage = self.planner_usages.pop(0) if self.planner_usages else None
        if self.planner_errors:
            message = self.planner_errors.pop(0)
            yield ErrorOccurred(
                turn_id=turn_id, agent_id=agent.id, code=AGENT_FAILED, message=message
            )
            reason = "error"
        yield TurnFinished(turn_id=turn_id, reason=reason, agent_id=agent.id, usage=usage)
        if self.planner_afters:
            await self.planner_afters.pop(0)()


def step_outcome(passed: bool, output: str) -> StepOutcome:
    """A step's run that ``passed`` or failed, printing ``output``."""
    return StepPassed(output) if passed else StepFailed(output)


class Steps:
    """A step runner whose step passes or fails by a script of results, or comes out as a
    scripted outcome, such as killed, recording runs."""

    def __init__(self, *results: bool | StepOutcome) -> None:
        self.results = list(results)
        self.runs: list[str] = []
        self.roots: list[str] = []
        self.gate: asyncio.Event | None = None

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.runs.append(step.name)
        self.roots.append(root)
        if self.gate is not None:
            await self.gate.wait()
        result = self.results.pop(0)
        if not isinstance(result, bool):
            return result
        return step_outcome(result, "all good" if result else "1 test failed")


START = datetime(2026, 10, 17, 14, 30, tzinfo=UTC)
"""When a :class:`Ticks` clock starts."""


class Ticks:
    """A clock that starts at :data:`START` and moves a minute on each time it's read."""

    def __init__(self) -> None:
        self.reads = 0

    def __call__(self) -> datetime:
        self.reads += 1
        return START + timedelta(minutes=self.reads - 1)


HALTED = "The session is halted."
"""Why :class:`FakeHalt` refuses a command while halted."""


class FakeHalt:
    """Records the store's failures it's told of, each as the write and the error's text; halted
    from the first, refusing commands with :data:`HALTED`."""

    def __init__(self) -> None:
        self.failures: list[tuple[FailedWrite, str]] = []

    @property
    def halted(self) -> bool:
        return bool(self.failures)

    def fail(self, write: FailedWrite, error: StoreFailed) -> None:
        self.failures.append((write, str(error)))

    def check(self) -> None:
        if self.failures:
            raise Refused(STORAGE_FAILED, HALTED)


class FakeLedger:
    """A usage ledger in memory: the ``rows`` recorded, oldest first; while ``failure`` is set,
    recording fails with it."""

    def __init__(self) -> None:
        self.rows: list[UsageRow] = []
        self.failure: str | None = None

    async def record(self, row: UsageRow) -> None:
        if self.failure is not None:
            raise StoreFailed(self.failure)
        self.rows.append(row)

    async def totals(self, today_start: datetime) -> UsageTotalsData:
        return usage_totals({}, {}, {})


class FakeFallback:
    """Fallback files kept in memory: each session's envelopes in ``files``, its file named by
    :meth:`path`; while ``broken``, nothing can be written. A file removed is gone from
    ``files``."""

    def __init__(self) -> None:
        self.files: dict[str, list[EventEnvelope]] = {}
        self.broken = False

    @staticmethod
    def path(session_id: str) -> str:
        return f"/state/fallback/w1-{session_id}.jsonl"

    async def write(self, session_id: str, envelopes: Sequence[EventEnvelope]) -> str | None:
        if self.broken:
            return None
        await asyncio.sleep(0)  # Writing takes a while.
        self.files.setdefault(session_id, []).extend(envelopes)
        return self.path(session_id)

    async def remove(self, session_id: str) -> None:
        self.files.pop(session_id, None)


def ignore_failure(error: StoreFailed) -> None:
    """Tell no one of ``error``."""


def catch_overflow(fallback: Fallback | None = None, failed: Failed = ignore_failure) -> Overflow:
    """Where a test's log writer sends what the log can't take: ``fallback``, or fallback
    files of its own kept in memory, telling ``failed`` of the append that failed, no one
    unless given."""
    return Overflow(FakeFallback() if fallback is None else fallback, failed)


WHOLE = StorageSettings(tool_output_kb=0, session_log_mb=0)
"""Storage settings that cut nothing and trim nothing."""


def outbox_for(
    open_session: Callable[[], str], log: EventLog, storage: StorageSettings = WHOLE
) -> Outbox:
    """An outbox stamping its events with the session ``open_session`` gives and writing them
    to ``log`` as ``storage`` says, whole unless given, what the log can't take going where
    :func:`catch_overflow` says."""
    return Outbox(open_session, log, storage, catch_overflow())


class FakeStore:
    """Saved sessions kept in memory, holding the super review ``count``, at first ``count``
    commits since a super review of no commit.

    ``failure``, while set, is the error every session save raises, ``count_failure`` the error
    every count save raises, and ``count_load_failure`` the error reading the count raises;
    ``count_yields`` lists how many times each count save in turn yields before it's written
    (none once it runs out). ``free`` says whether the lock can be taken, and ``lock_failure``,
    if set, is the error taking it raises. Sessions in ``elsewhere`` are locked by another
    orbit, those in ``broken`` are unreadable for the reason given, and ``delete_failure``, if
    set, is the error deleting one raises, ``lock_left`` the error raised once one is deleted but
    its lock isn't, and ``release_failure`` the error letting go of a
    lock raises, and ``load_failure``, if set, the reason every session loaded is unreadable,
    as a database error makes it, and ``list_failure`` the error listing them raises.
    ``on_acquire``, if set, is awaited as a lock is taken, ``on_release`` as a lock is let go
    of, ``on_delete`` as a session is deleted, ``on_list`` once the sessions are listed but
    before they're returned, and ``on_recent`` with a session's id as its recent events are
    read.

    The events appended are ``logged``, each append's in ``appends``, with ``seq`` the highest
    logged before or deleted since; ``append_failure``, while set, is the error every append
    raises. Each trim asked for is in ``trims``, as the session's id, the limit and the target,
    but no event is trimmed: tests of trimming itself use the real store. The sessions in
    ``trimmed_logs`` count as trimmed. The log's size is that of the events logged, as encoded.
    Each session whose events were forgotten is in ``forgotten``, and ``forgotten_seq`` is the
    highest ``seq`` forgotten or deleted with a session, counted as another session's in the
    bounds; ``forget_failure``, while set, is the error forgetting raises. Each ``seq`` reserved
    is in ``reservations``, counted in the mark as the port says; ``reserve_failure``, while
    set, is the error reserving raises.
    ``after_failure`` and ``bounds_failure``, while set, are the errors reading the events after
    a ``seq`` and the bounds raise, as :class:`ReadFailed`.

    The record moves kept are ``moves``; ``moves_failure``, while set, is the error saving them
    raises, and ``moves_load_failure`` the error reading them raises, as :class:`ReadFailed`.
    The reports kept are ``reports_kept``, by id, and the highest id ever given
    ``last_report_id``; the habitat record kept is ``habitat_kept``, refused unless it's the
    workspace ``workspace_id``'s, ``habitat_failure``, while set, being the error saving it
    raises, and the newest :data:`PROOFS_KEPT` habitat proofs stored
    ``proofs_kept``, in order, and the highest proof number ever given ``last_proof_id``. The
    merge holds kept are ``holds``, each save in ``holds_saved``;
    ``holds_failure``, while set, is the error saving them raises, and ``holds_load_failure``
    the error reading them raises, as :class:`ReadFailed`. The schedules' last-fired times kept
    are ``fired``, each save in ``fired_saved``; ``fired_failure``, while set, is the error
    saving them raises, and ``fired_load_failure`` the error reading them raises, as
    :class:`ReadFailed`.
    """

    def __init__(self, count: int = 0, workspace_id: str = "w1") -> None:
        self.workspace_id = workspace_id  # The workspace this fake stands for.
        self.saved: list[SessionRecord] = []
        self.locked: set[str] = set()
        self.released: list[str] = []
        self.count = SuperReviewCount(count)
        self.counts: list[SuperReviewCount] = []  # Each count saved.
        self.failure: str | None = None
        self.count_failure: str | None = None
        self.count_load_failure: str | None = None
        self.count_yields: list[int] = []
        self.free = True
        self.lock_failure: str | None = None
        self.elsewhere: set[str] = set()
        self.broken: dict[str, str] = {}
        self.deleted: list[str] = []
        # The task rows each save said had changed, none for a save of every task.
        self.changes: list[TaskRows | None] = []
        self.delete_failure: str | None = None
        self.lock_left: str | None = None
        self.release_failure: str | None = None
        self.load_failure: str | None = None
        self.list_failure: BaseException | None = None
        self.on_acquire: Callable[[], Awaitable[None]] | None = None
        self.on_release: Callable[[], Awaitable[None]] | None = None
        self.on_delete: Callable[[], Awaitable[None]] | None = None
        self.on_list: Callable[[], Awaitable[None]] | None = None
        self.on_recent: Callable[[str], Awaitable[None]] | None = None
        self.seq = 0
        self.logged: list[EventEnvelope] = []
        self.appends: list[tuple[str, list[EventEnvelope]]] = []
        self.append_failure: str | None = None
        self.trims: list[tuple[str, int, int]] = []
        self.trimmed_logs: set[str] = set()
        self.forgotten: list[str] = []
        self.forgotten_seq = 0
        self.forget_failure: str | None = None
        self.reservations: list[int] = []
        self.reserve_failure: str | None = None
        self.after_failure: str | None = None
        self.bounds_failure: str | None = None
        self.moves: dict[str, str] = {}
        self.moves_failure: str | None = None
        self.moves_load_failure: str | None = None
        self.holds: tuple[AnyHold, ...] = ()
        self.holds_saved: list[tuple[AnyHold, ...]] = []  # Each save of the holds.
        self.holds_failure: str | None = None
        self.holds_load_failure: str | None = None
        self.reports_kept: dict[int, NewReport] = {}
        self.last_report_id = 0
        self.habitat_kept: HabitatRecord | None = None
        self.habitat_failure: str | None = None
        self.proofs_kept: list[HabitatProof] = []
        self.last_proof_id = 0
        self.fired: dict[str, datetime] = {}
        self.fired_saved: list[dict[str, datetime]] = []  # Each save of the last-fired times.
        self.fired_failure: str | None = None
        self.fired_load_failure: str | None = None

    @property
    def last(self) -> SessionRecord:
        return self.saved[-1]

    async def save(self, record: SessionRecord, changed: TaskRows | None = None) -> None:
        if self.failure is not None:
            raise StoreFailed(self.failure)
        await asyncio.sleep(0)  # Saving takes a while, as writing a file does.
        self.saved.append(record)
        self.changes.append(changed)

    async def load(self, session_id: str) -> SessionRecord | Unreadable:
        if self.load_failure is not None:
            return Unreadable(self.load_failure)
        if session_id in self.broken:
            return Unreadable(self.broken[session_id])
        found = [r for r in self.saved if r.id == session_id]
        return found[-1] if found else Unreadable("it doesn't exist")

    async def sessions(self) -> list[StoredSession]:
        if self.list_failure is not None:
            raise self.list_failure
        latest: dict[str, SessionRecord | Unreadable] = {r.id: r for r in self.saved}
        latest |= {i: Unreadable(reason) for i, reason in self.broken.items()}
        listed = [StoredSession(i, r, i in self.elsewhere) for i, r in sorted(latest.items())]
        if self.on_list is not None:
            await self.on_list()
        return listed

    async def delete(self, session_id: str) -> None:
        if self.on_delete is not None:
            await self.on_delete()
        if self.delete_failure is not None:
            raise StoreFailed(self.delete_failure)
        self.deleted.append(session_id)
        self.saved = [r for r in self.saved if r.id != session_id]
        self._forget_log(session_id)
        if self.lock_left is not None:
            raise LockLeft(self.lock_left)
        self.locked.discard(session_id)

    async def acquire(self, session_id: str) -> bool:
        if self.on_acquire is not None:
            await self.on_acquire()
        if self.lock_failure is not None:
            raise StoreFailed(self.lock_failure)
        if session_id in self.elsewhere:
            return False
        if self.free:
            self.locked.add(session_id)
        return self.free

    async def release(self, session_id: str) -> None:
        if self.on_release is not None:
            await self.on_release()
        if self.release_failure is not None:
            raise StoreFailed(self.release_failure)
        self.released.append(session_id)
        self.locked.discard(session_id)

    def max_seq(self) -> int:
        return max([self.seq, *(envelope.seq for envelope in self.logged), *self.reservations])

    async def latest_seq(self) -> int:
        await asyncio.sleep(0)  # Reading takes a while.
        return self.max_seq()

    async def reserve(self, seq: int) -> None:
        if self.reserve_failure is not None:
            raise StoreFailed(self.reserve_failure)
        await asyncio.sleep(0)  # Writing takes a while.
        self.reservations.append(seq)

    async def append(self, session_id: str, envelopes: Sequence[EventEnvelope]) -> int:
        if self.append_failure is not None:
            raise StoreFailed(self.append_failure)
        await asyncio.sleep(0)  # Writing takes a while.
        self.appends.append((session_id, list(envelopes)))
        stored = {envelope.seq for envelope in self.logged}
        added = [envelope for envelope in envelopes if envelope.seq not in stored]
        self.logged += added
        return len(added)

    async def recent(self, session_id: str, limit: int) -> list[EventEnvelope]:
        if self.on_recent is not None:
            await self.on_recent(session_id)
        logged = await self._read_logged()
        return shown([envelope for envelope in logged if envelope.session == session_id])[-limit:]

    async def before(
        self, session_id: str, before_seq: int, limit: int, role: PagedRole | None = None
    ) -> LogPage:
        logged = [e for e in await self._read_logged() if e.session == session_id]
        scanned, resume = self._scan(logged, before_seq, role)
        return join_page(LogPage((), resume), self._of_role(scanned, role), before_seq, limit)

    @staticmethod
    def _scan(
        logged: list[EventEnvelope], before_seq: int, role: PagedRole | None
    ) -> tuple[list[EventEnvelope], int | None]:
        """The events of a session's ``logged`` before ``before_seq`` a page reads, oldest first,
        and where the next read resumes when the page stops short of the rest: a role's page
        reads no more of the log than the SQLite store's does, and none before its first."""
        before = in_order([e for e in logged if e.seq < before_seq])
        if role is None:
            return before, None
        if role.first_seq is None or role.first_seq >= before_seq:
            return [], None
        return FakeStore._scan_stretch(before, role.first_seq)

    @staticmethod
    def _scan_stretch(
        before: list[EventEnvelope], first_seq: int
    ) -> tuple[list[EventEnvelope], int | None]:
        """The last stretch of the events ``before`` a role's page reads, and where the next
        read resumes when the stretch is full and stops short of the role's ``first_seq``."""
        scanned = before[-ROLE_SCAN_ROWS:]
        unread = len(scanned) == ROLE_SCAN_ROWS and scanned[0].seq > first_seq
        return scanned, scanned[0].seq if unread else None

    async def read_role(self, session_id: str, role: str) -> PagedRole:
        logged = await self._read_logged()
        return find_paged_role([e for e in logged if e.session == session_id], role)

    @staticmethod
    def _of_role(logged: list[EventEnvelope], role: PagedRole | None) -> list[EventEnvelope]:
        """Those of a session's events ``logged`` that are the ``role``'s, or all of them when
        it's ``None``."""
        if role is None:
            return logged
        return select_role_events(logged, role.name, role.agent_ids)

    async def after(self, session_id: str, after_seq: int) -> list[EventEnvelope]:
        self._fail(self.after_failure)
        logged = await self._read_logged()
        return [e for e in logged if e.session == session_id and e.seq > after_seq]

    async def bounds(self, session_id: str, since: int) -> LogBounds:
        self._fail(self.bounds_failure)
        logged = await self._read_logged()
        own = [e.seq for e in logged if e.session == session_id]
        others = {e.seq for e in logged} - set(own)
        return LogBounds(
            first_seq=min(own, default=None),
            others_seq=max([self.forgotten_seq, *others]),
            own_seq=max((seq for seq in own if seq <= since), default=None),
        )

    async def _read(self, failure: str | None) -> None:
        """Take a while to read, as a database does, or raise ``failure`` if it's set."""
        self._fail(failure)
        await asyncio.sleep(0)

    @staticmethod
    def _fail(failure: str | None) -> None:
        """Raise ``failure`` as a failed read, if it's set."""
        if failure is not None:
            raise ReadFailed(failure)

    async def _read_logged(self) -> list[EventEnvelope]:
        """The events logged, after a while, as a database takes: the one source every log read
        computes from, so a subclass can change where they come from."""
        await asyncio.sleep(0)
        return list(self.logged)

    async def trim(self, session_id: str, limit: int, target: int) -> None:
        self.trims.append((session_id, limit, target))

    async def trimmed(self, session_id: str) -> bool:
        return session_id in self.trimmed_logs

    def log_size(self) -> int:
        return sum(len(encode(envelope).encode()) for envelope in self.logged)

    async def forget(self, session_id: str) -> None:
        if self.forget_failure is not None:
            raise StoreFailed(self.forget_failure)
        self.forgotten.append(session_id)
        self._forget_log(session_id)

    def _forget_log(self, session_id: str) -> None:
        """Drop the session ``session_id``'s events, raising ``forgotten_seq`` and ``seq`` to the
        highest dropped, so neither the bounds nor the mark lose it."""
        dropped = [envelope.seq for envelope in self.logged if envelope.session == session_id]
        self.forgotten_seq = max([self.forgotten_seq, *dropped])
        self.seq = max([self.seq, *dropped])
        self.logged = [envelope for envelope in self.logged if envelope.session != session_id]

    async def review_count(self) -> SuperReviewCount:
        if self.count_load_failure is not None:
            raise StoreFailed(self.count_load_failure)
        return self.count

    async def save_review_count(self, count: SuperReviewCount) -> None:
        if self.count_failure is not None:
            raise StoreFailed(self.count_failure)
        for _ in range(self.count_yields.pop(0) if self.count_yields else 0):
            await asyncio.sleep(0)  # Saving takes a while, as writing a file does.
        self.count = count
        self.counts.append(count)

    async def fired_times(self) -> dict[str, datetime]:
        await self._read(self.fired_load_failure)
        return dict(self.fired)

    async def save_fired_times(self, fired: Mapping[str, datetime]) -> None:
        if self.fired_failure is not None:
            raise StoreFailed(self.fired_failure)
        await asyncio.sleep(0)  # Saving takes a while, as writing a file does.
        self.fired = dict(fired)
        self.fired_saved.append(self.fired)

    async def merge_holds(self) -> tuple[AnyHold, ...]:
        await self._read(self.holds_load_failure)
        return self.holds

    async def save_merge_holds(self, holds: Sequence[AnyHold]) -> None:
        if self.holds_failure is not None:
            raise StoreFailed(self.holds_failure)
        await asyncio.sleep(0)  # Saving takes a while, as writing a file does.
        self.holds = tuple(holds)
        self.holds_saved.append(self.holds)

    async def record_moves(self) -> dict[str, str]:
        await self._read(self.moves_load_failure)
        return dict(self.moves)

    async def save_record_moves(self, moves: Mapping[str, str]) -> None:
        if self.moves_failure is not None:
            raise StoreFailed(self.moves_failure)
        await asyncio.sleep(0)  # Saving takes a while, as writing a file does.
        self.moves |= moves

    async def save_report(self, report: NewReport) -> int:
        await asyncio.sleep(0)  # Saving takes a while, as writing a file does.
        self.last_report_id += 1
        report_id = self.last_report_id
        self.reports_kept[report_id] = report
        return report_id

    async def reports(self) -> list[ReportSummary]:
        await self._read(None)
        return [
            ReportSummary(id=report_id, title=kept.title, author=kept.author, time=kept.at)
            for report_id, kept in sorted(self.reports_kept.items(), reverse=True)
        ]

    async def report(self, report_id: int) -> ReportShown | None:
        await self._read(None)
        kept = self.reports_kept.get(report_id)
        if kept is None:
            return None
        return ReportShown(
            id=report_id, title=kept.title, body=kept.body, author=kept.author, time=kept.at
        )

    async def delete_report(self, report_id: int) -> bool:
        await asyncio.sleep(0)  # Deleting takes a while, as writing a file does.
        return self.reports_kept.pop(report_id, None) is not None

    async def load_habitat(self) -> HabitatRecord | None:
        await self._read(None)
        return self.habitat_kept

    async def save_habitat(self, record: HabitatRecord) -> None:
        await asyncio.sleep(0)  # Saving takes a while, as writing a file does.
        if self.habitat_failure is not None:
            raise StoreFailed(self.habitat_failure)
        if record.workspace_id != self.workspace_id:
            raise StoreFailed(
                f"Won't save the habitat of the workspace {record.workspace_id} as the"
                f" workspace {self.workspace_id}'s"
            )
        self.habitat_kept = record

    async def save_habitat_proof(self, proof: HabitatProof) -> int:
        await asyncio.sleep(0)  # Storing takes a while, as writing a file does.
        self.last_proof_id += 1
        self.proofs_kept = [*self.proofs_kept, proof][-PROOFS_KEPT:]
        return self.last_proof_id


STEP = VerificationStep(name="Unit tests", command=("pytest",))


def python_step(code: str, name: str = "check") -> VerificationStep:
    """A step named ``name`` that runs Python ``code``."""
    return VerificationStep(name=name, command=(sys.executable, "-c", code))


class FakeWorkspace:
    """Reports ``states`` in turn as the working tree's state."""

    def __init__(self, *states: object) -> None:
        self.states = list(states)

    async def __call__(self, root: str) -> object:
        return self.states.pop(0)


def _commit_number(commit: str) -> int:
    """How many commits a fake tree's ``commit`` is after its base: ``c3`` is 3, the base 0."""
    return int(commit.removeprefix("c")) if commit.startswith("c") else 0


class FakeTree:
    """A coder tree that records what it's asked to do and merges as scripted."""

    path = "/work/coder"
    branch = "orbit/coder"
    base = "base"  # The base branch's commit, apart from the tree's own heads.

    def __init__(
        self,
        *merges: Merge,
        leftovers: tuple[str, ...] = (),
        broken: str = "",
        empty: bool = False,
        changes: tuple[str, ...] = (),
    ) -> None:
        self.empty = empty  # Tasks change nothing, so there's nothing to commit.
        self.agent_commits = 0  # Commits agents made themselves.
        self.untracked_sets: list[frozenset[str]] = []  # Scripted answers to untracked().
        self.ignored: list[set[str]] = []
        self.merges = list(merges)
        self.notes = list(leftovers)
        self.broken = broken
        self.prepared: list[bool] = []
        self.holding = True  # Whether the tree has changes, as has_changes() says.
        self.commits: list[str] = []
        self.snapshots: list[str] = []
        self.dropped: list[str] = []
        self.copied: list[str] = []  # The commits copies were made of.
        self.copies_dropped: list[str] = []
        self.copies_left: list[str] = []  # What copies() says: those it didn't make.
        self.setups: list[Setup | None] = []  # Each setup it was told to use, in order.
        self.setup: Setup | None = None
        self.setup_runners: SetupRunners | None = None  # How it was told to run setups.
        self.failures: dict[str, Exception] = {}  # Method name -> what its next call raises.
        self.since: dict[str, list[str]] = {}  # Commit -> the subjects landed after it.
        # The (start, end) pairs landed_since() was asked for; no end is the base's head.
        self.asked_since: list[tuple[str, str | None]] = []
        self.changed: dict[str, list[str]] = {}  # Commit -> the files changed after it.
        self.changes = list(changes)  # The files changed after a commit changed doesn't name.
        self.asked_changed: list[tuple[str, str]] = []  # Those changed_files() was asked for.
        self.asked_shown: list[tuple[str, ...]] = []  # The commits show() was asked for.
        # Commit -> the files tracked at it; a commit it doesn't name tracks what the base does,
        # as a commit that adds or removes no file would.
        self.tracked: dict[str, list[str]] = {}
        # The commit and paths of each call to find_tracked(), in order.
        self.asked_found: list[tuple[str, frozenset[str]]] = []
        self.files: dict[tuple[str, str], str] = {}  # (Commit, path) -> its text there.
        # The commit and paths of each call to read_files(), in order.
        self.asked_read: list[tuple[str, tuple[str, ...]]] = []
        self.landed: list[tuple[str, str]] = []  # The (checkout, commit) of each land().
        self.set_asides: list[tuple[str, str]] = []  # The (start, end) of each set_aside().
        self.replayed_aside: list[tuple[str, str]] = []  # The (start, end) of each replay_aside().
        self.replays: list[Replay] = []  # Scripted answers to replay_aside(); replayed if none.
        self.restored_aside: list[tuple[str, str]] = []  # The (start, end) of each restore_aside().
        self.restores: list[Restore] = []  # Scripted answers to restore_aside(); replayed if none.

    async def prepare(self, keep: bool) -> str:
        self.prepared.append(keep)
        self._fail("prepare")
        if self.broken:
            raise TreeFailed(self.broken)
        return self.path

    async def commit(self, message: str) -> bool:
        if self.empty:
            return False
        self.commits.append(message)
        return True

    async def integrate(self) -> Merge:
        return self.merges.pop(0) if self.merges else Merge("merged")

    async def land(self, path: str, commit: str) -> Merge:
        self.landed.append((path, commit))
        return self.merges.pop(0) if self.merges else Merge("merged")

    async def has_changes(self) -> bool:
        return self.holding

    async def head(self) -> str:
        if not self.prepared:  # Like git in a worktree that doesn't exist yet.
            raise TreeFailed("git rev-parse failed: the coder's tree doesn't exist")
        return f"c{len(self.commits) + self.agent_commits}"

    async def base_commit(self) -> str:
        self._fail("base_commit")
        return self.base

    async def show(self, commits: Sequence[str]) -> str:
        self.asked_shown.append(tuple(commits))
        self._fail("show")
        return "\n".join(f"diff of {commit}" for commit in commits)

    async def messages(self, commits: Sequence[str]) -> list[str]:
        self._fail("messages")
        return [self._message(commit) for commit in commits]

    def _message(self, commit: str) -> str:
        """The message of ``commit``: that the tree committed as it, or one made up for a commit
        an agent made itself."""
        number = _commit_number(commit)
        return (
            self.commits[number - 1] if 0 < number <= len(self.commits) else f"Message of {commit}"
        )

    async def landed_since(self, commit: str, until: str | None = None) -> list[str]:
        self.asked_since.append((commit, until))
        self._fail("landed_since")
        return self.since.get(commit, [])

    async def changed_files(self, start: str, end: str) -> list[str]:
        self.asked_changed.append((start, end))
        self._fail("changed_files")
        return self.changed.get(start, self.changes)

    def move(self, start: str, old: str, new: str) -> None:
        """Have the commits after ``start`` move ``old`` to ``new``: as git lists them, that
        changed both paths."""
        self.changed[start] = [*self.changed.get(start, []), old, new]

    async def list_commits(self, start: str, end: str) -> list[Commit]:
        self._fail("list_commits")
        ids = [f"c{n}" for n in range(_commit_number(start) + 1, _commit_number(end) + 1)]
        return [Commit(commit_id, f"Subject of {commit_id}") for commit_id in ids]

    async def set_aside(self, start: str, end: str) -> SetAside:
        self.set_asides.append((start, end))
        self._fail("set_aside")
        return SetAside(f"refs/orbit/set-aside/{await self.head()}", "replayed")

    async def replay_aside(self, start: str, end: str) -> Replay:
        self.replayed_aside.append((start, end))
        self._fail("bring_back")
        return self.replays.pop(0) if self.replays else "replayed"

    async def restore_aside(self, start: str, end: str) -> Restore:
        self.restored_aside.append((start, end))
        self._fail("restore_aside")
        return self.restores.pop(0) if self.restores else "replayed"

    async def tracked_files(self, commit: str) -> list[str]:
        self._fail("tracked_files")
        return self.tracked.get(commit, self.tracked.get(self.base, []))

    async def find_tracked(self, commit: str, paths: Collection[str]) -> frozenset[str]:
        self.asked_found.append((commit, frozenset(paths)))
        self._fail("find_tracked")
        # Through tracked_files, so a fake tracking files its own way answers alike.
        return frozenset(paths) & frozenset(await self.tracked_files(commit))

    async def read_blob_ids(self, commit: str) -> dict[str, str]:
        self._fail("read_blob_ids")
        tracked = self.tracked.get(commit, self.tracked.get(self.base, []))
        return {path: f"blob:{commit}:{path}" for path in tracked}

    async def read_files(self, commit: str, paths: Sequence[str]) -> dict[str, str]:
        self.asked_read.append((commit, tuple(paths)))
        self._fail("read_files")
        missing = [path for path in paths if (commit, path) not in self.files]
        if missing:  # As git can't read a file it doesn't track.
            raise TreeFailed(f"git cat-file failed to read {commit}:{missing[0]}: missing")
        return {path: self.files[commit, path].strip() for path in paths}

    async def snapshot(self, commit: str) -> str:
        self._fail("snapshot")
        self.snapshots.append(commit)
        return f"/work/review-{commit}"

    async def drop(self, path: str) -> None:
        self.dropped.append(path)
        self._fail("drop")

    async def copy(self, commit: str) -> str:
        self.copied.append(commit)
        return f"/work/copy-{len(self.copied)}"

    async def drop_copy(self, path: str) -> None:
        self.copies_dropped.append(path)

    async def copies(self) -> list[str]:
        return self.copies_left

    async def untracked(self) -> frozenset[str]:
        return self.untracked_sets.pop(0) if self.untracked_sets else frozenset()

    async def ignore(self, paths: Collection[str]) -> None:
        self.ignored.append(set(paths))

    async def leftovers(self) -> list[str]:
        self._fail("leftovers")
        return self.notes

    def use_setup(self, setup: Setup | None) -> None:
        self.setups.append(setup)
        self.setup = setup

    def use_setup_runners(self, runners: SetupRunners) -> None:
        self.setup_runners = runners

    def _fail(self, method: str) -> None:
        """Raise the failure scripted for ``method``, if any; it fails once."""
        failure = self.failures.pop(method, None)
        if failure is not None:
            raise failure


class FakeCopies:
    """Copies an earlier orbit ``left``, that record which were removed; :attr:`left` are those
    still there, and each of :attr:`failures`, by method name, is raised by that method's next
    call."""

    def __init__(self, *left: str) -> None:
        self.removed: list[str] = []
        self.left = list(left)
        self.failures: dict[str, TreeFailed] = {}

    async def remove(self, path: str) -> None:
        self._fail("remove")
        self.removed.append(path)
        if path in self.left:
            self.left.remove(path)

    async def leftovers(self) -> list[str]:
        self._fail("leftovers")
        return list(self.left)

    def _fail(self, method: str) -> None:
        failure = self.failures.pop(method, None)
        if failure is not None:
            raise failure


@dataclass(frozen=True)
class Checking:
    """The ``task_checks`` a config sets, which the agents hold, and the ``verification`` that
    runs them, as a test hands them to :func:`session_for` together."""

    task_checks: tuple[VerificationStep, ...]
    verification: Verification


def checking(
    task_checks: tuple[VerificationStep, ...],
    run_step: StepRunner,
    workspace: Workspace | None = None,
    fallback_fixes: int = MAX_FALLBACK_FIXES,
) -> Checking:
    """The ``task_checks``, run through ``run_step``, telling changes by ``workspace`` and
    queuing ``fallback_fixes`` fixes for each step."""
    return Checking(task_checks, Verification(run_step, workspace, fallback_fixes))


def verified(
    steps: Steps, workspace: FakeWorkspace | None = None, fallback_fixes: int = 3
) -> Checking:
    return checking((STEP,), steps, workspace, fallback_fixes)


LOCK_RETRY = timedelta(milliseconds=10)
"""How often a test's read-only session tries the repository's lock."""

LOCK_DECLINED_RETRY = timedelta(minutes=1)
"""How long a test's read-only session holds off offering a repository it was declined: longer
than any test runs."""


def agents_for(
    *scripts: Script,
    reviewers: Sequence[Script] = (),
    host: FakeHost | None = None,
    tokens: str = "token",
    **options: Any,
) -> tuple[Agents, ScriptedLauncher]:
    """Agents whose tasks run through agents playing ``scripts`` and whose reviews run through
    agents playing ``reviewers``, one per launch, with the launcher that plays them. They reach
    orbit through ``host``, or a new :class:`FakeHost`, with the tokens ``<tokens>-1``,
    ``<tokens>-2`` and so on.

    ``options`` go to :class:`Agents`, such as ``limits``, ``tree``, ``roles`` (:data:`ROLES`
    unless given) or ``checks``, else built as :func:`checks_for` says from the ``task_checks``,
    ``sets`` and ``triggers`` among them; the workspace's ``root`` is ``.`` unless given, and
    agents have ``exit_grace``, half a second unless given, to exit; the files messages carry
    are stored in ``root`` and their PDFs read with pypdf, unless ``uploads`` and ``pdfs`` are
    given; the notes name the runtimes orbit knows as orbit does, and any other by its name.
    The launcher runs the roles on Claude, and ``launchers`` among ``options``, by runtime,
    those on others. What every workspace's agents have besides is a stand-in unless given:
    their ``planner_role`` reads the planner's role as it's given here, their ``read_checks``
    the checks as given here, their ``file_names`` list no file, their ``container_scanner``
    can scan no container, their ``mcp`` proxies no server, their ``pages`` refuse every page
    and their ``copies`` are a :class:`FakeCopies` no earlier orbit left any in.
    """
    host = host or FakeHost()
    launcher = ScriptedLauncher(host, *scripts, reviewers=reviewers)
    numbers = itertools.count(1)
    launchers = {CLAUDE: launcher, **options.pop("launchers", {})}
    checks = checks_for(
        options.pop("task_checks", ()),
        options.pop("sets", ()),
        options.get("tree"),
        options.pop("triggers", TRIGGERS),
    )
    defaults = {
        "limits": Limits(),
        "exit_grace": 0.5,
        "roles": ROLES,
        "checks": checks,
        "root": ".",
        "runtime_names": list_runtime_names(),
        "file_names": list_no_files,
        "read_checks": lambda root: checks,
        "container_scanner": scan_nothing,
        "mcp": McpProxying({}, FakeConnector(), FakeCredentials({}), "."),
        "pages": PageFetching(refuse_pages, LOCAL_HABITATS),
        "copies": FakeCopies(),
    }
    options = {**defaults, "pdfs": PypdfReader(), **options}
    options.setdefault("uploads", FileUploads(options["root"]))
    options.setdefault("planner_role", functools.partial(read_role, options["roles"], PLANNER))
    return Agents(host, launchers, lambda: f"{tokens}-{next(numbers)}", **options), launcher


def read_role(roles: Mapping[str, Role], name: str) -> Role:
    """The role ``name`` among ``roles``, as a config read again that hasn't changed gives
    it."""
    return roles[name]


def list_no_files(directory: str) -> Collection[str]:
    """No file's name, as a directory that holds none lists them."""
    return ()


def scan_nothing(container_id: str) -> ContainerScan:
    """A scan of the container ``container_id`` that can't be made, as the stand-in runtime's
    containers are only records."""

    async def scan() -> frozenset[ProcessIdentity]:
        raise ProcessScanFailed(f"The tests scan no container, {container_id} included.")

    return scan


def checks_for(
    task_checks: tuple[VerificationStep, ...],
    sets: tuple[CheckSet, ...],
    tree: CoderTree | None,
    triggers: Mapping[str, Trigger],
) -> ConfiguredChecks:
    """The checks of agents with the ``task_checks``, the named ``sets``, the setup of their
    ``tree``, if any, and the ``triggers``, as a config sets them for the tree and agents both."""
    return ConfiguredChecks(task_checks, sets, None if tree is None else tree.setup, triggers)


def find_no_refusal(role: str | None) -> WorkRefusal | None:
    """No refusal of work of any ``role``, as nothing waits for a habitat."""
    return None


NO_STEP_RUNNER = "This test gave its host no way to run verification steps."
"""The output of a step run by a host whose test gives it no verification."""


async def run_no_step(step: VerificationStep, root: str, place: ContainerPlace) -> StepOutcome:
    """Fail ``step``, run at ``root`` in ``place``, as a host whose test gives it no
    verification can run none."""
    return StepFailed(NO_STEP_RUNNER)


async def find_nothing_parked() -> Sequence[str]:
    """No notes, as a host with no fallback files to recover recovers none."""
    return ()


def kick_no_lane(role: str) -> None:
    """Run no lane for ``role``."""


def run_no_checks(checks: str, trigger: str) -> None:
    """Run none of the ``checks`` ``trigger`` names."""


def triggers_for(desk: AgentDesk, tasks: Tasks) -> TriggerEngine:
    """What fires the triggers of ``desk``'s agents onto ``tasks``' board, kicking no lane and
    running no checks."""
    return TriggerEngine(desk, tasks, TriggerHooks(kick_no_lane, run_no_checks))


def name_planners_lane() -> tuple[BusyLane, ...]:
    """The planner's lane alone, where the conversational roles of a test's lanes answer."""
    return (PLANNER_LANE,)


def lanes_for(work: BusyLane = WORK_LANE, runners: Iterable[LaneRunner] = ()) -> Lanes:
    """A session's lanes: ``work``, the work lane unless given, the planner's, and those the
    ``runners`` run, none unless given."""
    return Lanes(work, runners, name_planners_lane)


class Unpausable:
    """Pauses no runtime: a task hitting its runtime's limit is skipped, with its runtime's
    others, for the rest of the lane's run."""

    def pause_for(self, stop: RuntimeStop, error: str) -> bool:
        return False

    def heard_from(self, runtime: str) -> None:
        """Note nothing."""


async def wake_nothing() -> None:
    """Wake no work lane, and act on no change."""


def review_hooks_for(desk: AgentDesk, tasks: Tasks, **given: Any) -> ReviewHooks:
    """How a review lane a test builds itself over ``desk`` and ``tasks`` reaches the rest of
    its session: what's ``given``, by :class:`ReviewHooks`' fields, and for the rest it wakes
    no work lane, acts on no change, passes the open gate, traces nothing, finds no runtime
    paused and pauses none, posts nowhere, fires the desk's agents' triggers as
    :func:`triggers_for` does, and finds every role ready."""
    made: dict[str, Any] = {
        "wake_work": wake_nothing,
        "changed": wake_nothing,
        "gate": OPEN_GATE,
        "tracing": trace_as(ReviewTracing),
        "paused": lambda: None,
        "post": ignore_event,
        "pauses": Unpausable(),
        "triggers": triggers_for(desk, tasks),
        "ready": lambda role: True,
    }
    return ReviewHooks(**{**made, **given})


def ignore_event(event: Event) -> None:
    """Post ``event`` nowhere."""


async def ask_no_builder(need: str) -> None:
    """Ask no habitat builder for ``need``."""


def trace_as[T](kind: type[T], telemetry: Telemetry | None = None) -> T:
    """The tracing of ``kind``, one of the lanes' and seats' tracing types, a test gives what
    it builds itself: it records with ``telemetry``, nowhere unless given, in a workspace and
    a session with no ids, on no runtime."""
    parts = (telemetry or NoTelemetry(), "", lambda: "", lambda role: None)
    made: Any = kind
    return cast(T, made(*parts[: len(fields(made))]))


async def divert_nothing() -> tuple[Sequence[EventEnvelope], str | None]:
    """Divert no event to a fallback, as a halt whose test logs none does."""
    return (), None


async def retry_nothing() -> None:
    """Retry no write, none failing, as a halt resumes."""


def halt_for(publish: Callable[[Event], Awaitable[None]], **given: Any) -> StorageHalt:
    """A session's halt publishing with ``publish`` whose hooks are those ``given``, by
    :class:`HaltHooks`' fields, and for the rest divert nothing, stop no work and retry
    nothing."""
    made: dict[str, Any] = {
        "divert": divert_nothing,
        "stop_work": wake_nothing,
        "retry": retry_nothing,
    }
    return StorageHalt(publish, HaltHooks(**{**made, **given}))


def seat_hooks_for(save: Callable[[], Awaitable[None]] = wake_nothing, **given: Any) -> SeatHooks:
    """What a conversational role's seat asks of a session that saves with ``save``, nowhere
    unless given: what's ``given``, by :class:`SeatHooks`' fields, and for the rest it marks
    nothing used, verifies with no steps, refuses no turn, traces nothing, works in no copy,
    gives each role the default settings, is never halted and does nothing as a turn ends."""
    made: dict[str, Any] = {
        "save": save,
        "use": lambda: None,
        "step_names": tuple,
        "check": lambda: None,
        "tracing": trace_as(PlannerTracing),
        "copies": None,
        "settings": lambda role: Settings(),
        "halted": lambda: False,
        "ended": ignore_ended_turn,
    }
    return SeatHooks(**{**made, **given})


async def ignore_ended_turn(turn: EndedTurn) -> None:
    """Do nothing as ``turn`` ends."""


def ignore_note(note: str) -> None:
    """Tell no one ``note``."""


def waits_for() -> HabitatWaits:
    """A wait for the habitat of a workspace that has detected none, posting its notices
    nowhere, saving nothing and asking no builder."""
    return HabitatWaits(WaitParts(lambda: None, ignore_event, unchanged, ask_no_builder))


def beside_for(desk: AgentDesk, tasks: Tasks, **given: Any) -> Beside:
    """What runs beside a work lane a test builds itself over ``desk`` and ``tasks``: what's
    ``given``, by :class:`Beside`'s fields, and for the rest no review lane, sets, holds or
    rebuilds, the open gate, an uncapped line for coders, untraced tasks, record moves that
    find no file, every role in the work lane and none disabled, fresh outages, the desk's
    agents' triggers kicking no lane, a save that saves nothing, memory always free, a wait
    for the habitat as :func:`waits_for` makes it, and every role ready."""
    slots, gate = CoderSlots(), MemoryGate()
    made: dict[str, Any] = {
        "review": None,
        "gate": OPEN_GATE,
        "coders": CoderSeat(lambda: slots, WORKSPACE, lambda: "session-1"),
        "tracing": trace_as(TaskTracing),
        "records": RecordMoves(
            tasks, FakeStore(), FakeHalt(), MoveHooks(list_no_files, desk.publish, ignore_note)
        ),
        "elsewhere": frozenset(),
        "disabled": frozenset(),
        "outages": Outages(),
        "triggers": triggers_for(desk, tasks),
        "sets": None,
        "holds": None,
        "save": unchanged,
        "memory": MemorySeat(lambda: gate, WORKSPACE, lambda: "session-1", lambda: UNLIMITED),
        "habitats": None,
        "waits": waits_for(),
        "ready": lambda role: True,
    }
    return Beside(**{**made, **given})


def work_parts_for(work: WorkLane, tasks: Tasks, desk: AgentDesk, **given: Any) -> WorkParts:
    """What decides when the work lane ``work`` runs ``tasks`` through ``desk``, for a test
    that builds its turns itself: what's ``given``, by :class:`WorkParts`' fields, and for the
    rest no lane that starts by itself, events posted nowhere, the open gate, no usage
    fetched, a pause no one watches, the work lane's name, fresh outages and a wait for the
    habitat as :func:`waits_for` makes it."""
    made: dict[str, Any] = {
        "lanes": lanes_for(),
        "post": ignore_event,
        "gate": OPEN_GATE,
        "usage": lambda: None,
        "paused_changed": ignore_change,
        "name": WORK_LANE,
        "outages": Outages(),
        "waits": waits_for(),
    }
    return WorkParts(work, tasks=tasks, desk=desk, **{**made, **given})


DESK_PARTS = ("telemetry", "tool_calls")
"""The options :func:`build_desk` gives its desk as it's made."""

DESK_OPTIONS = frozenset({*DESK_PARTS, "habitat_record", "habitat_checkouts"})
"""The options :func:`build_desk` builds its desk with, rather than giving them to
:func:`agents_for`."""


def build_desk(
    publish: Publish, *scripts: Script, **options: Any
) -> tuple[AgentDesk, ScriptedLauncher]:
    """A desk publishing with ``publish``, whose agents play ``scripts``, one per launch, and
    the launcher playing them, on the habitat path, as :mod:`tests.habitat_path` describes it:
    in the tree among ``options`` or a new :class:`FakeTree`, as :func:`plant_tree` says, each
    turn housed in a container of the local stand-in runtime, as :func:`house_agents` says,
    its run's workspace made from their ``habitat_checkouts`` or ones that are only names,
    unless they name :data:`NO_TREE`, a plain directory's desk, from the image of its
    ``habitat_record`` among ``options``, which reads the habitat's record as the desk asks for
    it, or of a habitat proven from the root ``Dockerfile`` the tree, if a fake one, is made to
    track. Its ``telemetry`` and ``tool_calls`` among ``options`` go to the desk, and the others
    to :func:`agents_for`."""
    runtime = LocalRuntime()
    checkouts = options.get("habitat_checkouts") or HabitatCheckouts(FakeCheckouts(), LOCAL_MIRROR)
    in_tree = {**options, **plant_tree(options)}
    given = {**in_tree, **house_agents(WORKSPACE, runtime, checkouts, in_tree)}
    agents, launcher = agents_for(*scripts, **leave_out(given, DESK_OPTIONS))
    desk = AgentDesk(agents, publish, workspace_id=WORKSPACE, **pick(given, DESK_PARTS))
    desk.habitat_record = given.get("habitat_record") or keep_record(given["tree"])
    desk.run_site = RunSite(runtime)
    return desk, launcher


def pick(options: Mapping[str, Any], names: Collection[str]) -> dict[str, Any]:
    """Those of ``options`` that ``names`` name."""
    return {name: value for name, value in options.items() if name in names}


def leave_out(options: Mapping[str, Any], names: Collection[str]) -> dict[str, Any]:
    """Those of ``options`` that ``names`` don't name."""
    return {name: value for name, value in options.items() if name not in names}


RUN_PLACE = RunPlace(".", ".", ())
"""Where the agent of a run a test starts itself works, given to the run so the desk houses its
turns in containers: here, mounting nothing, as the stand-in runtime's containers are only
records."""


def keep_record(tree: object) -> Callable[[], HabitatRecord]:
    """What reads the record of the habitat of :data:`WORKSPACE`, proven from the root
    ``Dockerfile`` ``tree``, if a fake one, is made to track, as :func:`track_dockerfile`
    says."""
    record = prove_habitat(WORKSPACE, None, track_dockerfile(tree))
    return lambda: record


def desk_for(publish: Publish, *scripts: Script, **options: Any) -> AgentDesk:
    """A desk publishing with ``publish``, whose agents play ``scripts``, one per launch, as
    :func:`build_desk` builds it with ``options``."""
    desk, _ = build_desk(publish, *scripts, **options)
    return desk


HOST_STAND_INS: Mapping[str, Callable[[], Any]] = {
    "ledger": lambda: FakeLedger(),
    "settings": Settings,
    "fallback": lambda: FakeFallback(),
    "verification": lambda: Verification(run_no_step),
    "storage": StorageSettings,
    "recover": lambda: find_nothing_parked,
    "telemetry": NoTelemetry,
    "schedule_clock": ScheduleClock,
}
"""What makes each part every host has that a test's options leave out, but its store, by the
part's name: a stand-in of the test's own, or the value orbit starts with."""

HOST_OPTIONS = frozenset(field.name for field in fields(HostParts)) - {"agents"}
"""The options :func:`session_for` builds its host with, rather than giving them to
:func:`agents_for`."""


def session_for(
    *scripts: Script,
    reviewers: Sequence[Script] = (),
    usage: UsageSource | None = None,
    **options: Any,
) -> tuple[WorkspaceHost, FakeHost, ScriptedLauncher]:
    """A session whose tasks run through agents playing ``scripts``, one per launch, and
    whose reviews run through agents playing ``reviewers``, with usage from ``usage``.

    ``options`` naming a field of :class:`HostParts`, as :data:`HOST_OPTIONS` lists them, build
    the host, such as ``verification``, ``store``, ``owner``, ``lock`` or ``telemetry``. Unless
    they say otherwise, it's saved as ``session-1``, on a :class:`Ticks` clock, and, read-only,
    tries its lock every :data:`LOCK_RETRY` and offers the repository again
    :data:`LOCK_DECLINED_RETRY` after a decline.

    The other ``options`` go to :func:`agents_for`, and so to :class:`Agents`, such as
    ``limits``, ``tree`` or ``roles`` (:data:`ROLES` unless given). On the habitat path its
    agents work in their ``tree``, a new :class:`FakeTree` unless given, as :func:`plant_tree`
    says, each turn housed in a container; :data:`NO_TREE` makes it a plain directory's host,
    with neither tree nor habitat checkouts, whose work orbit refuses.
    """
    in_tree = {**options, **plant_tree(options)}
    on_path = {**in_tree, **place_on_habitat_path(in_tree)}
    given = {name: value for name, value in on_path.items() if name in HOST_OPTIONS}
    agent_options = {name: value for name, value in on_path.items() if name not in HOST_OPTIONS}
    checks, host_options = split_checking(given)
    agents, launcher = agents_for(*scripts, reviewers=reviewers, **{**checks, **agent_options})
    defaults: dict[str, Any] = {
        "clock": Ticks(),
        "new_id": lambda: "session-1",
        "lock_retry": LOCK_RETRY,
        "lock_declined_retry": LOCK_DECLINED_RETRY,
    }
    session = WorkspaceHost(HostParts(agents=agents, **{**defaults, **host_options}))
    if usage is not None:
        served(session, usage)
    return session, launcher.host, launcher


def build_host(
    *scripts: Script, parts: Mapping[str, Any], **options: Any
) -> tuple[WorkspaceHost, ScriptedLauncher]:
    """A host built from the :class:`HostParts` ``parts``, its agents playing ``scripts``, as
    :func:`agents_for` makes them with ``options``, both on the habitat path, as
    :func:`session_for`'s are, and the launcher playing them, for a test that builds its host's
    parts itself."""
    agent_options, host_options = split_on_habitat_path({**options, **parts})
    agents, launcher = agents_for(*scripts, **agent_options)
    return WorkspaceHost(HostParts(agents=agents, **host_options)), launcher


def parts_for(**options: Any) -> HostParts:
    """The parts of a host on the habitat path, as :func:`session_for`'s is, built from
    ``options``, those naming a field of :class:`HostParts` its own and the others its agents',
    as :func:`agents_for` makes them, playing no script."""
    agent_options, host_options = split_on_habitat_path(options)
    agents, _ = agents_for(**agent_options)
    return HostParts(agents=agents, **host_options)


def host_for(**options: Any) -> WorkspaceHost:
    """A host on the habitat path built from the parts :func:`parts_for` makes of
    ``options``, for a test that runs no agent."""
    return WorkspaceHost(parts_for(**options))


def queued_work(host: WorkspaceHost) -> tuple[QueuedWork, ...]:
    """The commands that start work ``host`` queued while read-only, oldest first."""
    return host._commands.queued


def split_on_habitat_path(options: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """The options for :func:`agents_for` and those for :class:`HostParts` that ``options``
    come to on the habitat path, as :func:`place_on_habitat_path` puts them there, for a
    builder that makes its host itself."""
    in_tree = {**options, **plant_tree(options)}
    on_path = {**in_tree, **place_on_habitat_path(in_tree)}
    agent_options = {name: value for name, value in on_path.items() if name not in HOST_OPTIONS}
    return agent_options, {name: value for name, value in on_path.items() if name in HOST_OPTIONS}


class NoTree:
    """What a test names as its ``tree`` to have none: :data:`NO_TREE`."""


NO_TREE = NoTree()
"""The ``tree`` of a test whose host or desk is a plain directory's, as orbit builds one for a
workspace that isn't a git repository: no tree, no habitat checkouts, and so no mounts, gateway
or containers for its agents, whose work orbit refuses."""


def plant_tree(options: Mapping[str, Any]) -> dict[str, Any]:
    """The ``tree`` option of a host or desk the shared factories build with ``options``:
    nothing when they name its ``habitats``, as a test that sets them up itself does; else
    their tree, a new :class:`FakeTree` when they name none, as orbit gives every workspace
    whose agents it runs a tree, and no tree when they name :data:`NO_TREE`."""
    if "habitats" in options:
        return {}
    given = options.get("tree")
    if isinstance(given, NoTree):
        return {"tree": None}
    return {"tree": FakeTree() if given is None else given}


def place_on_habitat_path(options: Mapping[str, Any]) -> dict[str, Any]:
    """The host options that put a host :func:`session_for` builds with ``options`` on the
    habitat path, as :mod:`tests.habitat_path` describes it: the store and the ledger every
    host has, as :func:`keep_records` gives them, and no more when they name its ``habitats``,
    as a test that sets them up itself, or opts out, does; else habitats on, their runtime and
    checkouts or the local stand-in runtime and checkouts that are only names, and the store
    keeping the workspace's habitat proven, unless it keeps one already, its tree, if a fake
    one, tracking the habitat's Dockerfile; and the agent options that house its agents, as
    :func:`house_agents` makes them. Without a tree, as :func:`plant_tree` leaves a host that
    names :data:`NO_TREE`, it's a plain directory's: habitats on and a runtime, with no
    checkouts, no habitat seeded and no agent housed."""
    kept = keep_records(options)
    given_runtime = options.get("habitat_runtime")
    runtime: HabitatRuntime = LocalRuntime() if given_runtime is None else given_runtime
    if "habitats" in options:
        return {**kept, "habitat_runtime": runtime, **house_as_named(options)}
    workspace_id = options.get("workspace_id", UNREGISTERED_WORKSPACE)
    if options.get("tree") is None:
        return {**kept, "habitats": LOCAL_HABITATS, "habitat_runtime": runtime}
    given_checkouts = options.get("habitat_checkouts")
    checkouts = (
        HabitatCheckouts(FakeCheckouts(), LOCAL_MIRROR)
        if given_checkouts is None
        else given_checkouts
    )
    host = {
        **kept,
        "habitats": LOCAL_HABITATS,
        "habitat_runtime": runtime,
        "habitat_checkouts": checkouts,
        "store": keep_proven(workspace_id, {**options, **kept}),
    }
    return {**host, **house_agents(workspace_id, runtime, checkouts, options)}


def keep_records(options: Mapping[str, Any]) -> dict[str, Any]:
    """The parts every host has: those among ``options``, or a fresh :class:`FakeStore` of
    their workspace and what :data:`HOST_STAND_INS` makes for each of the others."""
    workspace_id = options.get("workspace_id", UNREGISTERED_WORKSPACE)
    store = options.get("store")
    made = {
        name: make() if options.get(name) is None else options[name]
        for name, make in HOST_STAND_INS.items()
    }
    return {"store": FakeStore(workspace_id=workspace_id) if store is None else store, **made}


def house_as_named(options: Mapping[str, Any]) -> dict[str, Any]:
    """The agent options that house the agents of a host whose test names its ``habitats``
    itself, among ``options``: as :func:`house_agents` makes them, in its runtime's containers
    and its checkouts, when it names both, as a repository's host has them; none otherwise."""
    runtime, checkouts = options.get("habitat_runtime"), options.get("habitat_checkouts")
    if runtime is None or checkouts is None:
        return {}
    workspace_id = options.get("workspace_id", UNREGISTERED_WORKSPACE)
    return house_agents(workspace_id, runtime, checkouts, options)


def keep_proven(workspace_id: str, options: Mapping[str, Any]) -> SessionStore:
    """The store among ``options``, keeping the workspace ``workspace_id``'s
    habitat proven, as their ``habitat_config`` and tree detect it, unless it keeps one already
    or isn't a fake one; the tree, if a fake one, tracking the habitat's Dockerfile."""
    store: SessionStore = options["store"]
    files = track_dockerfile(options.get("tree"))
    if isinstance(store, FakeStore) and store.habitat_kept is None:
        store.habitat_kept = prove_habitat(workspace_id, options.get("habitat_config"), files)
    return store


def house_agents(
    workspace_id: str,
    runtime: HabitatRuntime,
    checkouts: HabitatCheckouts,
    options: Mapping[str, Any],
) -> dict[str, Any]:
    """The agent options :func:`agents_for` takes, among ``options`` or made afresh, that run
    the workspace ``workspace_id``'s agents' turns in containers ``runtime`` starts, each run's
    workspace made from ``checkouts`` and its pair's contract, if any, placed in the state
    directory, reaching orbit through its gateway from a host on a port
    of its own, and fetching pages with ``fetch_page``, refused, as orbit does with habitats
    on; nothing when ``options`` name no tree, as orbit houses only agents working in one."""
    if options.get("tree") is None:
        return {}
    habitats = options.get("habitats", LOCAL_HABITATS)
    housed = {
        "host": FakeHost(),
        "mounts": RunMounts(
            workspace_id, checkouts.checkouts, checkouts.mirror, find_no_uploads, place_contract
        ),
        "gateway": GatewayLink(runtime, LOCAL_UPSTREAM, workspace_id),
        "containers": TurnContainers(
            FakeIdentityStates(),
            BootstrapSlices(runtime, habitats.tools_image, {}),
            habitats.bootstrap_image,
        ),
        "pages": PageFetching(refuse_pages, habitats),
        "copies": TreeCopies(options["tree"]),
    }
    return {name: options.get(name, made) for name, made in housed.items()}


async def place_contract(contract: Contract) -> str:
    """Where a version of ``contract`` has its files, as the state directory keeps them."""
    return f"/state/contracts/{contract.id}/{contract.version}"


async def find_no_uploads() -> str | None:
    """No uploads folder."""
    return None


async def refuse_pages(url: str, blocked: Collection[str]) -> FetchedPage:
    """Refuse every page, as no test reaches the internet."""
    raise PageRefused(f"The tests fetch no pages, {url} included.")


def track_dockerfile(tree: object) -> list[str]:
    """The files ``tree`` tracks at its base, having made it track a root ``Dockerfile`` there
    unless it tracks one already, as a repository whose habitat was proven does, if it's a fake
    one; none otherwise."""
    if not isinstance(tree, FakeTree):
        return []
    tracked = tree.tracked.get(tree.base, [])
    held = any(name in tracked for name in ROOT_DOCKERFILES)
    tree.tracked[tree.base] = tracked if held else [*tracked, "Dockerfile"]
    return tree.tracked[tree.base]


def split_checking(
    host_options: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The options for :func:`agents_for` and those for :class:`HostParts` that
    ``host_options`` come to: a :class:`Checking` given as their ``verification`` gives the
    agents its task checks and the host its verification, as a config sets them for both."""
    given = host_options.get("verification")
    if not isinstance(given, Checking):
        return {}, dict(host_options)
    return {"task_checks": given.task_checks}, {**host_options, "verification": given.verification}


COMMAND_ID = "command"
"""The id :func:`send` sends every command under."""

ACCEPTED = CommandAccepted(command_id=COMMAND_ID)
"""The outcome of a command :func:`send` sent that was accepted."""

QUEUED = CommandAccepted(command_id=COMMAND_ID, disposition=QUEUED_UNTIL_OWNED)
"""The outcome of a command :func:`send` sent that was accepted and queued until the orbit owns
the repository."""


def refused(code: str, message: str) -> CommandRefused:
    """The outcome of a command :func:`send` sent that was refused, for ``code``, with
    ``message``."""
    return CommandRefused(command_id=COMMAND_ID, code=code, message=message)


HELLO_ID = "hello"
"""The id :func:`greet` sends Hello under."""

HELLO = Hello(client="orbit-tests", protocol_version=PROTOCOL_VERSION)
"""The Hello :func:`greet` sends."""

WORKSPACE = UNREGISTERED_WORKSPACE
"""The id of the workspace a test's host serves, as it's given none."""

ATTACH_ID = "attach"
"""The id :func:`greet` sends Attach under."""


def host_of(session: Backend) -> WorkspaceHost:
    """``session``, if it's a workspace host, else the one the control plane serves."""
    if isinstance(session, ControlPlane):
        [host] = session.hosts
        return host
    return session


def attach_to(session: Backend, session_id: str | None = None) -> Attach:
    """The Attach to the session ``session_id`` of ``session``'s workspace, or to its open one
    if that's none."""
    host = host_of(session)
    return Attach(workspace=host.workspace_id, session=session_id or host.saved_session.id)


async def greet(session: Session | Backend) -> None:
    """Open ``session``'s stream with Hello, then, for a :data:`Backend`, attach to its open
    session, as a frontend does before anything else."""
    await frontend(session).send(CommandEnvelope(command_id=HELLO_ID, payload=HELLO))
    if isinstance(session, WorkspaceHost | ControlPlane):
        attach = CommandEnvelope(command_id=ATTACH_ID, payload=attach_to(session))
        await frontend(session).send(attach)


async def send(session: Session | Backend, command: Command) -> None:
    """Send ``command`` to ``session``, in an envelope for the open session, greeting a
    :data:`Backend` first if it hasn't been."""
    await greeted(session)
    await frontend(session).send(CommandEnvelope(command_id=COMMAND_ID, payload=command))


async def payloads(session: Session | Backend) -> AsyncIterator[Event]:
    """The events in ``session``'s envelopes but for its ``Welcome``, its catalogs, its
    sessions' state changes and the acceptance of the Attach :func:`greet` sends, greeting a
    :data:`Backend` first if it hasn't been."""
    await greeted(session)
    async for envelope in frontend(session).events():
        if not greeting_only(envelope.payload):
            yield envelope.payload


def greeting_only(event: Event) -> bool:
    """Whether :func:`payloads` leaves ``event`` out."""
    attached = isinstance(event, CommandAccepted) and event.command_id == ATTACH_ID
    return attached or isinstance(event, Welcome | Catalog | SessionStateChanged)


async def run(session: WorkspaceHost, *tasks: TaskSpec) -> list[Event]:
    """Queue ``tasks``, run them, and return the events until the session goes idle."""
    for task in tasks or (TaskSpec(prompt="Add a flag.", settings=Settings(model="opus")),):
        await send(session, AddTask(task=task))
    await send(session, RunTasks())
    return await events_until(session, idle(), skip=(SettingsChanged, VerificationChanged))


@dataclass(frozen=True)
class Stop:
    """A test of the event to stop at, named by ``description``."""

    description: str
    matches: Callable[[Event], bool]

    def __call__(self, event: Event) -> bool:
        return self.matches(event)

    def __repr__(self) -> str:
        return self.description


def idle(lane: BusyLane | None = "work") -> Stop:
    """Stops when ``lane`` goes idle, or any lane if ``lane`` is None."""
    return Stop(
        f"idle(lane={lane!r})",
        lambda e: isinstance(e, BusyChanged) and not e.busy and lane in (None, e.lane),
    )


def agent_exited(agent_id: str) -> Stop:
    """Stops when agent ``agent_id`` exits."""
    return Stop(
        f"agent_exited({agent_id!r})",
        lambda e: isinstance(e, AgentExited) and e.agent_id == agent_id,
    )


def all_of(*stops: Stop) -> Stop:
    """Stops once each of ``stops`` has matched an event, in any order."""
    left = list(stops)

    def matches(event: Event) -> bool:
        left[:] = [stop for stop in left if not stop(event)]
        return not left

    return Stop(f"all_of{stops!r}", matches)


def of_type(kind: type) -> Stop:
    """Stops at the first event of type ``kind``."""
    return Stop(f"of_type({kind.__name__})", lambda e: isinstance(e, kind))


async def events_until(
    session: Session | Backend,
    done: Callable[[Event], bool],
    *,
    skip: tuple[type, ...] = (),
    timeout: float = 5,
) -> list[Event]:
    """The session's events up to and including the first that's ``done``, leaving out those
    of the ``skip`` types; fails if none comes within ``timeout`` seconds."""
    events: list[Event] = []

    async def collect() -> None:
        async for event in payloads(session):
            if isinstance(event, skip):
                continue
            events.append(event)
            if done(event):
                return

    try:
        await asyncio.wait_for(collect(), timeout)
    except TimeoutError:
        raise AssertionError(f"no event matched {done!r} within {timeout}s") from None
    return events


MARK_ID = "mark"
"""The id :func:`until_marked` sends its ``History`` under."""


def _marks(event: Event) -> bool:
    """Whether ``event`` answers the ``History`` :func:`until_marked` sends."""
    refused = isinstance(event, CommandRefused) and event.command_id == MARK_ID
    return refused or isinstance(event, HistoryPage)


async def until_marked(session: WorkspaceHost) -> list[Event]:
    """The session's events up to the answer to a ``History`` sent now, which marks the end of
    those published before it: its page, or its refusal while the session is halted."""
    await greeted(session)
    mark = History(session=session.saved_session.id, before_seq=1, limit=1)
    await frontend(session).send(CommandEnvelope(command_id=MARK_ID, payload=mark))
    return await events_until(session, Stop("marked", _marks))


async def listed(session: WorkspaceHost) -> tuple[SessionSummary, ...]:
    """The saved sessions, as ``session``'s catalog lists them now, but for the open one if it
    isn't saved."""
    return await session.saved_session.summaries()


def sole[E: Event](events: list[Event], kind: type[E]) -> E:
    """The one event of type ``kind`` in ``events``."""
    [found] = [event for event in events if isinstance(event, kind)]
    return found


def next_board(tasks: tuple[TaskState, ...], event: Event) -> tuple[TaskState, ...]:
    """The board ``tasks`` as ``event`` leaves it: replaced by a ``TasksChanged``, with one
    task replaced by a ``TaskChanged``, and as it is after any other event."""
    match event:
        case TasksChanged(tasks=whole):
            return whole
        case TaskChanged(task=task):
            return replace_task(tasks, task)
        case _:
            return tasks


def boards(events: Iterable[Event]) -> list[tuple[TaskState, ...]]:
    """The board as each ``TasksChanged`` and ``TaskChanged`` in ``events`` leaves it, in
    order, as a frontend following them shows it."""
    published = [e for e in events if isinstance(e, TasksChanged | TaskChanged)]
    empty: tuple[TaskState, ...] = ()
    return list(itertools.accumulate(published, next_board, initial=empty))[1:]


def board(events: list[Event]) -> tuple[TaskState, ...]:
    return boards(events)[-1]


def ended_unverified(events: list[Event], task_id: str) -> TaskState:
    """Task ``task_id`` as the board first showed it ended unverified."""
    return next(
        t for tasks in boards(events) for t in tasks if t.id == task_id and t.status == "unverified"
    )


def replies(events: list[Event]) -> list[str]:
    return [e.text for e in events if isinstance(e, AgentReply)]


# The only helpers that reach into a session's private state, so its refactors touch only them.


_PLANES: WeakKeyDictionary[WorkspaceHost, ControlPlane] = WeakKeyDictionary()


def served(
    host: WorkspaceHost, usage: UsageSource | None = None, parts: PlaneParts | None = None
) -> ControlPlane:
    """A control plane around ``host``, fetching usage from ``usage``, if given, with the
    ``parts`` given, if any, which the helpers here drive ``host`` through from now on."""
    _PLANES[host] = ControlPlane([host], usage, parts=parts or PlaneParts())
    return _PLANES[host]


def control_plane(session: Backend) -> ControlPlane:
    """``session``, if it's a control plane, else the one around it the helpers here drive it
    through, made on first use."""
    if isinstance(session, ControlPlane):
        return session
    return _PLANES[session] if session in _PLANES else served(session)


class SoleFrontend:
    """The one frontend of ``plane``, as orbit's in-process one is: a ``Session`` over a
    connection to it, whose closing closes the control plane."""

    def __init__(self, plane: ControlPlane) -> None:
        self.plane = plane
        self.connection = plane.connect()

    async def send(self, envelope: CommandEnvelope) -> None:
        await self.connection.send(envelope)

    def events(self) -> AsyncIterator[EventEnvelope]:
        return self.connection.events()

    async def close(self) -> None:
        await self.plane.close()


_FRONTENDS: WeakKeyDictionary[ControlPlane, SoleFrontend] = WeakKeyDictionary()


def frontend(session: Session | Backend) -> Session:
    """``session``, or, for a :data:`Backend`, the :class:`SoleFrontend` the helpers here drive
    it through, made on first use."""
    if isinstance(session, WorkspaceHost | ControlPlane):
        return _sole_frontend(session)
    return session


def _sole_frontend(session: Backend) -> SoleFrontend:
    """The :class:`SoleFrontend` of ``session``'s control plane, made on first use."""
    plane = control_plane(session)
    if plane not in _FRONTENDS:
        _FRONTENDS[plane] = SoleFrontend(plane)
    return _FRONTENDS[plane]


def connect(session: Backend) -> SessionConnection:
    """A new connection to ``session``'s control plane."""
    return control_plane(session).connect()


async def close(session: Backend) -> None:
    """Close ``session``'s control plane, which closes its host and ends its connections."""
    await control_plane(session).close()


def queued(session: Backend) -> list[Event]:
    """Take the events the session has queued for its frontend but not yet published."""
    return [envelope.payload for envelope in queued_envelopes(session)]


def queued_envelopes(session: Backend) -> list[EventEnvelope]:
    """Take the envelopes the session has queued for its frontend but not yet published."""
    queue = _queue_of(session)
    return [queue.get_nowait() for _ in range(queue.qsize())]


async def greeted(session: Session | Backend) -> None:
    """Greet ``session``, if it's a :data:`Backend` that hasn't been."""
    if isinstance(session, WorkspaceHost | ControlPlane) and not _handshake_of(session).welcomed:
        await greet(session)


async def counted_on(session: WorkspaceHost) -> None:
    """Greet ``session``, then wait until it has counted on from the review count its store
    keeps and detected its habitat, so a count the test gives its review planner afterwards
    stands, and a failure it gives its tree is met by what the test does next."""
    await greeted(session)
    await eventually(lambda: not session._count_loader.running, poll=0)
    await eventually(lambda: not session._detecting.running, poll=0)


def nothing_queued(session: Backend) -> bool:
    """Whether the session has no events queued for its frontend."""
    return _queue_of(session).empty()


def _queue_of(session: Backend) -> asyncio.Queue[EventEnvelope]:
    """The events queued for the frontend of ``session``."""
    return _sole_frontend(session).connection._queue


def _handshake_of(session: Backend) -> Handshake:
    """The handshake of the frontend of ``session``."""
    return _sole_frontend(session).connection._handshake


async def save_used(session: WorkspaceHost) -> None:
    """Mark ``session`` used and save it, so its logged events outlast its closing."""
    session._keeper.use()
    await session._save()


async def publish(session: WorkspaceHost, event: Event) -> None:
    """Queue ``event`` for the session to publish, as its parts do."""
    await session._events.put(event)


async def publish_agents(session: WorkspaceHost, event: Event) -> None:
    """Have the session publish ``event`` as its agent desk does, counting what it reports."""
    await session._publish_agents(event)


def halt_of(session: WorkspaceHost) -> StorageHalt:
    """The session's storage halt, which halts it as a write fails."""
    return session._halt


async def resume_storage(session: WorkspaceHost) -> None:
    """Resume the session's storage as ``ResumeStorage`` does, with no connection attached."""
    await session._resume.resume()


def retry_of(session: WorkspaceHost) -> Retry:
    """What the session's storage halt retries as it resumes."""
    return session._halt._retry


def install_retry(session: WorkspaceHost, retry: Retry) -> None:
    """Have the session's storage halt retry ``retry`` as it resumes."""
    session._halt._retry = retry


def install_greeting(session: WorkspaceHost, greeting: HostGreeting) -> None:
    """Have the session greet the connections that attach with ``greeting``."""
    session._greeting = greeting


def review_count_of(session: WorkspaceHost) -> ReviewCount:
    """The session's review count, which loads and saves the super review count."""
    return session._review_count


def schedules_of(session: WorkspaceHost) -> Schedules:
    """``session``'s schedules, which fire its ``schedule`` triggers."""
    return session._schedules


def count_loader_of(session: WorkspaceHost) -> Background:
    """The background work loading the session's review count."""
    return session._count_loader


def habitat_detecting_of(session: WorkspaceHost) -> Background:
    """The background work detecting the session's workspace's habitat."""
    return session._detecting


def habitat_building(session: WorkspaceHost) -> bool:
    """Whether the session builds its workspace's habitat now, or a build of it was just
    started."""
    return session._builder is not None and session._builder.activity == "building"


def habitat_shown(session: WorkspaceHost) -> HabitatChanged | None:
    """The session's habitat as frontends are sent it now; none until one is detected, or
    with habitats off."""
    return None if session._habitat is None else session._habitat.current


def builds_habitat(session: WorkspaceHost) -> bool:
    """Whether the session builds its workspace's habitat."""
    return session._builder is not None


def habitat_config_of(session: WorkspaceHost) -> HabitatConfig | None:
    """The ``[habitat]`` table the session's habitat detection reads.

    Fails the test if the session detects no habitat."""
    detection = session._habitat
    assert detection is not None, "the session detects no habitat"
    return detection._parts.config


def detects_habitat(session: WorkspaceHost) -> bool:
    """Whether the session detects its workspace's habitat."""
    return session._habitat is not None


def copy_keeping_of(session: WorkspaceHost) -> Background:
    """The background work keeping the session's conversational roles' copies."""
    return session._copy_keeper


def start_owned_of(session: WorkspaceHost) -> Callable[[], None]:
    """What starts the background work only the orbit owning ``session``'s repository does."""
    return session._start_owned_background


def releasing_of(session: WorkspaceHost) -> Background:
    """The background work landing the work waiting for the session's holds on merges."""
    work = session._work
    assert work is not None  # Only a session that runs work has work waiting.
    return work._releasing


def work_lane_of(session: WorkspaceHost) -> WorkLane | None:
    """The session's work lane, if it runs work."""
    return session._work


def holds_of(session: WorkspaceHost) -> MergeHolds | None:
    """The session's holds on merges, if its agents work in a tree."""
    return session._holds


def switcher_of(session: WorkspaceHost) -> SessionSwitcher:
    """The session's switcher, which opens and switches its sessions."""
    return session._switcher


def lane_of(session: WorkspaceHost) -> ReviewLane:
    """The session's review lane, which it must have."""
    assert session._lane is not None
    return session._lane


def commands_of(session: WorkspaceHost) -> WorkCommands:
    """The session's work commands, which queue work while it's read-only."""
    return session._commands


def turns_of(session: WorkspaceHost) -> WorkTurns:
    """The session's work lane turns, which start runs."""
    return session._turns


def tasks_of(session: WorkspaceHost) -> Tasks:
    """The session's tasks, which save and publish the board as it changes."""
    return session._tasks


def board_of(session: WorkspaceHost) -> TaskBoard:
    """The session's task board."""
    return session._board


def desk_of(session: WorkspaceHost) -> AgentDesk | None:
    """The session's agent desk, if it runs agents."""
    return session._desk


def sets_of(session: WorkspaceHost) -> SetRuns | None:
    """The runs of the named sets the session's triggers ask for, if any."""
    return session._sets


def planner_turn(session: WorkspaceHost) -> asyncio.Task[object] | None:
    """The planner's current turn, if it has one."""
    return session._seats.planner.turn


def store_of(session: WorkspaceHost) -> SessionStore | None:
    """Where the session is saved, if anywhere."""
    return session.saved_session._store


async def snapshot_of(session: WorkspaceHost) -> Snapshot:
    """The snapshot of the session as it stands now."""
    return (await session._snapshot()).snapshot


def put_on_board(session: WorkspaceHost, *tasks: TaskSpec) -> None:
    """Put ``tasks`` on the session's board without publishing it, as if it opened with them."""
    for task in tasks:
        session._board.add(task)


async def fetch_usage_unseen(session: Backend) -> None:
    """Have the session's usage monitor fetch once before Hello, dropping what it published."""
    monitor = control_plane(session)._usage
    assert monitor is not None
    monitor.start()
    await eventually(lambda: monitor.latest is not None, poll=0)
    queued(session)


def notice(seq: int, session: str | None = "a", message: str | None = None) -> EventEnvelope:
    """A notice saying ``message``, by default ``n<seq>``, in an envelope at ``seq`` of
    ``session``."""
    return EventEnvelope(
        seq=seq, session=session, payload=Notice(message=f"n{seq}" if message is None else message)
    )


def reasoning(seq: int, session: str | None = "a") -> EventEnvelope:
    """A reasoning message, an event no frontend shows, in an envelope at ``seq`` of
    ``session``."""
    return EventEnvelope(
        seq=seq, session=session, payload=ReasoningMessage(turn_id="t", text=f"r{seq}")
    )


async def claims_done(call: Call, summary: str = "done") -> TurnEndReason:
    """Fetches the task and claims it done with ``summary``."""
    await call("get_task")
    await call("complete_task", summary=summary)
    return "completed"


async def gives_up(call: Call, reason: str = "blocked") -> TurnEndReason:
    """Fetches the task and gives up on it for ``reason``."""
    await call("get_task")
    await call("give_up", reason=reason)
    return "completed"


async def no_usage() -> UsageFetch:
    """No usage: it's unavailable."""
    return UsageUnavailable("offline")


async def keeps_claiming(call: Call) -> TurnEndReason:
    await call("get_task")
    while "another agent" not in (await call("complete_task", summary="try")).text:
        pass
    return "completed"


def no_steps() -> Checking:
    """Verification with no steps configured."""
    return checking((), Steps())


async def unheard(event: Event) -> None:
    """Publish ``event`` to no one."""


def stepless(tasks: Tasks) -> Verifier:
    """A verifier of ``tasks`` with no steps, whose progress no one hears."""
    return verifier_of(no_steps(), tasks, unheard)


def verifier_of(checking: Checking, tasks: Tasks, publish: Publish) -> Verifier:
    """A verifier of ``tasks`` with ``checking``'s verification and its task checks, which
    don't change, publishing with ``publish``, its steps run on the habitat path, as
    :func:`local_step_images` says."""
    verifier = Verifier(checking.verification, lambda: checking.task_checks, tasks, publish)
    verifier.images = local_step_images()
    return verifier


class Surveyor:
    """A surveyor that fetches its task, records it, and stops without claiming it done."""

    def __init__(self) -> None:
        self.tasks: list[str] = []

    async def __call__(self, call: Call) -> TurnEndReason:
        self.tasks.append((await call("get_task")).text)
        return "completed"


async def until_idle(session: WorkspaceHost, lane: BusyLane | None = "work") -> list[Event]:
    """The events ``session`` sends until ``lane`` goes idle, or any lane if it's None."""
    return await events_until(session, idle(lane))


class GatedLog(FakeStore):
    """A log whose appends wait for ``gate``, with ``waiting`` set while one does."""

    def __init__(self) -> None:
        super().__init__()
        self.gate = asyncio.Event()
        self.waiting = asyncio.Event()

    async def append(self, session_id: str, envelopes: Sequence[EventEnvelope]) -> int:
        self.waiting.set()
        await self.gate.wait()
        return await super().append(session_id, envelopes)


def delivered(session: WorkspaceHost) -> list[EventEnvelope]:
    """The envelopes the session has queued for the frontend, taken from its queue."""
    return queued_envelopes(session)


def payloads_of[T](kind: type[T], sent: Sequence[EventEnvelope]) -> list[T]:
    """The payloads of ``sent`` that are ``kind``s, in order."""
    return [envelope.payload for envelope in sent if isinstance(envelope.payload, kind)]


async def proposes_two(call: Call) -> TurnEndReason:
    first = await call("propose_task", title="Add the flag", prompt="Add --fast to the CLI.")
    assert "draft" in first.text
    await call("propose_task", title="Document it", prompt="Mention --fast in the README.")
    return "completed"


async def chats(call: Call) -> TurnEndReason:
    return "completed"


async def plan(session: WorkspaceHost, text: str) -> list[Event]:
    await send(session, SendMessage(agent=PLANNER, text=text))
    return await until_idle(session, None)


def steps_chat(
    *turns: Script,
    published: list[Event] | None = None,
    roles: Mapping[str, Role] = ROLES,
    role: str = PLANNER,
) -> tuple[PlannerChat, ScriptedLauncher, list[tuple[str, ...]]]:
    """A chat with the planner, or the conversational ``role``, playing ``turns`` with ``roles``,
    whose steps are the last in the list it returns; what it publishes goes to ``published``."""
    sink = published if published is not None else []

    async def publish(event: Event) -> None:
        sink.append(event)

    desk, launcher = build_desk(publish, roles=roles)
    launcher.planner_turns = list(turns)
    steps: list[tuple[str, ...]] = [("Ruff lint",)]
    chat = PlannerChat(desk, Tasks(TaskBoard(), publish), lambda: steps[-1], role)
    return chat, launcher, steps


async def hangs(call: Call) -> TurnEndReason:
    await asyncio.Event().wait()
    raise AssertionError("unreachable")


def gated_planner(gate: asyncio.Event) -> Script:
    async def ponders(call: Call) -> TurnEndReason:
        await gate.wait()
        return "completed"

    return ponders


def suggests(
    *titles: str, replies: list[Reply] | None = None, briefs: list[str] | None = None
) -> Script:
    """A reviewer that suggests ``titles``, recording orbit's replies in ``replies`` and the
    task it was given in ``briefs``, if they're given, then claims it done."""

    async def review(call: Call) -> TurnEndReason:
        brief = (await call("get_task")).text
        if briefs is not None:
            briefs.append(brief)
        for title in titles:
            reply = await call("suggest_task", title=title, prompt=f"Please {title.lower()}.")
            if replies is not None:
                replies.append(reply)
        await call("complete_task", summary="Reviewed")
        return "completed"

    return review


def reports(*findings: tuple[str, str], replies: list[Reply] | None = None) -> Script:
    """A lens that reports ``findings``, each a title and severity, recording orbit's replies
    in ``replies``, if given, then claims done."""

    async def look(call: Call) -> TurnEndReason:
        await call("get_task")
        for title, severity in findings:
            reply = await call("report_finding", title=title, body="Why.", severity=severity)
            if replies is not None:
                replies.append(reply)
        await call("complete_task", summary=f"{len(findings)} findings")
        return "completed"

    return look


def files(
    title: str,
    findings: list[str],
    dismissed: list[str],
    replies: list[Reply] | None = None,
) -> Script:
    """A merge pass filing ``findings`` as a task titled ``title``, dismissing ``dismissed``,
    recording orbit's reply to the filing in ``replies``, if given."""

    async def merge(call: Call) -> TurnEndReason:
        await call("get_task")
        reply = await call("suggest_task", title=title, prompt="Fix it.", findings=findings)
        if replies is not None:
            replies.append(reply)
        for finding in dismissed:
            await call("dismiss_finding", finding=finding, reason="over the cap")
        await call("complete_task", summary="1 task from 2 findings, 1 dismissed")
        return "completed"

    return merge


async def settled() -> None:
    """Yield to the loop a while, so background work gets as far as it can."""
    for _ in range(20):
        await asyncio.sleep(0)


SETTLING = 10
"""How long :func:`settle` waits at the most, in seconds."""


async def settle(
    session: Backend,
    events: list[Event] | None = None,
    until: Callable[[list[Event]], bool] | None = None,
) -> list[Event]:
    """Events until ``until`` holds (by default, every task has finished) and nothing has
    happened for a moment; raises :class:`TimeoutError` if that takes over :data:`SETTLING`
    seconds."""
    events = [] if events is None else events

    async def pump() -> None:
        async for event in payloads(session):
            events.append(event)

    pumping = asyncio.ensure_future(pump())
    try:
        await _quiet(events, until or _finished)
        return events
    finally:
        pumping.cancel()


async def _quiet(events: list[Event], done: Callable[[list[Event]], bool]) -> None:
    """Wait until ``done`` holds for ``events`` and none has come since the event loop went
    quiet, or for 0.15 s, for :data:`SETTLING` seconds at the most."""
    async with asyncio.timeout(SETTLING):
        while True:
            seen = len(events)
            went_quiet = await quiet_within(0.15)
            if len(events) != seen:
                continue
            if done(events):
                return
            if went_quiet:  # Nothing comes by itself: look again a little later, as before.
                await asyncio.sleep(0.05)


def _finished(events: list[Event]) -> bool:
    published = boards(events)
    return bool(published) and all(t.status in FINAL_STATUSES for t in published[-1])


async def start(session: WorkspaceHost, *prompts: str) -> None:
    for prompt in prompts or ("Make it faster.",):
        await send(session, AddTask(task=TaskSpec(prompt=prompt)))
    await send(session, RunTasks())


LINT = VerificationStep(name="Lint", command=("ruff", "check"))


def checked(steps: Steps) -> Checking:
    return checking((LINT, STEP), steps)


async def outcome_of(
    session: WorkspaceHost, command: ResumeStorage | RunTasks | History
) -> list[EventEnvelope]:
    """The envelopes the session sends once ``command`` is sent, up to its outcome."""
    await send(session, command)
    sent: list[EventEnvelope] = []

    async def collect() -> None:
        async for envelope in frontend(session).events():
            sent.append(envelope)
            payload = envelope.payload
            if isinstance(payload, CommandAccepted | CommandRefused) and (
                payload.command_id == COMMAND_ID
            ):
                return

    await asyncio.wait_for(collect(), 5)
    return sent


OWNER = WorkspaceOwner(pid=42)


class FakeLock:
    """A repository's lock, held by another orbit until it's ``free``; ``failing`` makes
    taking it fail."""

    def __init__(self, *, free: bool = False) -> None:
        self.free = free
        self.held = False
        self.failing = False
        self.tries = 0

    def take(self) -> WorkspaceOwner | None:
        self.tries += 1
        if self.failing:
            raise OSError("No space left on device")
        if not self.free:
            return OWNER
        self.free, self.held = False, True
        return None

    def close(self) -> None:
        if self.held:
            self.free, self.held = True, False


def statuses(events: list[Event]) -> list[str]:
    return [t.status for t in board(events)]


LIMITS = (UsageLimit(label="Session", percent=52.0),)


class Source:
    """Returns (or raises) ``outcomes`` in turn, waiting for ``gate`` first if set; once
    they run out, a fetch never ends."""

    def __init__(self, *outcomes: UsageFetch | Exception) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0
        self.gate: asyncio.Event | None = None

    async def __call__(self) -> UsageFetch:
        self.calls += 1
        if self.gate is not None:
            await self.gate.wait()
        if not self.outcomes:
            await asyncio.Event().wait()
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def logged_with_traceback(
    records: Sequence[logging.LogRecord], message: str, *, reported: bool = True
) -> bool:
    """Whether ``message`` is among ``records`` logged as an error with its traceback, marked
    ``reported`` or, if not ``reported``, unmarked."""
    return any(
        r.levelno == logging.ERROR
        and r.getMessage() == message
        and r.exc_info is not None
        and getattr(r, "reported", False) is reported
        for r in records
    )


def local_step_images(workspace_id: str = WORKSPACE) -> StepImages:
    """Where steps run on the habitat path, for a test that gives a verifier or a set's runs
    their images itself: each in a container a fresh :class:`LocalRuntime` starts, so here, in
    its checkout, from the slice of the workspace ``workspace_id``'s habitat proven on
    :data:`~tests.local_runtime.LOCAL_SLICE_ID`, a run's own checkout only a name."""
    record = prove_habitat(workspace_id, None, ("Dockerfile",))
    site = ContainerSite(
        RunSite(LocalRuntime()), workspace_id, LOCAL_MIRROR, lambda: record, FakeCheckouts()
    )
    return StepImages(site)
