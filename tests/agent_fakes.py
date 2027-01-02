import asyncio
import functools
import itertools
import logging
import re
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
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, fields, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast, get_args
from weakref import WeakKeyDictionary

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.appeals import AppealParts, Appeals
from orbit.agent.application.bootstrap_slices import BootstrapSlices
from orbit.agent.application.check_slots import UNCAPPED, CheckSlots
from orbit.agent.application.coder_slots import CoderSeat, CoderSlots
from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.desk import AgentDesk, Agents, DeskWorkspace
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.finding_details import FindingDetails
from orbit.agent.application.gateway_link import GatewayLink
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.habitat_parts import HabitatParts, LockHold, build_habitat_parts
from orbit.agent.application.habitat_waits import HabitatWaits, WaitParts
from orbit.agent.application.handshake import Handshake, HostGreeting
from orbit.agent.application.keeper import Clock
from orbit.agent.application.landing import RecheckHold
from orbit.agent.application.lane_runner import LaneRunner, Lanes
from orbit.agent.application.lanes import OPEN_GATE, Background
from orbit.agent.application.log_writer import Failed, Overflow
from orbit.agent.application.merge_holds import MergeHolds
from orbit.agent.application.outbox import MAX_HISTORY_PAGE_BYTES, Outbox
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
    DrawSeed,
    EventLog,
    Fallback,
    HabitatRuntime,
    HostFailed,
    LaunchPlan,
    LockLeft,
    Merge,
    PageRefused,
    ProcessScanFailed,
    Publish,
    ReadFailed,
    Replay,
    Reply,
    Restore,
    ResumeFailed,
    RunSetup,
    SavedTasks,
    SessionStore,
    SetAside,
    SetupRunners,
    StepRunner,
    StorageFailed,
    StoredSession,
    StoreFailed,
    TokenCheck,
    ToolLister,
    ToolListing,
    TreeFailed,
    UsageSource,
    WriteTree,
    read_no_hidden_files,
)
from orbit.agent.application.record_moves import MoveHooks, RecordMoves
from orbit.agent.application.review_count import ReviewCount
from orbit.agent.application.review_lane import ReviewHooks, ReviewLane
from orbit.agent.application.review_trace import ReviewTracing
from orbit.agent.application.run_mounts import HandedFiles, RunMounts, RunPlace
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.schedules import ScheduleClock, Schedules
from orbit.agent.application.set_runs import SetRuns, SetSite
from orbit.agent.application.storage_halt import HaltHooks, Retry, StorageHalt
from orbit.agent.application.switcher import SessionSwitcher
from orbit.agent.application.task_trace import TaskTracing
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.tool_proxy import McpProxying
from orbit.agent.application.triggers import TriggerEngine, TriggerHooks
from orbit.agent.application.turn_containers import TurnContainers
from orbit.agent.application.turn_memory import TurnMemoryLog
from orbit.agent.application.verifier import Verification, Verifier
from orbit.agent.application.work_commands import QueuedWork, WorkCommands
from orbit.agent.application.work_lane import Beside, WorkLane
from orbit.agent.application.work_turns import WorkParts, WorkTurns
from orbit.agent.application.workspace_host import UNREGISTERED_WORKSPACE, HostParts, WorkspaceHost
from orbit.agent.domain.agent_task import Limits
from orbit.agent.domain.autopilot import NO_AUTO, AutoState
from orbit.agent.domain.background_findings import NO_FINDINGS, FindingsRead
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.checks import ConfiguredChecks, Setup
from orbit.agent.domain.commits import Commit
from orbit.agent.domain.containers import BindMount
from orbit.agent.domain.file_patches import FilePatch
from orbit.agent.domain.finding_details import (
    FindingDetail,
    FindingDetailKey,
    KeptFinding,
    KeptProof,
    find_detail_key,
)
from orbit.agent.domain.finding_list import Landing, collect_landings
from orbit.agent.domain.habitat_proofs import PROOFS_KEPT, HabitatProof
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.habitat_waits import BuilderEnding, BuilderFailed
from orbit.agent.domain.habitats import ROOT_DOCKERFILES, HabitatRecord
from orbit.agent.domain.merge_holds import AnyHold, Beneath
from orbit.agent.domain.ownership import WorkspaceOwner
from orbit.agent.domain.page_fetching import FetchedPage
from orbit.agent.domain.pairs import Contract
from orbit.agent.domain.proofs import (
    CARRIED_STATES,
    FindingKey,
    OfferedCommand,
    Proof,
    ProofFiling,
    ProofRecordState,
    StoredProof,
    find_finding_key,
    is_filed_proof,
    list_offered_commands,
)
from orbit.agent.domain.recipes import RecipeImage, drop_recipe_images, keep_recipe_image
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.registries_conf import RegistryPlan
from orbit.agent.domain.replay import (
    LogBounds,
    LogPage,
    PagedRole,
    PageLimit,
    SizedEvent,
    find_paged_role,
    in_order,
    join_page,
    keep_newest,
    measure_event,
    select_role_events,
)
from orbit.agent.domain.reports import NewReport
from orbit.agent.domain.reviews import LaneSnapshot, ReviewLimits, SuperReviewCount
from orbit.agent.domain.role_spend import RoleSpend
from orbit.agent.domain.roles import Role, RoleTools, built_in_roles
from orbit.agent.domain.runtimes import (
    CLAUDE,
    KIRO,
    Capabilities,
    Failure,
    ModelAliases,
    RuntimeRules,
    starting_with,
)
from orbit.agent.domain.scenario_history import ScenarioStep, add_steps, list_taken_steps
from orbit.agent.domain.scenarios import (
    LastRun,
    LoadedScenario,
    Scenario,
    ScenarioCommand,
    ScenarioFiles,
    StoredScenario,
)
from orbit.agent.domain.sessions import SessionRecord, Unreadable
from orbit.agent.domain.spec_folder import TrackedFile
from orbit.agent.domain.storage import StorageSettings
from orbit.agent.domain.storage_halt import FailedWrite, StorageErrorKind
from orbit.agent.domain.stray_processes import ProcessIdentity
from orbit.agent.domain.task_rows import TaskRows
from orbit.agent.domain.tools import (
    COMPLETE_TASK,
    GET_TASK,
    GIVE_UP,
    REPORT_FINDING,
    REPORT_PROGRESS,
    name_orbit_tools,
)
from orbit.agent.domain.trees import WrittenTree
from orbit.agent.domain.triggers import SetOutcome, Trigger
from orbit.agent.domain.turn_memory import TurnMemory, trim_turn_memory
from orbit.agent.domain.usage import UsageFetch, UsageUnavailable
from orbit.agent.domain.usage_limits import Outages, RuntimeStop, claude_failure
from orbit.agent.domain.usage_totals import (
    SpendFill,
    UsageRow,
    UsageTotalsData,
    find_unrecorded_spend,
    usage_totals,
)
from orbit.agent.domain.verification import (
    MAX_FALLBACK_FIXES,
    CheckSet,
    StepFailed,
    StepOutcome,
    StepPassed,
    VerificationStep,
)
from orbit.agent.external.built_in_roles import read_built_in_roles, read_run_command_advice
from orbit.agent.external.built_in_triggers import read_built_in_triggers
from orbit.agent.external.claude_cli import orbit_tool_name
from orbit.agent.external.config_file import load_checks
from orbit.agent.external.file_uploads import FileUploads
from orbit.agent.external.kiro_acp_runner import KiroAcpRunner
from orbit.agent.external.mcp_host import is_never_issued, list_every_tool
from orbit.agent.external.pypdf_reader import PypdfReader
from orbit.agent.external.runtimes import list_runtime_names
from orbit.agent.external.sqlite_log import ROLE_SCAN_ROWS
from orbit.execution import ignore_awaited, ignore_change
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
    SCENARIO_WRITER,
    STORAGE_FAILED,
    SUPER_REVIEW,
    WORK_LANE,
    AddTask,
    AgentExited,
    AgentReply,
    AgentRequest,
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
    TaskListChanged,
    TaskSpec,
    TaskState,
    TaskStatus,
    ToolCallStarted,
    TurnEndReason,
    TurnFinished,
    TurnStarted,
    Usage,
    UsageChanged,
    UsageLimit,
    VerificationChanged,
    Welcome,
    WorkspaceLevel,
    apply_list_change,
    encode,
    replace_task,
)
from orbit.protocol.attachments import AttachmentKind
from orbit.protocol.habitats import WorkRefusal
from orbit.tracing import NoTelemetry, Telemetry
from tests.habitat_fakes import FakeCheckouts, FakeIdentityStates, FakeSpecCopies
from tests.habitat_path import LOCAL_HABITATS, LOCAL_MIRROR, LOCAL_UPSTREAM, prove_habitat
from tests.local_runtime import LocalRuntime
from tests.loop_quiet import quiet_within
from tests.mcp_fakes import FakeConnector, FakeCredentials
from tests.waiting import eventually, take_a_while

Backend = WorkspaceHost | ControlPlane

ROLES = built_in_roles(
    read_built_in_roles(), {name: f"You are orbit's {name}." for name in BUILT_IN_ROLE_NAMES}
)

RUN_COMMAND_ADVICE = read_run_command_advice()


def with_orbit_tools(role: Role, tools: tuple[str, ...], **fields: object) -> Role:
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


ONE_AT_A_TIME = ReviewLimits(slots=1)

SHIPPED_TRIGGERS = read_built_in_triggers()

LENS_TRIGGERS = tuple(
    name for name, trigger in SHIPPED_TRIGGERS.items() if trigger.role in LENS_REVIEWERS
)

REVIEW = "review"

REVIEW_TEMPLATE = (
    "{title}\n\n{missing}\n\nYou may make at most {cap} suggestions.\n\n{queued}\n\n"
    "{landed_since}\n\n{diff}"
)

REVIEW_TRIGGER = Trigger(
    on="task_landed", role=REVIEWER, prompt=REVIEW_TEMPLATE, guards=("review-rounds",)
)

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
    shipped = TRIGGERS[SUPER_REVIEW]
    return {**TRIGGERS, SUPER_REVIEW: shipped.model_copy(update={"every": every})}


SCRIPTED_REVIEWERS = frozenset({REVIEWER})

URL = "http://127.0.0.1:8123/mcp"
"""Where :class:`FakeHost` serves: on a port of its own, as orbit's MCP host does, so a gateway
can relay to it."""

ROOMY_HABITAT: HabitatParts = build_habitat_parts(
    LocalRuntime(), HabitatSettings(), RegistryPlan(), LockHold.READ
)
"""Habitat parts reading a capacity no test reaches, and neither pruning nor setting registries."""

PLANE_PARTS = PlaneParts(habitat=ROOMY_HABITAT)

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


UNBOUND = "Orbit's MCP server: Can't listen on 192.0.2.1: Cannot assign requested address"


class UnboundHost(FakeHost):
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

LIMITED_RUNTIME = "lite"

LIMITED = Capabilities(
    resume=False,
    usage=False,
    max_turns=False,
    workspace_levels=frozenset({"read"}),
    web=True,
    effort=frozenset(),
    attachments=frozenset({"text"}),
)

KNOWN_CAPABILITIES = {CLAUDE: EVERYTHING, LIMITED_RUNTIME: LIMITED}

CLAUDE_MODELS = ModelAliases(
    CLAUDE,
    {"fable": "fable", "opus": "opus", "sonnet": "sonnet", "haiku": "haiku"},
    starting_with("claude-"),
)

KIRO_MODELS = ModelAliases(
    KIRO,
    {"auto": "auto", "sonnet": "claude-sonnet-4.5", "haiku": "claude-haiku-4.5"},
    KiroAcpRunner.full_model_ids,
)

KNOWN_RULES = RuntimeRules(KNOWN_CAPABILITIES, {CLAUDE: CLAUDE_MODELS})


class ScriptedLauncher:
    """Each launch plays the next script as the agent, of ``reviewers`` for the reviewer's agents,
    of ``writers`` for the scenario writer's, :func:`writes_nothing` once out, else of
    ``scripts``, and ``converse()`` plays ``planner_turns``. Its other lists (``usages``,
    ``tool_calls``, ``streams``, ``turn_errors``, ``resume_errors``, ``stopped_usages`` and the
    ``planner_`` ones) are used up from the front, a launch or a turn at a time, and give none once
    out. A script that raises, or is cancelled, finishes its turn with the next of
    ``stopped_usages`` first, as Claude's runner reports what a process it lost spent."""

    def __init__(self, host: FakeHost, *scripts: Script, reviewers: Sequence[Script] = ()) -> None:
        self.host = host
        self.capabilities = EVERYTHING
        self.orbit_tools = name_orbit_tools(orbit_tool_name)
        self.read_only_tools: tuple[str, ...] = ()
        self.failures: dict[str, Failure] = {}
        self.scripts = list(scripts)
        self.reviewers = list(reviewers)
        self.writers: list[Script] = []
        self.launches: list[AgentLaunch] = []
        self.planner_turns: list[Script] = []
        self.planner_replies: list[str] = []
        self.planner_streams: list[tuple[Event, ...]] = []
        self.planner_usages: list[Usage] = []
        self.planner_errors: list[str] = []
        self.planner_afters: list[Callable[[], Awaitable[None]]] = []
        self.usages: list[tuple[Usage, ...]] = []
        self.stopped_usages: list[Usage] = []
        self.tool_calls: list[tuple[str, ...]] = []
        self.streams: list[tuple[Event, ...]] = []
        self.turn_errors: list[str] = []
        self.conversations: dict[str, str] = {}
        self.resumed: list[str | None] = []
        self.resumes: list[AgentLaunch] = []
        self.resume_errors: list[str] = []

    async def run_agent(self, launch: AgentLaunch) -> AsyncIterator[Event]:
        """The next script, played as the agent, starting the conversation
        ``conversation-<agent id>`` that :meth:`resume_agent` carries on."""
        self.launches.append(launch)
        self.conversations[launch.agent.id] = f"conversation-{launch.agent.id}"
        async for event in self._report_stops(launch.agent.id, launch.agent.id, self._play(launch)):
            yield event

    async def resume_agent(self, launch: AgentLaunch) -> AsyncIterator[Event]:
        """The next script, played as the agent carrying on its conversation, raising the next
        of ``resume_errors`` as :class:`ResumeFailed` instead, or when it has no conversation."""
        self.resumes.append(launch)
        if self.resume_errors:
            raise ResumeFailed(self.resume_errors.pop(0))
        if launch.agent.id not in self.conversations:
            raise ResumeFailed(f"No conversation found for {launch.agent.id}")
        async for event in self._report_stops(launch.agent.id, launch.agent.id, self._play(launch)):
            yield event

    async def _play(self, launch: AgentLaunch) -> AsyncIterator[Event]:
        agent = launch.agent
        script = self._choose_script(agent.role)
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

    async def _report_stops(
        self, turn_id: str, agent_id: str, events: AsyncIterator[Event]
    ) -> AsyncIterator[Event]:
        try:
            async for event in events:
                yield event
        except asyncio.CancelledError:
            for event in self._stop(turn_id, agent_id, "cancelled"):
                yield event
            raise
        except Exception:
            for event in self._stop(turn_id, agent_id, "error"):
                yield event
            raise

    def _stop(self, turn_id: str, agent_id: str, reason: TurnEndReason) -> list[Event]:
        if not self.stopped_usages:
            return []
        usage = self.stopped_usages.pop(0)
        return [TurnFinished(turn_id=turn_id, reason=reason, agent_id=agent_id, usage=usage)]

    def _choose_script(self, role: str) -> Script:
        if role in SCRIPTED_REVIEWERS:
            return self.reviewers.pop(0)
        if role == SCENARIO_WRITER:
            return self.writers.pop(0) if self.writers else writes_nothing
        return self.scripts.pop(0)

    def _opening(self, agent_id: str) -> list[Event]:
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
        return {".fake/settings.json": f'{{"url": "{launch.url}"}}\n'}

    def _turn_opening(self, turn_id: str, agent_id: str) -> list[Event]:
        replies = [self.planner_replies.pop(0)] if self.planner_replies else []
        return [
            TurnStarted(turn_id=turn_id, agent_id=agent_id),
            *(AssistantMessage(turn_id=turn_id, text=text, agent_id=agent_id) for text in replies),
            *(self.planner_streams.pop(0) if self.planner_streams else ()),
        ]

    async def converse(self, turn_id: str, launch: AgentLaunch) -> AsyncIterator[Event]:
        """A turn of the next planner script, starting the conversation ``conversation-<agent id>``
        unless it carries one on."""
        async for event in self._report_stops(
            turn_id, launch.agent.id, self._converse(turn_id, launch)
        ):
            yield event

    async def _converse(self, turn_id: str, launch: AgentLaunch) -> AsyncIterator[Event]:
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
    return StepPassed(output) if passed else StepFailed(output)


class RecheckBinds:
    """Binds and proofs for a landing's rechecks that are only noted: the checkout each recheck is
    for in :attr:`entered`, and again in :attr:`left` once it ends, and whether the work beneath was
    kept in :attr:`beneath`; a ``failure`` is raised on entering instead."""

    def __init__(
        self,
        binds: tuple[BindMount, ...] = (),
        proofs: tuple[StoredProof, ...] = (),
        failure: Exception | None = None,
    ) -> None:
        self.binds = binds
        self.proofs = proofs
        self.failure = failure
        self.entered: list[str] = []
        self.left: list[str] = []
        self.beneath: list[Beneath] = []

    @asynccontextmanager
    async def __call__(self, checkout: str, beneath: Beneath) -> AsyncIterator[RecheckHold]:
        if self.failure is not None:
            raise self.failure
        self.entered.append(checkout)
        self.beneath.append(beneath)
        try:
            yield RecheckHold(self.binds, self.proofs)
        finally:
            self.left.append(checkout)


class Steps:
    """A step runner whose runs pass, fail or come out as the next of ``results`` says, recording
    each run."""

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


class Ticks:
    """A clock that starts at :data:`START` and moves a minute on each time it's read."""

    def __init__(self) -> None:
        self.reads = 0

    def __call__(self) -> datetime:
        self.reads += 1
        return START + timedelta(minutes=self.reads - 1)


HALTED = "The session is halted."


class FakeAutoHolder:
    def __init__(self) -> None:
        self.restored: list[AutoState] = []

    @property
    def state(self) -> AutoState:
        return self.restored[-1] if self.restored else NO_AUTO

    def restore(self, state: AutoState) -> None:
        self.restored.append(state)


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


@dataclass
class FakeBooks:
    """A session's spending and launches for usage accounting: the agents ``launches`` maps and
    the role each role's consultations are asked by in ``askers``; it logs in ``log`` each row
    recorded, event published and change told of."""

    spent: Usage = field(default_factory=Usage)
    spend: RoleSpend = field(default_factory=RoleSpend)
    launches: dict[str, LaunchPlan] = field(default_factory=dict)
    askers: dict[str, str] = field(default_factory=dict)
    log: list[object] = field(default_factory=list)

    def launched(self, agent_id: str | None) -> LaunchPlan | None:
        return None if agent_id is None else self.launches.get(agent_id)

    def asker(self, role: str) -> str | None:
        return self.askers.get(role)

    def record(
        self, workspace_id: str, session_id: str, launch: LaunchPlan | None, usage: Usage
    ) -> None:
        agent_id = None if launch is None else launch.agent.id
        self.log.append(("recorded", workspace_id, session_id, agent_id, usage))

    async def publish(self, event: Event) -> None:
        self.log.append(event)

    def changed(self) -> None:
        self.log.append("changed")


class FakeLedger:
    """A usage ledger in memory: the ``rows`` recorded, oldest first; while ``failure`` is set,
    recording and filling fail with it."""

    def __init__(self) -> None:
        self.rows: list[UsageRow] = []
        self.failure: str | None = None

    async def record(self, row: UsageRow) -> None:
        if self.failure is not None:
            raise StoreFailed(self.failure)
        self.rows.append(row)

    async def fill_spend(self, fill: SpendFill) -> UsageRow | None:
        if self.failure is not None:
            raise StoreFailed(self.failure)
        mine = (fill.workspace_id, fill.session_id)
        recorded = [row.usage for row in self.rows if (row.workspace_id, row.session_id) == mine]
        unrecorded = find_unrecorded_spend(fill, sum(recorded, Usage()))
        if unrecorded is not None:
            self.rows.append(unrecorded)
        return unrecorded

    async def read_usage_totals(self, today_start: datetime) -> UsageTotalsData:
        return usage_totals({}, {})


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
        await take_a_while()
        self.files.setdefault(session_id, []).extend(envelopes)
        return self.path(session_id)

    async def remove(self, session_id: str) -> None:
        self.files.pop(session_id, None)


def catch_overflow(fallback: Fallback | None = None, failed: Failed = ignore_change) -> Overflow:
    return Overflow(FakeFallback() if fallback is None else fallback, failed)


WHOLE = StorageSettings(tool_output_kb=0, session_log_mb=0)


def outbox_for(
    open_session: Callable[[], str], log: EventLog, storage: StorageSettings = WHOLE
) -> Outbox:
    return Outbox(open_session, log, storage, catch_overflow())


def _cut_to_millisecond(when: datetime) -> datetime:
    return when.replace(microsecond=when.microsecond // 1000 * 1000)


def _is_active_after(record: SessionRecord, active_after: datetime | None) -> bool:
    return active_after is None or _cut_to_millisecond(record.last_active) >= _cut_to_millisecond(
        active_after
    )


ProofRead = Literal["kept", "path", "offered", "newest"]
"""Which of a session's proofs a store read: the paths of those kept, those holding a path, the
commands they offer, or the newest of given findings'."""


def _keep_proof(proof: Proof) -> KeptProof:
    return KeptProof(
        proof.kind,
        dict(proof.files),
        proof.command,
        proof.output,
        proof.state,
        "with_hidden_variant" if proof.hidden else "without_hidden_variant",
    )


class FakeStore:
    """Saved sessions, their events and the workspace's records kept in memory, each save, append,
    trim and lock noted in its public list, though no event is trimmed: tests of trimming use the
    real store. Each ``_failure`` attribute, while set, is the error its operation raises (as
    :class:`ReadFailed` for reads), each ``on_`` hook, if set, is awaited as its operation
    happens, and ``measure`` gives the size each event is logged with; ``proof_task_store_failure``
    is raised by listing a task's proofs as a :class:`StoreFailed`, and ``proof_state_failures``
    maps the proof ids whose state can't be set to the error each raises; ``scenario_failure``
    is raised by adding, updating or saving the files or output of a scenario as a
    :class:`StorageFailed`, as the database's are, and ``scenario_output_failure`` only by saving
    outputs; ``scenario_files`` keeps each scenario's files and command apart from its state,
    whose ``writing`` is read from them, as the database does, ``scenario_outputs`` each one's
    last output and seed, and ``scenario_output_writes`` the outputs each save of outputs
    changed, one entry per call, as ``scenario_state_writes`` keeps the ids each update of
    several scenarios' states changed, ``scenario_steps`` each one's history, added to as
    the database adds to it, and ``scenario_loads`` the id each load of a scenario with its files
    asked for; ``finding_details`` keeps each finding's detail by its key,
    ``finding_detail_writes`` the details each save of them held, one entry per call, and
    ``finding_details_failure`` is raised by that save as a :class:`StorageFailed`, as the
    database's are, keeping none. A session in ``broken`` has both its record and its tasks
    unreadable."""

    def __init__(self, count: int = 0, workspace_id: str = "w1") -> None:
        self.workspace_id = workspace_id
        self.saved: list[SessionRecord] = []
        self.locked: set[str] = set()
        self.released: list[str] = []
        self.count = SuperReviewCount(count)
        self.counts: list[SuperReviewCount] = []
        self.failure: str | None = None
        self.count_failure: str | None = None
        self.count_load_failure: str | None = None
        self.count_yields: list[int] = []
        self.free = True
        self.lock_failure: str | None = None
        self.elsewhere: set[str] = set()
        self.broken: dict[str, str] = {}
        self.deleted: list[str] = []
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
        self.measure: Callable[[EventEnvelope], int] = measure_event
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
        self.holds_saved: list[tuple[AnyHold, ...]] = []
        self.holds_failure: str | None = None
        self.holds_load_failure: str | None = None
        self.finding_proof_failure: str | None = None
        self.proof_task_failure: str | None = None
        self.proof_state_failure: str | None = None
        self.proof_state_failures: dict[int, str] = {}
        self.proof_hidden_failure: str | None = None
        self.proof_task_gate: asyncio.Event | None = None
        self.proof_task_writes = 0
        self.proof_task_read_failure: str | None = None
        self.proofs_read_failure: str | None = None
        self.offered_read_failure: str | None = None
        self.proof_reads: list[ProofRead] = []
        self.proof_task_store_failure: str | None = None
        self.reports_kept: dict[int, NewReport] = {}
        self.last_report_id = 0
        self.habitat_kept: HabitatRecord | None = None
        self.habitat_failure: str | None = None
        self.proofs_kept: list[HabitatProof] = []
        self.last_proof_id = 0
        self.recipe_images: tuple[RecipeImage, ...] = ()
        self.recipe_image_failure: str | None = None
        self.recipe_image_read_failure: str | None = None
        self.recipe_image_delete_failure: str | None = None
        self.finding_proofs: dict[int, Proof] = {}
        self.last_finding_proof_id = 0
        self.scenarios: dict[int, Scenario] = {}
        self.scenario_files: dict[int, ScenarioFiles] = {}
        self.scenario_outputs: dict[int, LastRun] = {}
        self.scenario_steps: dict[int, tuple[ScenarioStep, ...]] = {}
        self.last_scenario_id = 0
        self.scenario_failure: str | None = None
        self.scenario_output_failure: str | None = None
        self.scenario_output_writes: list[dict[int, LastRun | None]] = []
        self.scenario_state_writes: list[frozenset[int]] = []
        self.scenario_read_failure: str | None = None
        self.scenario_loads: list[int] = []
        self.finding_details: dict[FindingDetailKey, FindingDetail] = {}
        self.finding_detail_writes: list[tuple[FindingDetail, ...]] = []
        self.finding_details_failure: str | None = None
        self.finding_read_failure: str | None = None
        self.fired: dict[str, datetime] = {}
        self.fired_saved: list[dict[str, datetime]] = []
        self.fired_failure: str | None = None
        self.fired_load_failure: str | None = None
        self.task_states_listed: list[str] = []
        self.turn_memory: tuple[TurnMemory, ...] = ()
        self.turn_memory_failure: str | None = None
        self.turn_memory_kept: int | None = None
        self.turn_memory_read_failure: str | None = None

    @property
    def last(self) -> SessionRecord:
        return self.saved[-1]

    async def save(self, record: SessionRecord, changed: TaskRows | None = None) -> None:
        if self.failure is not None:
            raise StoreFailed(self.failure)
        await take_a_while()
        self.saved.append(record)
        self.changes.append(changed)

    async def load(self, session_id: str) -> SessionRecord | Unreadable:
        if self.load_failure is not None:
            return Unreadable(self.load_failure)
        if session_id in self.broken:
            return Unreadable(self.broken[session_id])
        found = [r for r in self.saved if r.id == session_id]
        return found[-1] if found else Unreadable("it doesn't exist")

    async def list_sessions(self, only: str | None = None) -> list[StoredSession]:
        if self.list_failure is not None:
            raise self.list_failure
        listed = self.list_stored()
        if self.on_list is not None:
            await self.on_list()
        return [each for each in listed if only in (None, each.id)]

    async def list_task_states(
        self, excluding: str, active_after: datetime | None
    ) -> list[SavedTasks]:
        if self.list_failure is not None:
            raise self.list_failure
        listed = [
            saved
            for saved in self._list_tasks(active_after)
            if saved.tasks and saved.id != excluding
        ]
        self.task_states_listed.extend(saved.id for saved in listed)
        return listed

    async def list_landings(self, excluding: str, prefix: str) -> list[Landing]:
        if self.list_failure is not None:
            raise self.list_failure
        latest = {r.id: r.tasks for r in self.saved if r.id not in (excluding, *self.broken)}
        landings = collect_landings(sorted(latest.items()))
        return [landing for landing in landings if landing.commit.startswith(prefix)]

    def _list_tasks(self, active_after: datetime | None) -> list[SavedTasks]:
        records = {r.id: r for r in self.saved}
        latest: dict[str, tuple[TaskState, ...] | Unreadable] = {
            i: r.tasks for i, r in records.items() if _is_active_after(r, active_after)
        }
        latest |= {i: Unreadable(reason) for i, reason in self.broken.items()}
        return [SavedTasks(i, tasks) for i, tasks in sorted(latest.items())]

    def list_stored(self) -> list[StoredSession]:
        latest: dict[str, SessionRecord | Unreadable] = {r.id: r for r in self.saved}
        latest |= {i: Unreadable(reason) for i, reason in self.broken.items()}
        return [StoredSession(i, r, i in self.elsewhere) for i, r in sorted(latest.items())]

    async def delete(self, session_id: str) -> None:
        if self.on_delete is not None:
            await self.on_delete()
        if self.delete_failure is not None:
            raise StoreFailed(self.delete_failure)
        self.deleted.append(session_id)
        self.saved = [r for r in self.saved if r.id != session_id]
        self._forget_proofs(session_id)
        self._forget_finding_details(session_id)
        self._forget_scenarios(session_id)
        self._forget_log(session_id)
        if self.lock_left is not None:
            raise LockLeft(self.lock_left)
        self.locked.discard(session_id)

    def _forget_proofs(self, session_id: str) -> None:
        self.finding_proofs = {
            proof_id: proof
            for proof_id, proof in self.finding_proofs.items()
            if proof.session_id != session_id
        }

    def _forget_finding_details(self, session_id: str) -> None:
        self.finding_details = {
            key: detail
            for key, detail in self.finding_details.items()
            if detail.session_id != session_id
        }

    def _forget_scenarios(self, session_id: str) -> None:
        self.scenarios = {
            scenario_id: scenario
            for scenario_id, scenario in self.scenarios.items()
            if scenario.session_id != session_id
        }
        self.scenario_files = self._keep_held(self.scenario_files)
        self.scenario_steps = self._keep_held(self.scenario_steps)
        self._forget_scenario_outputs()

    def _forget_scenario_outputs(self) -> None:
        self.scenario_outputs = self._keep_held(self.scenario_outputs)

    def _keep_held[V](self, kept: Mapping[int, V]) -> dict[int, V]:
        return {
            scenario_id: value
            for scenario_id, value in kept.items()
            if scenario_id in self.scenarios
        }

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
        await take_a_while()
        return self.max_seq()

    async def reserve(self, seq: int) -> None:
        if self.reserve_failure is not None:
            raise StoreFailed(self.reserve_failure)
        await take_a_while()
        self.reservations.append(seq)

    async def append(self, session_id: str, envelopes: Sequence[EventEnvelope]) -> int:
        if self.append_failure is not None:
            raise StoreFailed(self.append_failure)
        await take_a_while()
        self.appends.append((session_id, list(envelopes)))
        stored = {envelope.seq for envelope in self.logged}
        added = [envelope for envelope in envelopes if envelope.seq not in stored]
        self.logged += added
        return len(added)

    async def read_recent_events(self, session_id: str, limit: PageLimit) -> list[SizedEvent]:
        if self.on_recent is not None:
            await self.on_recent(session_id)
        logged = await self._read_logged()
        mine = [envelope for envelope in logged if envelope.session == session_id]
        return self._size(keep_newest(self._size(mine), [], limit))

    async def read_events_before(
        self, session_id: str, before_seq: int, limit: PageLimit, role: PagedRole | None = None
    ) -> LogPage[SizedEvent]:
        logged = [e for e in await self._read_logged() if e.session == session_id]
        scanned, resume = self._scan(logged, before_seq, role)
        sized = LogPage(tuple(self._size(self._of_role(scanned, role))), resume)
        page = join_page(sized, [], before_seq, limit)
        return LogPage(tuple(self._size(page.events)), page.resume_seq)

    def _size(self, envelopes: Sequence[EventEnvelope]) -> list[SizedEvent]:
        return [SizedEvent(envelope, self.measure(envelope)) for envelope in envelopes]

    @staticmethod
    def _scan(
        logged: list[EventEnvelope], before_seq: int, role: PagedRole | None
    ) -> tuple[list[EventEnvelope], int | None]:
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
        scanned = before[-ROLE_SCAN_ROWS:]
        unread = len(scanned) == ROLE_SCAN_ROWS and scanned[0].seq > first_seq
        return scanned, scanned[0].seq if unread else None

    async def read_role(self, session_id: str, role: str) -> PagedRole:
        logged = await self._read_logged()
        return find_paged_role([e for e in logged if e.session == session_id], role)

    @staticmethod
    def _of_role(logged: list[EventEnvelope], role: PagedRole | None) -> list[EventEnvelope]:
        if role is None:
            return logged
        return select_role_events(logged, role.name, role.agent_ids)

    async def read_events_after(self, session_id: str, after_seq: int) -> list[EventEnvelope]:
        self._fail(self.after_failure)
        logged = await self._read_logged()
        return [e for e in logged if e.session == session_id and e.seq > after_seq]

    async def read_log_bounds(self, session_id: str, since: int) -> LogBounds:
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
        self._fail(failure)
        await asyncio.sleep(0)

    @staticmethod
    def _fail(failure: str | None) -> None:
        if failure is not None:
            raise ReadFailed(failure)

    async def _read_logged(self) -> list[EventEnvelope]:
        """The events logged, the one source every log read computes from, for a subclass to
        change."""
        await asyncio.sleep(0)
        return list(self.logged)

    async def trim(self, session_id: str, limit: int, target: int) -> None:
        self.trims.append((session_id, limit, target))

    async def is_trimmed(self, session_id: str) -> bool:
        return session_id in self.trimmed_logs

    def log_size(self) -> int:
        return sum(len(encode(envelope).encode()) for envelope in self.logged)

    async def forget(self, session_id: str) -> None:
        if self.forget_failure is not None:
            raise StoreFailed(self.forget_failure)
        self.forgotten.append(session_id)
        self._forget_log(session_id)

    def _forget_log(self, session_id: str) -> None:
        dropped = [envelope.seq for envelope in self.logged if envelope.session == session_id]
        self.forgotten_seq = max([self.forgotten_seq, *dropped])
        self.seq = max([self.seq, *dropped])
        self.logged = [envelope for envelope in self.logged if envelope.session != session_id]

    async def load_review_count(self) -> SuperReviewCount:
        if self.count_load_failure is not None:
            raise StoreFailed(self.count_load_failure)
        return self.count

    async def save_review_count(self, count: SuperReviewCount) -> None:
        if self.count_failure is not None:
            raise StoreFailed(self.count_failure)
        for _ in range(self.count_yields.pop(0) if self.count_yields else 0):
            await take_a_while()
        self.count = count
        self.counts.append(count)

    async def load_fired_times(self) -> dict[str, datetime]:
        await self._read(self.fired_load_failure)
        return dict(self.fired)

    async def save_fired_times(self, fired: Mapping[str, datetime]) -> None:
        if self.fired_failure is not None:
            raise StoreFailed(self.fired_failure)
        await take_a_while()
        self.fired = dict(fired)
        self.fired_saved.append(self.fired)

    async def load_merge_holds(self) -> tuple[AnyHold, ...]:
        await self._read(self.holds_load_failure)
        return self.holds

    async def save_merge_holds(self, holds: Sequence[AnyHold]) -> None:
        if self.holds_failure is not None:
            raise StoreFailed(self.holds_failure)
        await take_a_while()
        self.holds = tuple(holds)
        self.holds_saved.append(self.holds)

    async def load_record_moves(self) -> dict[str, str]:
        await self._read(self.moves_load_failure)
        return dict(self.moves)

    async def save_record_moves(self, moves: Mapping[str, str]) -> None:
        if self.moves_failure is not None:
            raise StoreFailed(self.moves_failure)
        await take_a_while()
        self.moves |= moves

    async def save_report(self, report: NewReport) -> int:
        await take_a_while()
        self.last_report_id += 1
        report_id = self.last_report_id
        self.reports_kept[report_id] = report
        return report_id

    async def list_reports(self) -> list[ReportSummary]:
        await self._read(None)
        return [
            ReportSummary(id=report_id, title=kept.title, author=kept.author, time=kept.at)
            for report_id, kept in sorted(self.reports_kept.items(), reverse=True)
        ]

    async def load_report(self, report_id: int) -> ReportShown | None:
        await self._read(None)
        kept = self.reports_kept.get(report_id)
        if kept is None:
            return None
        return ReportShown(
            id=report_id, title=kept.title, body=kept.body, author=kept.author, time=kept.at
        )

    async def delete_report(self, report_id: int) -> bool:
        await take_a_while()
        return self.reports_kept.pop(report_id, None) is not None

    async def load_habitat(self) -> HabitatRecord | None:
        await self._read(None)
        return self.habitat_kept

    async def save_habitat(self, record: HabitatRecord) -> None:
        await take_a_while()
        if self.habitat_failure is not None:
            raise StoreFailed(self.habitat_failure)
        if record.workspace_id != self.workspace_id:
            raise StoreFailed(
                f"Won't save the habitat of the workspace {record.workspace_id} as the"
                f" workspace {self.workspace_id}'s"
            )
        self.habitat_kept = record

    async def record_turn_memory(self, memory: TurnMemory, kept: int) -> None:
        await take_a_while()
        if self.turn_memory_failure is not None:
            raise StoreFailed(self.turn_memory_failure)
        self.turn_memory_kept = kept
        self.turn_memory = trim_turn_memory((*self.turn_memory, memory), memory.workspace_id, kept)

    async def list_turn_memory(self, workspace_ids: Collection[str]) -> list[TurnMemory]:
        await take_a_while()
        if self.turn_memory_read_failure is not None:
            raise ReadFailed(self.turn_memory_read_failure)
        return [memory for memory in self.turn_memory if memory.workspace_id in workspace_ids]

    async def save_habitat_proof(self, proof: HabitatProof) -> int:
        await take_a_while()
        self.last_proof_id += 1
        self.proofs_kept = [*self.proofs_kept, proof][-PROOFS_KEPT:]
        return self.last_proof_id

    async def save_recipe_image(self, image: RecipeImage) -> None:
        await take_a_while()
        if self.recipe_image_failure is not None:
            raise StoreFailed(self.recipe_image_failure)
        self.recipe_images = keep_recipe_image(self.recipe_images, image)

    async def list_recipe_images(self) -> list[RecipeImage]:
        await take_a_while()
        if self.recipe_image_read_failure is not None:
            raise ReadFailed(self.recipe_image_read_failure)
        return list(self.recipe_images)

    async def delete_recipe_images(self, names: Collection[str]) -> None:
        await take_a_while()
        if self.recipe_image_delete_failure is not None:
            raise StoreFailed(self.recipe_image_delete_failure)
        self.recipe_images = drop_recipe_images(self.recipe_images, names)

    async def save_proof(self, proof: Proof) -> int:
        await take_a_while()
        if self.finding_proof_failure is not None:
            raise StoreFailed(self.finding_proof_failure)
        proof_id = self.last_finding_proof_id + 1
        self.last_finding_proof_id = proof_id
        self.finding_proofs[proof_id] = proof
        return proof_id

    async def load_proof(self, proof_id: int) -> StoredProof | None:
        await self._read(None)
        kept = self.finding_proofs.get(proof_id)
        return None if kept is None else StoredProof(id=proof_id, proof=kept)

    async def list_kept_proof_paths(self, session_id: str) -> list[str]:
        self.proof_reads.append("kept")
        return [
            path
            for stored in await self._list_session_proofs(session_id)
            if stored.proof.state in CARRIED_STATES
            for path in stored.proof.files
        ]

    async def list_path_proofs(self, session_id: str, path: str) -> list[StoredProof]:
        self.proof_reads.append("path")
        return [
            stored
            for stored in await self._list_session_proofs(session_id)
            if path in stored.proof.files
        ]

    async def _list_session_proofs(self, session_id: str) -> list[StoredProof]:
        await self._read(self.proofs_read_failure)
        return [
            StoredProof(id=proof_id, proof=kept)
            for proof_id, kept in sorted(self.finding_proofs.items())
            if kept.session_id == session_id
        ]

    async def list_offered_commands(self, session_id: str) -> list[OfferedCommand]:
        self.proof_reads.append("offered")
        self._fail(self.offered_read_failure)
        carried = [
            stored
            for stored in await self._list_session_proofs(session_id)
            if stored.proof.state in CARRIED_STATES
        ]
        return list(list_offered_commands(carried))

    async def list_newest_proofs(
        self, session_id: str, findings: Collection[FindingKey]
    ) -> list[StoredProof]:
        self.proof_reads.append("newest")
        newest = {
            find_finding_key(stored.proof): stored
            for stored in await self._list_session_proofs(session_id)
        }
        return sorted(
            (stored for key, stored in newest.items() if key in findings),
            key=lambda stored: stored.id,
        )

    async def save_finding_details(self, details: Sequence[FindingDetail]) -> None:
        await take_a_while()
        self._fail_storage(self.finding_details_failure)
        self.finding_detail_writes.append(tuple(details))
        self.finding_details |= {find_detail_key(detail): detail for detail in details}

    async def load_finding(self, session_id: str, task_id: str, finding: str) -> KeptFinding | None:
        await self._read(self.finding_read_failure)
        detail = self.finding_details.get((session_id, task_id, finding))
        if detail is None:
            return None
        proofs = [
            proof
            for _, proof in sorted(self.finding_proofs.items())
            if proof.session_id == session_id
            and find_finding_key(proof) == (detail.review, finding)
        ]
        return KeptFinding(detail, _keep_proof(proofs[-1]) if proofs else None)

    async def set_proof_state(self, proof_id: int, state: ProofRecordState) -> bool:
        await take_a_while()
        failure = self.proof_state_failure or self.proof_state_failures.get(proof_id)
        if failure is not None:
            raise StoreFailed(failure)
        kept = self.finding_proofs.get(proof_id)
        if kept is None:
            return False
        self.finding_proofs[proof_id] = replace(kept, state=state)
        return True

    async def set_proof_hidden(self, proof_id: int, hidden: Mapping[str, str]) -> bool:
        await take_a_while()
        if self.proof_hidden_failure is not None:
            raise StoreFailed(self.proof_hidden_failure)
        kept = self.finding_proofs.get(proof_id)
        if kept is None:
            return False
        self.finding_proofs[proof_id] = replace(kept, hidden=dict(hidden))
        return True

    async def give_proofs_task(self, filing: ProofFiling) -> int:
        self.proof_task_writes += 1
        await take_a_while()
        if self.proof_task_gate is not None:
            await self.proof_task_gate.wait()
        if self.proof_task_failure is not None:
            raise StoreFailed(self.proof_task_failure)
        given = {
            proof_id: replace(kept, task=filing.task)
            for proof_id, kept in self.finding_proofs.items()
            if is_filed_proof(kept, filing)
        }
        self.finding_proofs.update(given)
        return len(given)

    async def list_task_proofs(
        self, session_id: str, task_ids: Collection[str]
    ) -> list[StoredProof]:
        await self._read(self.proof_task_read_failure)
        if self.proof_task_store_failure is not None:
            raise StoreFailed(self.proof_task_store_failure)
        return [
            StoredProof(id=proof_id, proof=kept)
            for proof_id, kept in sorted(self.finding_proofs.items())
            if kept.session_id == session_id
            and kept.task in task_ids
            and kept.state in CARRIED_STATES
        ]

    async def add_scenario(self, scenario: Scenario, steps: Sequence[ScenarioStep] = ()) -> int:
        await take_a_while()
        self._fail_scenario_write()
        scenario_id = self.last_scenario_id + 1
        self.last_scenario_id = scenario_id
        self.scenarios[scenario_id] = scenario
        self._add_steps(scenario_id, steps)
        return scenario_id

    async def update_scenario(self, stored: StoredScenario) -> bool:
        await take_a_while()
        self._fail_scenario_write()
        return self._set_scenario(stored)

    async def update_scenarios(self, changed: Collection[StoredScenario]) -> frozenset[int]:
        await take_a_while()
        self._fail_scenario_write()
        had = {stored.id: stored for stored in changed if self._has_scenario(stored)}
        written = {
            key: stored.scenario
            for key, stored in had.items()
            if self.scenarios[key] != stored.scenario
        }
        self.scenarios.update(written)
        for stored in had.values():
            self._add_steps(stored.id, list_taken_steps(stored))
        self.scenario_state_writes.append(frozenset(written))
        return frozenset(had)

    async def save_scenario_files(self, stored: StoredScenario, written: ScenarioFiles) -> bool:
        await take_a_while()
        self._fail_scenario_write()
        if not self._set_scenario(stored):
            return False
        self.scenario_files[stored.id] = written
        return True

    async def add_scenario_steps(self, scenario_id: int, steps: Sequence[ScenarioStep]) -> bool:
        await take_a_while()
        self._fail_scenario_write()
        if scenario_id not in self.scenarios:
            return False
        self._add_steps(scenario_id, steps)
        return True

    async def list_scenario_steps(
        self, session_id: str, scenario_id: int
    ) -> tuple[ScenarioStep, ...]:
        await self._read(self.scenario_read_failure)
        kept = self.scenarios.get(scenario_id)
        if kept is None or kept.session_id != session_id:
            return ()
        return self.scenario_steps.get(scenario_id, ())

    def _add_steps(self, scenario_id: int, steps: Sequence[ScenarioStep]) -> None:
        self.scenario_steps[scenario_id] = add_steps(
            self.scenario_steps.get(scenario_id, ()), steps
        )

    def _set_scenario(self, stored: StoredScenario) -> bool:
        if not self._has_scenario(stored):
            return False
        self.scenarios[stored.id] = stored.scenario
        self._add_steps(stored.id, list_taken_steps(stored))
        return True

    def _has_scenario(self, stored: StoredScenario) -> bool:
        kept = self.scenarios.get(stored.id)
        return kept is not None and kept.session_id == stored.scenario.session_id

    async def save_scenario_outputs(self, outputs: Mapping[int, LastRun | None]) -> int:
        await take_a_while()
        self._fail_scenario_write()
        self._fail_storage(self.scenario_output_failure)
        changed = self._find_changed_outputs(outputs)
        kept = {key: last for key, last in self.scenario_outputs.items() if key not in changed}
        saved = {key: last for key, last in changed.items() if last is not None}
        self.scenario_outputs = {**kept, **saved}
        self.scenario_output_writes.append(changed)
        return len(changed)

    def _find_changed_outputs(
        self, outputs: Mapping[int, LastRun | None]
    ) -> dict[int, LastRun | None]:
        return {
            scenario_id: output
            for scenario_id, output in outputs.items()
            if scenario_id in self.scenarios and self.scenario_outputs.get(scenario_id) != output
        }

    async def load_scenario(self, scenario_id: int) -> LoadedScenario | None:
        self.scenario_loads.append(scenario_id)
        await self._read(self.scenario_read_failure)
        if scenario_id not in self.scenarios:
            return None
        stored = self._hold_scenario(scenario_id)
        written = self._find_scenario_files(scenario_id)
        last = self.scenario_outputs.get(scenario_id)
        if last is None:
            return LoadedScenario(stored, written)
        return LoadedScenario(stored, written, last.output, last.seed)

    async def read_scenario_commands(
        self, scenario_ids: Collection[int]
    ) -> tuple[ScenarioCommand, ...]:
        await self._read(self.scenario_read_failure)
        return tuple(
            ScenarioCommand(
                self._hold_scenario(scenario_id), self._find_scenario_files(scenario_id).command
            )
            for scenario_id in sorted(self.scenarios)
            if scenario_id in scenario_ids
        )

    async def list_scenarios(self, session_id: str) -> tuple[StoredScenario, ...]:
        await self._read(self.scenario_read_failure)
        return tuple(
            self._hold_scenario(scenario_id)
            for scenario_id, kept in sorted(self.scenarios.items())
            if kept.session_id == session_id
        )

    def _find_scenario_files(self, scenario_id: int) -> ScenarioFiles:
        return self.scenario_files.get(scenario_id, ScenarioFiles({}, ()))

    def _hold_scenario(self, scenario_id: int) -> StoredScenario:
        return StoredScenario(scenario_id, self.scenarios[scenario_id])

    def _fail_scenario_write(self) -> None:
        self._fail_storage(self.scenario_failure)

    @staticmethod
    def _fail_storage(failure: str | None) -> None:
        if failure is not None:
            raise StorageFailed(failure, "orbit.db", failure, StorageErrorKind.UNKNOWN)


class FakeBackgroundFindings:
    """The keys each background set reported, with when, kept in memory. A write naming
    ``failing_key`` raises :class:`StorageFailed`, as the database's do, keeping nothing; while
    ``list_failure`` is set, listing raises :class:`ReadFailed` with it; each write waits
    for ``write_gate`` to be set, if there is one, noting each write begun in ``writes_begun``."""

    def __init__(self) -> None:
        self.reported: dict[tuple[str, str], dict[str, datetime]] = {}
        self.failing_key: str | None = None
        self.list_failure: str | None = None
        self.write_gate: asyncio.Event | None = None
        self.writes_begun = 0

    async def list_reported_findings(self, workspace_id: str, set_name: str) -> frozenset[str]:
        await asyncio.sleep(0)
        if self.list_failure is not None:
            raise ReadFailed(self.list_failure)
        return frozenset(self.reported.get((workspace_id, set_name), {}))

    async def mark_findings_reported(
        self, workspace_id: str, set_name: str, keys: Collection[str], at: datetime
    ) -> None:
        await self._begin_write()
        self._fail_on(keys)
        kept = self.reported.get((workspace_id, set_name), {})
        self.reported[(workspace_id, set_name)] = {**dict.fromkeys(keys, at), **kept}

    async def forget_findings(
        self, workspace_id: str, set_name: str, keys: Collection[str]
    ) -> None:
        await self._begin_write()
        self._fail_on(keys)
        kept = self.reported.get((workspace_id, set_name), {})
        self.reported[(workspace_id, set_name)] = {
            key: at for key, at in kept.items() if key not in keys
        }

    async def _begin_write(self) -> None:
        self.writes_begun += 1
        await take_a_while()
        if self.write_gate is not None:
            await self.write_gate.wait()

    def _fail_on(self, keys: Collection[str]) -> None:
        if self.failing_key in keys:
            message = f"Couldn't write the key {self.failing_key}"
            raise StorageFailed(message, "orbit.db", message, StorageErrorKind.UNKNOWN)


STEP = VerificationStep(name="Unit tests", command=("pytest",))


def python_step(code: str, name: str = "check") -> VerificationStep:
    return VerificationStep(name=name, command=(sys.executable, "-c", code))


class FakeWriteTree:
    """Reports ``states`` in turn as the working tree's state."""

    def __init__(self, *states: WrittenTree) -> None:
        self.states = list(states)

    async def __call__(self, root: str) -> WrittenTree:
        return self.states.pop(0)


def _commit_number(commit: str) -> int:
    number = commit.removeprefix("c")
    return int(number) if commit.startswith("c") and number.isdecimal() else 0


class FakeTree:
    """A coder tree that records what it's asked to do in its lists and merges as scripted;
    ``failures`` maps a method's name to what its next call raises. For a commit they don't name,
    ``changed`` gives ``changes``, ``tracked`` and ``files`` the base's files, ``files`` only
    while ``tracked`` doesn't name it either, and ``patches`` a stand-in diff; ``file_patches``
    holds each commit's file patches.
    Each rebase moves the base to the next of :attr:`rebased_bases`, while there are any. Its work
    sits on ``caught_up``, once set, else on the base. A tracked path in ``unreadable`` isn't a
    file, as a submodule isn't; one in ``raw`` is git's bytes of its kind, such as a symlink's
    target, in place of ``files``. The files the coder has written in its worktree,
    ``worktree``, are in each commit :meth:`save_work` makes, kept by ref in :attr:`work_refs`
    until :meth:`drop_work` drops it."""

    path = "/work/coder"
    branch = "orbit/coder"
    base = "base"

    def __init__(
        self,
        *merges: Merge,
        leftovers: tuple[str, ...] = (),
        broken: str = "",
        empty: bool = False,
        changes: tuple[str, ...] = (),
    ) -> None:
        self.empty = empty
        self.agent_commits = 0
        self.untracked_sets: list[frozenset[str]] = []
        self.ignored: list[set[str]] = []
        self.merges = list(merges)
        self.rebased_bases: list[str] = []
        self.notes = list(leftovers)
        self.broken = broken
        self.prepared: list[bool] = []
        self.holding = True
        self.commits: list[str] = []
        self.copied: list[str] = []
        self.copies_dropped: list[str] = []
        self.copies_left: list[str] = []
        self.setups: list[Setup | None] = []
        self.setup: Setup | None = None
        self.setup_runners: SetupRunners | None = None
        self.set_up_on: tuple[str | None] | None = None
        self.failures: dict[str, Exception] = {}
        self.since: dict[str, list[str]] = {}
        self.asked_since: list[tuple[str, str | None]] = []
        self.changed: dict[str, list[str]] = {}
        self.changes = list(changes)
        self.asked_changed: list[tuple[str, str]] = []
        self.commit_times: dict[str, datetime] = {}
        self.asked_shown: list[tuple[str, ...]] = []
        self.patches: dict[str, str] = {}
        self.file_patches: dict[str, list[FilePatch]] = {}
        self.asked_patches: list[tuple[str, ...]] = []
        self.tracked: dict[str, list[str]] = {}
        self.asked_found: list[tuple[str, frozenset[str]]] = []
        self.asked_under: list[tuple[str, frozenset[str]]] = []
        self.files: dict[tuple[str, str], str] = {}
        self.unreadable: frozenset[str] = frozenset()
        self.raw: dict[tuple[str, str], TrackedFile] = {}
        self.asked_read: list[tuple[str, tuple[str, ...]]] = []
        self.landed: list[tuple[str, str]] = []
        self.set_asides: list[tuple[str, str]] = []
        self.replayed_aside: list[tuple[str, str]] = []
        self.replays: list[Replay] = []
        self.restored_aside: list[tuple[str, str]] = []
        self.restores: list[Restore] = []
        self.caught_up: str | None = None
        self.saved_work: list[str] = []
        self.work_refs: dict[str, str] = {}
        self.dropped_work: list[str] = []
        self.worktree: dict[str, str] = {}

    async def prepare(self, keep: bool) -> str:
        self.prepared.append(keep)
        self._fail("prepare")
        if self.broken:
            raise TreeFailed(self.broken)
        return self.path

    async def set_up(self) -> None:
        self._fail("set_up")
        runners = self.setup_runners
        if self.setup is None or runners is None:
            return
        if self.set_up_on == (await runners.mark(self.path),):
            return
        failure = await runners.tree(self.setup, self.path)
        if failure is not None:
            raise TreeFailed(f"Setting up the coder's tree failed: {failure}")

    async def commit(self, message: str) -> bool:
        if self.empty:
            return False
        self.commits.append(message)
        return True

    async def integrate(self) -> Merge:
        merge = self.merges.pop(0) if self.merges else Merge("merged")
        if merge.result == "rebased" and self.rebased_bases:
            self.base = self.rebased_bases.pop(0)
        return merge

    async def land(self, path: str, commit: str) -> Merge:
        self.landed.append((path, commit))
        return self.merges.pop(0) if self.merges else Merge("merged")

    async def has_changes(self) -> bool:
        return self.holding

    async def head(self) -> str:
        if not self.prepared:
            raise TreeFailed("git rev-parse failed: the coder's tree doesn't exist")
        made = len(self.commits) + self.agent_commits
        return f"c{made}" if made else self.base

    async def base_commit(self) -> str:
        self._fail("base_commit")
        return self.base

    async def find_work_base(self) -> str:
        self._fail("find_work_base")
        return self.base if self.caught_up is None else self.caught_up

    async def show(self, commits: Sequence[str]) -> str:
        self.asked_shown.append(tuple(commits))
        self._fail("show")
        return "\n".join(self.patches.get(commit, f"diff of {commit}") for commit in commits)

    async def read_patches(self, commits: Sequence[str]) -> list[FilePatch]:
        self.asked_patches.append(tuple(commits))
        self._fail("read_patches")
        return [patch for commit in commits for patch in self.file_patches.get(commit, [])]

    async def messages(self, commits: Sequence[str]) -> list[str]:
        self._fail("messages")
        return [self._message(commit) for commit in commits]

    def _message(self, commit: str) -> str:
        number = _commit_number(commit)
        return (
            self.commits[number - 1] if 0 < number <= len(self.commits) else f"Message of {commit}"
        )

    async def landed_since(self, commit: str, until: str | None = None) -> list[str]:
        self.asked_since.append((commit, until))
        self._fail("landed_since")
        return self.since.get(commit, [])

    async def find_commit_time(self, commit: str) -> datetime | None:
        self._fail("find_commit_time")
        return self.commit_times.get(commit)

    async def changed_files(self, start: str, end: str) -> list[str]:
        self.asked_changed.append((start, end))
        self._fail("changed_files")
        return self.changed.get(start, self.changes)

    def move(self, start: str, old: str, new: str) -> None:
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
        return frozenset(paths) & frozenset(await self.tracked_files(commit))

    async def read_blob_ids(self, commit: str) -> dict[str, str]:
        self._fail("read_blob_ids")
        tracked = self.tracked.get(commit, self.tracked.get(self.base, []))
        return {path: f"blob:{commit}:{path}" for path in tracked}

    async def read_files(self, commit: str, paths: Sequence[str]) -> dict[str, str]:
        whole = self._read(commit, paths, "read_files")
        return {path: text.strip() for path, text in whole.items()}

    async def read_blobs(self, commit: str, paths: Collection[str]) -> dict[str, str]:
        found = sorted(await self.find_tracked(commit, paths) - self.unreadable)
        texts = [path for path in found if (commit, path) not in self.raw]
        read = await self.read_files(commit, texts) if texts else {}
        return read | self._decode_raw(commit, found)

    def _decode_raw(self, commit: str, paths: Sequence[str]) -> dict[str, str]:
        held = (self.raw[commit, path] for path in paths if (commit, path) in self.raw)
        return {file.path: file.data.decode(errors="replace").strip() for file in held}

    async def read_tracked(self, commit: str, paths: Collection[str]) -> list[TrackedFile]:
        found = await self.find_tracked(commit, paths)
        texts = await self.read_blobs(
            commit, [path for path in found if (commit, path) not in self.raw]
        )
        held = [self.raw[commit, path] for path in found if (commit, path) in self.raw]
        read = [TrackedFile(path, "file", text.encode()) for path, text in texts.items()]
        return sorted([*held, *read], key=lambda file: file.path)

    async def list_tracked_under(self, commit: str, folders: Collection[str]) -> list[str]:
        self.asked_under.append((commit, frozenset(folders)))
        self._fail("list_tracked_under")
        tracked = self.tracked.get(commit, self.tracked.get(self.base, []))
        return [path for path in tracked if path.split("/")[0] in folders and "/" in path]

    async def read_tracked_under(self, commit: str, folder: str) -> list[TrackedFile]:
        listed = await self.list_tracked_under(commit, (folder,))
        texts = [path for path in listed if (commit, path) not in self.raw]
        whole = self._read(commit, texts, "read_tracked_under")
        return [
            self.raw.get((commit, path)) or TrackedFile(path, "file", whole[path].encode())
            for path in listed
        ]

    def _read(self, commit: str, paths: Sequence[str], method: str) -> dict[str, str]:
        self.asked_read.append((commit, tuple(paths)))
        self._fail(method)
        return {path: self._read_text(commit, path) for path in paths}

    def _read_text(self, commit: str, path: str) -> str:
        fallback = None if commit in self.tracked else self.files.get((self.base, path))
        text = self.files.get((commit, path), fallback)
        if text is None:
            raise TreeFailed(f"git cat-file failed to read {commit}:{path}: missing")
        return text

    async def copy(self, commit: str) -> str:
        self.copied.append(commit)
        return f"/work/copy-{len(self.copied)}"

    async def drop_copy(self, path: str) -> None:
        self._fail("drop_copy")
        self.copies_dropped.append(path)

    async def save_work(self, ref: str) -> str:
        self._fail("save_work")
        head = await self.head()
        self.saved_work.append(ref)
        commit = f"{head}+kept{len(self.saved_work)}"
        self.files |= {(commit, path): text for path, text in self.worktree.items()}
        self.work_refs[ref] = commit
        return commit

    async def list_work_refs(self) -> list[str]:
        self._fail("list_work_refs")
        return sorted(self.work_refs)

    async def drop_work(self, ref: str) -> None:
        self._fail("drop_work")
        self.dropped_work.append(ref)
        self.work_refs.pop(ref, None)

    async def copies(self) -> list[str]:
        self._fail("copies")
        return list(self.copies_left)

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
        self.setup_runners = replace(runners, tree=self._note_set_up(runners))

    def _note_set_up(self, runners: SetupRunners) -> RunSetup:
        async def run(setup: Setup, path: str) -> str | None:
            failure = await runners.tree(setup, path)
            if failure is None and path == self.path:
                self.set_up_on = (await runners.mark(path),)
            return failure

        return run

    def _fail(self, method: str) -> None:
        failure = self.failures.pop(method, None)
        if failure is not None:
            raise failure


@dataclass(frozen=True)
class Checking:
    task_checks: tuple[VerificationStep, ...]
    verification: Verification


def checking(
    task_checks: tuple[VerificationStep, ...],
    run_step: StepRunner,
    write_tree: WriteTree | None = None,
    fallback_fixes: int = MAX_FALLBACK_FIXES,
) -> Checking:
    return Checking(task_checks, Verification(run_step, write_tree, fallback_fixes))


def verified(
    steps: Steps, write_tree: FakeWriteTree | None = None, fallback_fixes: int = 3
) -> Checking:
    return checking((STEP,), steps, write_tree, fallback_fixes)


LOCK_RETRY = timedelta(milliseconds=10)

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
    agents playing ``reviewers``, one per launch, with the launcher that plays them, reaching orbit
    through ``host``, or a new :class:`FakeHost`, with the tokens ``<tokens>-1``, ``<tokens>-2`` and
    so on. ``options`` go to :class:`Agents`, and what they leave out is a stand-in that finds,
    lists and does nothing and refuses every page."""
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
        "load_checks": load_project_checks,
        "container_scanner": scan_nothing,
        "mcp": McpProxying({}, FakeConnector(), FakeCredentials({}), "."),
        "pages": PageFetching(refuse_pages, LOCAL_HABITATS),
        "spec_folder": None,
        "scenario_slots": 1,
        "run_command_advice": RUN_COMMAND_ADVICE,
    }
    options = {**defaults, "pdfs": PypdfReader(), **options}
    options.setdefault("uploads", FileUploads(options["root"]))
    options.setdefault("planner_role", functools.partial(read_role, options["roles"], PLANNER))
    return Agents(host, launchers, lambda: f"{tokens}-{next(numbers)}", **options), launcher


def read_role(roles: Mapping[str, Role], name: str) -> Role:
    return roles[name]


def list_no_files(directory: str) -> Collection[str]:
    return ()


NO_USER_CONFIG = Path("/nonexistent/orbit-user-config")
"""A user config directory that holds nothing, so a project's config loads over the defaults."""


def load_project_checks(root: str, text: str) -> ConfiguredChecks:
    return load_checks(root, text, NO_USER_CONFIG)


def scan_nothing(container_id: str) -> ContainerScan:
    async def scan() -> frozenset[ProcessIdentity]:
        raise ProcessScanFailed(f"The tests scan no container, {container_id} included.")

    return scan


def checks_for(
    task_checks: tuple[VerificationStep, ...],
    sets: tuple[CheckSet, ...],
    tree: CoderTree | None,
    triggers: Mapping[str, Trigger],
) -> ConfiguredChecks:
    return ConfiguredChecks(task_checks, sets, None if tree is None else tree.setup, triggers)


def refuse_nothing(role: str | None) -> WorkRefusal | None:
    return None


def find_no_pause() -> str | None:
    return None


def find_no_role_answer(role: str) -> str | None:
    return None


def find_no_usage() -> UsageChanged | None:
    return None


NO_STEP_RUNNER = "This test gave its host no way to run verification steps."


async def run_no_step(step: VerificationStep, root: str, place: ContainerPlace) -> StepOutcome:
    return StepFailed(NO_STEP_RUNNER)


async def find_nothing_parked() -> Sequence[str]:
    return ()


def count_none_ready() -> int:
    return 0


def triggers_for(desk: AgentDesk, tasks: Tasks) -> TriggerEngine:
    return TriggerEngine(
        desk, tasks, TriggerHooks(ignore_change, ignore_change, count_none_ready, ignore_awaited)
    )


def name_planners_lane() -> tuple[BusyLane, ...]:
    return (PLANNER_LANE,)


def lanes_for(work: BusyLane = WORK_LANE, runners: Iterable[LaneRunner] = ()) -> Lanes:
    return Lanes(work, runners, name_planners_lane)


class Unpausable:
    """Pauses no runtime, so a task hitting its runtime's limit is skipped, with its runtime's
    others, for the rest of the lane's run."""

    def pause_for(self, stop: RuntimeStop, error: str) -> bool:
        return False

    def heard_from(self, runtime: str) -> None: ...


def review_hooks_for(desk: AgentDesk, tasks: Tasks, **given: Any) -> ReviewHooks:
    """How a review lane a test builds itself reaches its session: the :class:`ReviewHooks` fields
    ``given``, and for the rest stand-ins that do nothing, pause nothing and find every role
    ready."""
    made: dict[str, Any] = {
        "wake_work": ignore_awaited,
        "changed": ignore_awaited,
        "gate": OPEN_GATE,
        "tracing": trace_as(ReviewTracing),
        "paused": find_no_pause,
        "post": ignore_change,
        "pauses": Unpausable(),
        "triggers": triggers_for(desk, tasks),
        "ready": lambda role: True,
        "proofs": None,
        "proof_store": None,
        "details": FindingDetails(FakeStore(), lambda: "session-1"),
    }
    return ReviewHooks(**{**made, **given})


def trace_as[T](kind: type[T], telemetry: Telemetry | None = None) -> T:
    """The tracing of ``kind``, one of the lanes' and seats' tracing types, recording with
    ``telemetry``, nowhere unless given."""
    parts = (telemetry or NoTelemetry(), "", lambda: "", find_no_role_answer)
    made: Any = kind
    return cast(T, made(*parts[: len(fields(made))]))


async def divert_nothing() -> tuple[Sequence[EventEnvelope], str | None]:
    return (), None


def halt_for(publish: Callable[[Event], Awaitable[None]], **given: Any) -> StorageHalt:
    """A session's halt publishing with ``publish``, its :class:`HaltHooks` fields ``given`` and for
    the rest diverting nothing, stopping no work and retrying nothing."""
    made: dict[str, Any] = {
        "divert": divert_nothing,
        "stop_work": ignore_awaited,
        "retry": ignore_awaited,
    }
    return StorageHalt(publish, HaltHooks(**{**made, **given}))


def seat_hooks_for(save: Callable[[], Awaitable[None]] = ignore_awaited, **given: Any) -> SeatHooks:
    """What a conversational role's seat asks of a session that saves with ``save``: the
    :class:`SeatHooks` fields ``given``, and for the rest stand-ins that are never halted, refuse no
    turn and do nothing."""
    made: dict[str, Any] = {
        "save": save,
        "use": ignore_change,
        "step_names": tuple,
        "check": ignore_change,
        "tracing": trace_as(PlannerTracing),
        "settings": lambda role: Settings(),
        "halted": lambda: False,
        "ended": ignore_awaited,
    }
    return SeatHooks(**{**made, **given})


async def write_no_recipe(task_id: str, root: str) -> tuple[str, ...]:
    return ()


async def end_no_builder(task_id: str) -> BuilderEnding:
    return BuilderFailed("")


def waits_for() -> HabitatWaits:
    return HabitatWaits(
        WaitParts(
            ignore_change,
            ignore_change,
            ignore_awaited,
            ignore_awaited,
            write_no_recipe,
            ignore_awaited,
            end_no_builder,
        )
    )


async def queue_no_repair(prompt: str) -> str | None:
    return None


def find_no_lens(stored: StoredProof) -> str | None:
    return None


def find_no_work_start(task_id: str) -> str | None:
    return None


def appeals_for(desk: AgentDesk, tasks: Tasks) -> Appeals:
    """The appeals of a work lane a test builds itself: none open, and none a planner answers."""
    parts = AppealParts(
        tasks,
        FakeStore(),
        desk.carried_proofs,
        desk.session_commands,
        desk.agents.tree,
        desk.agents.spec_folder,
        ignore_change,
        ignore_change,
        ignore_awaited,
        lambda: False,
        queue_no_repair,
        lambda: False,
        find_no_lens,
        find_no_work_start,
    )
    return Appeals(parts)


def beside_for(desk: AgentDesk, tasks: Tasks, **given: Any) -> Beside:
    """What runs beside a work lane a test builds itself: the :class:`Beside` fields ``given``, and
    for the rest stand-ins that run nothing, leave the gate open and find every role ready."""
    slots = CoderSlots()
    made: dict[str, Any] = {
        "review": None,
        "gate": OPEN_GATE,
        "coders": CoderSeat(lambda: slots, WORKSPACE, lambda: "session-1"),
        "tracing": trace_as(TaskTracing),
        "records": RecordMoves(
            tasks, FakeStore(), FakeHalt(), MoveHooks(list_no_files, desk.publish, ignore_change)
        ),
        "elsewhere": frozenset(),
        "disabled": frozenset(),
        "outages": Outages(),
        "triggers": triggers_for(desk, tasks),
        "sets": None,
        "holds": None,
        "save": ignore_awaited,
        "habitats": None,
        "waits": waits_for(),
        "ready": lambda role: True,
        "appeals": appeals_for(desk, tasks),
        "interfaces": ignore_awaited,
    }
    return Beside(**{**made, **given})


def work_parts_for(work: WorkLane, tasks: Tasks, desk: AgentDesk, **given: Any) -> WorkParts:
    """What decides when the work lane ``work`` runs, for a test that builds its turns itself: the
    :class:`WorkParts` fields ``given``, and for the rest stand-ins that start nothing, post nowhere
    and leave the gate open."""
    made: dict[str, Any] = {
        "lanes": lanes_for(),
        "post": ignore_change,
        "gate": OPEN_GATE,
        "usage": find_no_usage,
        "paused_changed": ignore_change,
        "name": WORK_LANE,
        "outages": Outages(),
        "waits": waits_for(),
        "note_run": ignore_change,
        "appeals": appeals_for(desk, tasks),
    }
    return WorkParts(work, tasks=tasks, desk=desk, **{**made, **given})


async def carry_no_proofs(task_id: str) -> tuple[StoredProof, ...]:
    return ()


async def list_no_path_proofs(path: str) -> tuple[StoredProof, ...]:
    return ()


async def list_no_commands() -> tuple[OfferedCommand, ...]:
    return ()


async def list_no_newest_proofs(findings: Collection[FindingKey]) -> tuple[StoredProof, ...]:
    return ()


def serve_workspace(
    workspace_id: str = "",
    store: FakeStore | None = None,
    pod_commands: Collection[str] = (),
    clock: Clock | None = None,
) -> DeskWorkspace:
    """The workspace ``workspace_id`` for a desk, its shell-level roles running commands in Forge
    pods while ``pod_commands`` lists it, whose session holds no proofs, its turns recording their
    memory in ``store``, or a store of their own, on a :class:`Ticks` clock, and its agents' starts
    timed on ``clock``, or a :class:`Ticks` clock of their own."""
    return DeskWorkspace(
        workspace_id,
        pod_commands,
        carry_no_proofs,
        ignore_awaited,
        list_no_path_proofs,
        list_no_commands,
        list_no_newest_proofs,
        TurnMemoryLog(FakeStore() if store is None else store, Ticks()),
        Ticks() if clock is None else clock,
    )


DESK_PARTS = ("telemetry", "tool_calls")
"""The options :func:`build_desk` gives its desk as it's made."""

DESK_OPTIONS = frozenset(
    {*DESK_PARTS, "habitat_record", "habitat_checkouts", "pod_commands", "clock"}
)
"""The options :func:`build_desk` builds its desk with, rather than giving them to
:func:`agents_for`."""


def build_desk(
    publish: Publish, *scripts: Script, **options: Any
) -> tuple[AgentDesk, ScriptedLauncher]:
    """A desk publishing with ``publish`` whose agents play ``scripts``, one per launch, and the
    launcher playing them, on the habitat path; ``telemetry`` and ``tool_calls`` among ``options``
    go to the desk, ``pod_commands`` to its workspace, and the others to :func:`agents_for`."""
    runtime = LocalRuntime()
    checkouts = options.get("habitat_checkouts") or HabitatCheckouts(FakeCheckouts(), LOCAL_MIRROR)
    in_tree = {**options, **plant_tree(options)}
    given = {**in_tree, **house_agents(WORKSPACE, runtime, checkouts, in_tree)}
    agents, launcher = agents_for(*scripts, **leave_out(given, DESK_OPTIONS))
    workspace = serve_workspace(
        WORKSPACE, pod_commands=given.get("pod_commands", ()), clock=given.get("clock")
    )
    desk = AgentDesk(agents, publish, workspace=workspace, **pick(given, DESK_PARTS))
    desk.habitat_record = given.get("habitat_record") or keep_record(given["tree"])
    desk.run_site = RunSite(runtime, addresses=RunAddresses())
    return desk, launcher


def pick(options: Mapping[str, Any], names: Collection[str]) -> dict[str, Any]:
    return {name: value for name, value in options.items() if name in names}


def leave_out(options: Mapping[str, Any], names: Collection[str]) -> dict[str, Any]:
    return {name: value for name, value in options.items() if name not in names}


RUN_PLACE = RunPlace(".", ".", ())
"""Where the agent of a run a test starts itself works, given to the run so the desk houses its
turns in containers: here, mounting nothing, as the stand-in runtime's containers are only
records."""


def keep_record(tree: object) -> Callable[[], HabitatRecord]:
    record = prove_habitat(WORKSPACE, None, track_dockerfile(tree))
    return lambda: record


def desk_for(publish: Publish, *scripts: Script, **options: Any) -> AgentDesk:
    desk, _ = build_desk(publish, *scripts, **options)
    return desk


def read_no_findings_folder(_path: str) -> FindingsRead:
    return NO_FINDINGS


def count_seeds(first: int = 1) -> DrawSeed:
    """A stand-in seed source drawing ``first`` and each number after it in turn."""
    seeds = itertools.count(first)
    return lambda: next(seeds)


def draw_seeds(*seeds: int) -> DrawSeed:
    """A stand-in seed source drawing ``seeds`` in turn, failing the test past the last."""
    drawn = iter(seeds)
    return lambda: next(drawn)


HOST_STAND_INS: Mapping[str, Callable[[], Any]] = {
    "ledger": lambda: FakeLedger(),
    "settings": Settings,
    "fallback": lambda: FakeFallback(),
    "verification": lambda: Verification(run_no_step),
    "storage": StorageSettings,
    "recover": lambda: find_nothing_parked,
    "telemetry": NoTelemetry,
    "schedule_clock": ScheduleClock,
    "run_addresses": RunAddresses,
    "draw_seed": count_seeds,
    "read_findings_folder": lambda: read_no_findings_folder,
    "background_findings": lambda: FakeBackgroundFindings(),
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
    """A session whose tasks run through agents playing ``scripts`` and whose reviews run through
    agents playing ``reviewers``, one per launch, saved as ``session-1`` on a :class:`Ticks` clock
    unless ``options`` say otherwise. ``options`` naming a field of :class:`HostParts` build the
    host and the others go to :func:`agents_for`; its agents work in a new :class:`FakeTree` on the
    habitat path, with the habitat settings ``path_habitats`` names or :data:`LOCAL_HABITATS`,
    unless they name a ``tree``, :data:`NO_TREE` making it a plain directory's host, whose work
    orbit refuses."""
    path_habitats: HabitatSettings = options.pop("path_habitats", LOCAL_HABITATS)
    in_tree = {**options, **plant_tree(options)}
    on_path = {**in_tree, **place_on_habitat_path(in_tree, path_habitats)}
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
    agent_options, host_options = split_on_habitat_path({**options, **parts})
    agents, launcher = agents_for(*scripts, **agent_options)
    return WorkspaceHost(HostParts(agents=agents, **host_options)), launcher


def parts_for(**options: Any) -> HostParts:
    agent_options, host_options = split_on_habitat_path(options)
    agents, _ = agents_for(**agent_options)
    return HostParts(agents=agents, **host_options)


def host_for(**options: Any) -> WorkspaceHost:
    return WorkspaceHost(parts_for(**options))


def queued_work(host: WorkspaceHost) -> tuple[QueuedWork, ...]:
    return host._commands.queued


def split_on_habitat_path(options: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    in_tree = {**options, **plant_tree(options)}
    on_path = {**in_tree, **place_on_habitat_path(in_tree)}
    agent_options = {name: value for name, value in on_path.items() if name not in HOST_OPTIONS}
    return agent_options, {name: value for name, value in on_path.items() if name in HOST_OPTIONS}


class NoTree:
    pass


NO_TREE = NoTree()
"""The ``tree`` of a test whose host or desk is a plain directory's, as orbit builds one for a
workspace that isn't a git repository: no tree, no habitat checkouts, and so no mounts, gateway
or containers for its agents, whose work orbit refuses."""


def plant_tree(options: Mapping[str, Any]) -> dict[str, Any]:
    if "habitats" in options:
        return {}
    given = options.get("tree")
    if isinstance(given, NoTree):
        return {"tree": None}
    return {"tree": FakeTree() if given is None else given}


def place_on_habitat_path(
    options: Mapping[str, Any], habitats: HabitatSettings = LOCAL_HABITATS
) -> dict[str, Any]:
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
        "habitats": habitats,
        "habitat_runtime": runtime,
        "habitat_checkouts": checkouts,
        "store": keep_proven(workspace_id, {**options, **kept}),
    }
    return {**host, **house_agents(workspace_id, runtime, checkouts, options)}


def keep_records(options: Mapping[str, Any]) -> dict[str, Any]:
    workspace_id = options.get("workspace_id", UNREGISTERED_WORKSPACE)
    store = options.get("store")
    made = {
        name: make() if options.get(name) is None else options[name]
        for name, make in HOST_STAND_INS.items()
    }
    return {"store": FakeStore(workspace_id=workspace_id) if store is None else store, **made}


def house_as_named(options: Mapping[str, Any]) -> dict[str, Any]:
    runtime, checkouts = options.get("habitat_runtime"), options.get("habitat_checkouts")
    if runtime is None or checkouts is None:
        return {}
    workspace_id = options.get("workspace_id", UNREGISTERED_WORKSPACE)
    return house_agents(workspace_id, runtime, checkouts, options)


def keep_proven(workspace_id: str, options: Mapping[str, Any]) -> SessionStore:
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
    if options.get("tree") is None:
        return {}
    habitats = options.get("habitats", LOCAL_HABITATS)
    housed = {
        "host": FakeHost(),
        "mounts": RunMounts(
            workspace_id,
            checkouts.checkouts,
            checkouts.mirror,
            find_no_uploads,
            HandedFiles(place_contract, FakeSpecCopies()),
        ),
        "gateway": GatewayLink(runtime, LOCAL_UPSTREAM, workspace_id),
        "containers": TurnContainers(
            FakeIdentityStates(),
            BootstrapSlices(runtime, habitats.tools_image, {}),
            habitats.bootstrap_image,
        ),
        "pages": PageFetching(refuse_pages, habitats),
    }
    return {name: options.get(name, made) for name, made in housed.items()}


async def place_contract(contract: Contract) -> str:
    return f"/state/contracts/{contract.id}/{contract.version}"


async def find_no_uploads() -> str | None:
    return None


async def refuse_pages(url: str, blocked: Collection[str]) -> FetchedPage:
    raise PageRefused(f"The tests fetch no pages, {url} included.")


def track_dockerfile(tree: object) -> list[str]:
    if not isinstance(tree, FakeTree):
        return []
    tracked = tree.tracked.get(tree.base, [])
    held = any(name in tracked for name in ROOT_DOCKERFILES)
    tree.tracked[tree.base] = tracked if held else [*tracked, "Dockerfile"]
    for name in ROOT_DOCKERFILES:
        if name in tree.tracked[tree.base]:
            tree.files.setdefault((tree.base, name), "FROM wolfi-base\n")
    return tree.tracked[tree.base]


def split_checking(
    host_options: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    given = host_options.get("verification")
    if not isinstance(given, Checking):
        return {}, dict(host_options)
    return {"task_checks": given.task_checks}, {**host_options, "verification": given.verification}


COMMAND_ID = "command"

ACCEPTED = CommandAccepted(command_id=COMMAND_ID)

QUEUED = CommandAccepted(command_id=COMMAND_ID, disposition=QUEUED_UNTIL_OWNED)


def refused(code: str, message: str) -> CommandRefused:
    return CommandRefused(command_id=COMMAND_ID, code=code, message=message)


HELLO_ID = "hello"

HELLO = Hello(client="orbit-tests", protocol_version=PROTOCOL_VERSION)

WORKSPACE = UNREGISTERED_WORKSPACE

ATTACH_ID = "attach"


def host_of(session: Backend) -> WorkspaceHost:
    if isinstance(session, ControlPlane):
        [host] = session.hosts
        return host
    return session


def attach_to(session: Backend, session_id: str | None = None) -> Attach:
    host = host_of(session)
    return Attach(workspace=host.workspace_id, session=session_id or host.saved_session.id)


async def greet(session: Session | Backend) -> None:
    await frontend(session).send(CommandEnvelope(command_id=HELLO_ID, payload=HELLO))
    if isinstance(session, WorkspaceHost | ControlPlane):
        attach = CommandEnvelope(command_id=ATTACH_ID, payload=attach_to(session))
        await frontend(session).send(attach)


async def send(session: Session | Backend, command: Command) -> None:
    await greeted(session)
    await frontend(session).send(CommandEnvelope(command_id=COMMAND_ID, payload=command))


async def payloads(session: Session | Backend) -> AsyncIterator[Event]:
    """The events in ``session``'s envelopes but for the greeting's: its ``Welcome``, its catalogs,
    its sessions' state changes and the Attach's acceptance."""
    await greeted(session)
    async for envelope in frontend(session).events():
        if not greeting_only(envelope.payload):
            yield envelope.payload


def greeting_only(event: Event) -> bool:
    attached = isinstance(event, CommandAccepted) and event.command_id == ATTACH_ID
    return attached or isinstance(event, Welcome | Catalog | SessionStateChanged)


async def run(session: WorkspaceHost, *tasks: TaskSpec) -> list[Event]:
    for task in tasks or (TaskSpec(prompt="Add a flag.", settings=Settings(model="opus")),):
        await send(session, AddTask(task=task))
    await send(session, RunTasks())
    return await events_until(session, idle(), skip=(SettingsChanged, VerificationChanged))


@dataclass(frozen=True)
class Stop:
    description: str
    matches: Callable[[Event], bool]

    def __call__(self, event: Event) -> bool:
        return self.matches(event)

    def __repr__(self) -> str:
        return self.description


def idle(lane: BusyLane | None = "work") -> Stop:
    return Stop(
        f"idle(lane={lane!r})",
        lambda e: isinstance(e, BusyChanged) and not e.busy and lane in (None, e.lane),
    )


def agent_exited(agent_id: str) -> Stop:
    return Stop(
        f"agent_exited({agent_id!r})",
        lambda e: isinstance(e, AgentExited) and e.agent_id == agent_id,
    )


def all_of(*stops: Stop) -> Stop:
    left = list(stops)

    def matches(event: Event) -> bool:
        left[:] = [stop for stop in left if not stop(event)]
        return not left

    return Stop(f"all_of{stops!r}", matches)


def of_type(kind: type) -> Stop:
    return Stop(f"of_type({kind.__name__})", lambda e: isinstance(e, kind))


async def events_until(
    session: Session | Backend,
    done: Callable[[Event], bool],
    *,
    skip: tuple[type, ...] = (),
    timeout: float = 5,
    describe: Callable[[list[Event]], str] | None = None,
) -> list[Event]:
    """The session's events up to and including the first that's ``done``, leaving out those of the
    ``skip`` types; fails if none comes within ``timeout`` seconds, saying what ``describe`` makes
    of the events seen, if given."""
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
        described = "" if describe is None else f"\n{describe(events)}"
        raise AssertionError(f"no event matched {done!r} within {timeout}s{described}") from None
    return events


DESCRIBED_EVENTS = 10
DESCRIBED_EVENT_LENGTH = 200


def task_settled(task_id: str) -> Stop:
    return Stop(f"task_settled({task_id!r})", lambda e: _find_settled(e, task_id) is not None)


def _find_settled(event: Event, task_id: str) -> TaskState | None:
    return next(
        (t for t in _list_states(event) if t.id == task_id and t.status in FINAL_STATUSES),
        None,
    )


def _list_states(event: Event) -> tuple[TaskState, ...]:
    match event:
        case TaskChanged(task=task):
            return (task,)
        case TaskListChanged(changed=changed):
            return changed
        case _:
            return ()


async def wait_until_settled(
    session: WorkspaceHost, task_id: str, status: TaskStatus, *, timeout: float = 5
) -> list[Event]:
    """The session's events up to task ``task_id``'s settling as ``status``; fails at once when
    it settles otherwise, and when it doesn't settle within ``timeout`` seconds, either way
    saying what the session was doing."""
    describe = functools.partial(describe_session, session, task_id)
    events = await events_until(session, task_settled(task_id), timeout=timeout, describe=describe)
    settled = _find_settled(events[-1], task_id)
    assert settled is not None
    assert settled.status == status, describe(events)
    return events


def describe_session(session: WorkspaceHost, task_id: str, events: list[Event]) -> str:
    """What ``session`` is doing about task ``task_id``, having published ``events``: the task's
    status, each run's phase, the agents' calls not yet answered, what waits in the memory line
    and for check slots, and the last events."""
    task = session._board.find(task_id)
    return "\n".join(
        (
            f"task {task_id}: {'missing' if task is None else task.status}",
            *_describe_runs(session),
            *_describe_unanswered(events),
            *_describe_memory_line(session.container_memory),
            *_describe_check_slots(session.check_slots),
            f"last {DESCRIBED_EVENTS} of {len(events)} events:",
            *(f"  {_describe_event(e)}" for e in events[-DESCRIBED_EVENTS:]),
        )
    )


def _describe_runs(session: WorkspaceHost) -> list[str]:
    runs = session._desk._runs.items()
    return [
        f"run {agent_id}: {run._work.phase if isinstance(run, AgentRun) else type(run).__name__}"
        for agent_id, run in runs
    ] or ["no runs"]


def _describe_unanswered(events: list[Event]) -> list[str]:
    answered = {e.request_id for e in events if isinstance(e, AgentReply)}
    return [
        f"unanswered: {e.tool} from {e.agent_id}"
        for e in events
        if isinstance(e, AgentRequest) and e.request_id not in answered
    ]


def _describe_memory_line(memory: ContainerMemory) -> list[str]:
    return [
        f"memory line: {each.group}/{each.member} for {each.asker} at {each.rank}"
        for each in memory._line
    ]


def _describe_check_slots(slots: CheckSlots) -> list[str]:
    return [
        f"check slots: {slots.taken} taken",
        *(f"check slot line: {each.group}/{each.member} for {each.asker}" for each in slots._line),
    ]


def _describe_event(event: Event) -> str:
    return f"{type(event).__name__} {event!r}"[:DESCRIBED_EVENT_LENGTH]


MARK_ID = "mark"


def _marks(event: Event) -> bool:
    refused = isinstance(event, CommandRefused) and event.command_id == MARK_ID
    return refused or isinstance(event, HistoryPage)


async def until_marked(session: WorkspaceHost) -> list[Event]:
    """The session's events up to the answer to a ``History`` sent now: its page, or its refusal
    while the session is halted."""
    await greeted(session)
    mark = History(session=session.saved_session.id, before_seq=1, limit=1)
    await frontend(session).send(CommandEnvelope(command_id=MARK_ID, payload=mark))
    return await events_until(session, Stop("marked", _marks))


async def listed(session: WorkspaceHost) -> tuple[SessionSummary, ...]:
    return await session.saved_session.summaries()


def list_events_of[E: Event](kind: type[E], events: Iterable[Event]) -> list[E]:
    return [event for event in events if isinstance(event, kind)]


def sole[E: Event](kind: type[E], events: Iterable[Event]) -> E:
    [found] = list_events_of(kind, events)
    return found


def last_of[E: Event](kind: type[E], events: Iterable[Event]) -> E:
    return list_events_of(kind, events)[-1]


def next_board(tasks: tuple[TaskState, ...], event: Event) -> tuple[TaskState, ...]:
    match event:
        case TaskListChanged():
            return apply_list_change(tasks, event)
        case TaskChanged(task=task):
            return replace_task(tasks, task)
        case _:
            return tasks


def boards(events: Iterable[Event]) -> list[tuple[TaskState, ...]]:
    published = [e for e in events if isinstance(e, TaskListChanged | TaskChanged)]
    empty: tuple[TaskState, ...] = ()
    return list(itertools.accumulate(published, next_board, initial=empty))[1:]


def board(events: list[Event]) -> tuple[TaskState, ...]:
    return boards(events)[-1]


def ended_unverified(events: list[Event], task_id: str) -> TaskState:
    return next(
        t for tasks in boards(events) for t in tasks if t.id == task_id and t.status == "unverified"
    )


def replies(events: list[Event]) -> list[str]:
    return [e.text for e in events if isinstance(e, AgentReply)]


_PLANES: WeakKeyDictionary[WorkspaceHost, ControlPlane] = WeakKeyDictionary()


def served(
    host: WorkspaceHost, usage: UsageSource | None = None, parts: PlaneParts | None = None
) -> ControlPlane:
    """A control plane around ``host``, which the helpers here drive ``host`` through from now
    on."""
    _PLANES[host] = ControlPlane([host], usage, parts=parts or PLANE_PARTS)
    return _PLANES[host]


def control_plane(session: Backend) -> ControlPlane:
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
    if isinstance(session, WorkspaceHost | ControlPlane):
        return _sole_frontend(session)
    return session


def _sole_frontend(session: Backend) -> SoleFrontend:
    plane = control_plane(session)
    if plane not in _FRONTENDS:
        _FRONTENDS[plane] = SoleFrontend(plane)
    return _FRONTENDS[plane]


def connect(session: Backend) -> SessionConnection:
    return control_plane(session).connect()


async def close(session: Backend) -> None:
    await control_plane(session).close()


def queued(session: Backend) -> list[Event]:
    """Take the events the session has queued for its frontend but not yet published."""
    return [envelope.payload for envelope in queued_envelopes(session)]


def queued_envelopes(session: Backend) -> list[EventEnvelope]:
    """Take the envelopes the session has queued for its frontend but not yet published."""
    queue = _queue_of(session)
    return [queue.get_nowait() for _ in range(queue.qsize())]


async def greeted(session: Session | Backend) -> None:
    if isinstance(session, WorkspaceHost | ControlPlane) and not _handshake_of(session).welcomed:
        await greet(session)


async def counted_on(session: WorkspaceHost) -> None:
    """Greet ``session``, then wait until it has loaded its review count and detected its habitat,
    so what the test gives its review planner or tree afterwards stands."""
    await greeted(session)
    await eventually(lambda: not session._count_loader.running, poll=0)
    await eventually(lambda: not session._detecting.running, poll=0)


def nothing_queued(session: Backend) -> bool:
    return _queue_of(session).empty()


def _queue_of(session: Backend) -> asyncio.Queue[EventEnvelope]:
    return _sole_frontend(session).connection._queue


def _handshake_of(session: Backend) -> Handshake:
    return _sole_frontend(session).connection._handshake


async def save_used(session: WorkspaceHost) -> None:
    session._keeper.use()
    await session._save()


async def publish(session: WorkspaceHost, event: Event) -> None:
    await session._events.put(event)


async def publish_agents(session: WorkspaceHost, event: Event) -> None:
    await session._publish_agents(event)


def halt_of(session: WorkspaceHost) -> StorageHalt:
    return session._halt


async def resume_storage(session: WorkspaceHost) -> None:
    await session._resume.resume()


def retry_of(session: WorkspaceHost) -> Retry:
    return session._halt._retry


def install_retry(session: WorkspaceHost, retry: Retry) -> None:
    session._halt._retry = retry


def install_greeting(session: WorkspaceHost, greeting: HostGreeting) -> None:
    session._greeting = greeting


def review_count_of(session: WorkspaceHost) -> ReviewCount:
    return session._review_count


def schedules_of(session: WorkspaceHost) -> Schedules:
    return session._schedules


def count_loader_of(session: WorkspaceHost) -> Background:
    return session._count_loader


def habitat_detecting_of(session: WorkspaceHost) -> Background:
    return session._detecting


def habitat_building(session: WorkspaceHost) -> bool:
    return session._builder is not None and session._builder.activity == "building"


def habitat_shown(session: WorkspaceHost) -> HabitatChanged | None:
    return None if session._habitat is None else session._habitat.current


def builds_habitat(session: WorkspaceHost) -> bool:
    return session._builder is not None


def copy_dropping_of(session: WorkspaceHost) -> Background:
    return session._copy_dropping


def start_owned_of(session: WorkspaceHost) -> Callable[[], None]:
    return session._start_owned_background


def releasing_of(session: WorkspaceHost) -> Background:
    work = session._work
    assert work is not None
    return work._releasing


def work_lane_of(session: WorkspaceHost) -> WorkLane | None:
    return session._work


def host_verifier_of(session: WorkspaceHost) -> Verifier:
    return session._verifier


def holds_of(session: WorkspaceHost) -> MergeHolds | None:
    return session._holds


def switcher_of(session: WorkspaceHost) -> SessionSwitcher:
    return session._switcher


def lane_of(session: WorkspaceHost) -> ReviewLane:
    assert session._lane is not None
    return session._lane


def commands_of(session: WorkspaceHost) -> WorkCommands:
    return session._commands


def turns_of(session: WorkspaceHost) -> WorkTurns:
    return session._turns


def tasks_of(session: WorkspaceHost) -> Tasks:
    return session._tasks


def board_of(session: WorkspaceHost) -> TaskBoard:
    return session._board


def desk_of(session: WorkspaceHost) -> AgentDesk | None:
    return session._desk


def sets_of(session: WorkspaceHost) -> SetRuns | None:
    return session._sets


def planner_turn(session: WorkspaceHost) -> asyncio.Task[object] | None:
    return session._seats.planner.turn


def store_of(session: WorkspaceHost) -> SessionStore | None:
    return session.saved_session._store


async def snapshot_of(session: WorkspaceHost) -> Snapshot:
    return (await session._snapshot()).snapshot


def put_on_board(session: WorkspaceHost, *tasks: TaskSpec) -> None:
    """Put ``tasks`` on the session's board without publishing it, as if it opened with them."""
    for task in tasks:
        session._board.add(task)


async def fetch_usage_unseen(session: Backend) -> None:
    monitor = control_plane(session)._usage
    assert monitor is not None
    monitor.start()
    await eventually(lambda: monitor.latest is not None, poll=0)
    queued(session)


def by_count(count: int) -> PageLimit:
    return PageLimit(count, MAX_HISTORY_PAGE_BYTES)


def notice(seq: int, session: str | None = "a", message: str | None = None) -> EventEnvelope:
    return EventEnvelope(
        seq=seq, session=session, payload=Notice(message=f"n{seq}" if message is None else message)
    )


def reasoning(seq: int, session: str | None = "a") -> EventEnvelope:
    return EventEnvelope(
        seq=seq, session=session, payload=ReasoningMessage(turn_id="t", text=f"r{seq}")
    )


async def claims_done(call: Call, summary: str = "done") -> TurnEndReason:
    await call("get_task")
    await call("complete_task", summary=summary)
    return "completed"


async def writes_nothing(call: Call) -> TurnEndReason:
    await call("get_task")
    await call("complete_task", summary="No scenarios to write.")
    return "completed"


async def gives_up(call: Call, reason: str = "blocked") -> TurnEndReason:
    await call("get_task")
    await call("give_up", reason=reason)
    return "completed"


async def no_usage() -> UsageFetch:
    return UsageUnavailable("offline")


async def keeps_claiming(call: Call) -> TurnEndReason:
    await call("get_task")
    while "another agent" not in (await call("complete_task", summary="try")).text:
        pass
    return "completed"


def no_steps() -> Checking:
    return checking((), Steps())


def stepless(tasks: Tasks) -> Verifier:
    return verifier_of(no_steps(), tasks, ignore_awaited)


def verifier_of(checking: Checking, tasks: Tasks, publish: Publish) -> Verifier:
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


def payloads_of[E: Event](kind: type[E], sent: Iterable[EventEnvelope]) -> list[E]:
    return list_events_of(kind, (envelope.payload for envelope in sent))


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
    """A chat with the planner, or the conversational ``role``, playing ``turns``, whose steps are
    the last in the list it returns; what it publishes goes to ``published``."""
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
    async def look(call: Call) -> TurnEndReason:
        await call("get_task")
        for title, severity in findings:
            reply = await call(
                "report_finding", title=title, body="Why.", severity=severity, kind="other"
            )
            if replies is not None:
                replies.append(reply)
        await call("complete_task", summary=f"{len(findings)} findings")
        return "completed"

    return look


def verifies(*findings: str) -> Script:
    """A lens giving each of ``findings`` the verdict resolved and claiming done."""

    async def judge(call: Call) -> TurnEndReason:
        await call("get_task")
        for finding in findings:
            await call("verify_finding", id=finding, verdict="resolved", note="It's fixed.")
        await call("complete_task", summary="Judged")
        return "completed"

    return judge


def files(
    title: str,
    findings: list[str],
    dismissed: list[str],
    replies: list[Reply] | None = None,
) -> Script:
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
    for _ in range(20):
        await asyncio.sleep(0)


SETTLING = 10
"""How long :func:`settle` waits at the most, in seconds."""


async def settle(
    session: Backend,
    events: list[Event] | None = None,
    until: Callable[[list[Event]], bool] | None = None,
) -> list[Event]:
    """Events until ``until`` holds, by default every task finished, and nothing has happened for a
    moment; raises :class:`TimeoutError` after :data:`SETTLING` seconds."""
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


_QUIET_LOOK_AGAIN_AFTER = 0.05


async def _quiet(events: list[Event], done: Callable[[list[Event]], bool]) -> None:
    async with asyncio.timeout(SETTLING):
        while True:
            seen = len(events)
            went_quiet = await quiet_within(0.15)
            if len(events) != seen:
                continue
            if done(events):
                return
            if went_quiet:
                await asyncio.sleep(_QUIET_LOOK_AGAIN_AFTER)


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


async def queue_no_task(outcome: SetOutcome) -> bool:
    return False


def quiet_set_site(
    tree: CoderTree, run_step: StepRunner, publish: Publish, images: StepImages
) -> SetSite:
    return SetSite(
        tree,
        run_step,
        publish,
        lambda: False,
        ignore_awaited,
        queue_no_task,
        UNCAPPED,
        images,
        read_no_hidden_files,
        ignore_awaited,
        clock=Ticks(),
    )


def local_step_images(workspace_id: str = WORKSPACE) -> StepImages:
    record = prove_habitat(workspace_id, None, ("Dockerfile",))
    site = ContainerSite(
        RunSite(LocalRuntime(), addresses=RunAddresses()),
        workspace_id,
        LOCAL_MIRROR,
        lambda: record,
        FakeCheckouts(),
    )
    return StepImages(site)


async def errs(call: Call) -> TurnEndReason:
    return "error"


REUSE_NOTE = re.compile(r"Reused \d+ of \d+ checks?[.:]")


def is_reuse_note(message: str) -> bool:
    return REUSE_NOTE.match(message) is not None


def read_notices(events: list[Event]) -> list[str]:
    """The messages of ``events``' notices, but for the note of how many checks a claim's
    verification reused, which every claimed verification makes."""
    return [
        event.message
        for event in events
        if isinstance(event, Notice) and not is_reuse_note(event.message)
    ]


async def fails_to_start(call: Call) -> TurnEndReason:
    raise RuntimeError("Could not start 'claude'.")


async def loses_resume(call: Call) -> TurnEndReason:
    raise ResumeFailed("No conversation found with session ID: saved-1")


def fails_with(launcher: ScriptedLauncher, message: str) -> Script:
    async def script(call: Call) -> TurnEndReason:
        launcher.turn_errors.append(message)
        return "error"

    return script


async def claims_twice(call: Call) -> TurnEndReason:
    await call("get_task")
    await call("complete_task", summary="done")
    await call("complete_task", summary="fixed")
    return "completed"


def gate_steps(*results: bool) -> tuple[Steps, asyncio.Event]:
    """Steps playing ``results`` that wait at their gate, and the gate, closed until it's set."""
    steps = Steps(*results)
    gate = asyncio.Event()
    steps.gate = gate
    return steps, gate


def calls_tools(heard: list[Reply], *made: tuple[str, dict[str, Any]]) -> Script:

    async def turn(call: Call) -> TurnEndReason:
        for tool, arguments in made:
            heard.append(await call(tool, **arguments))
        return "completed"

    return turn


def read_reviews(store: FakeStore) -> LaneSnapshot:
    reviews = store.last.reviews
    assert reviews is not None
    return reviews


LENS_TOOLS = (GET_TASK, COMPLETE_TASK, REPORT_PROGRESS, GIVE_UP, REPORT_FINDING)


def build_lens(blocking: bool) -> Role:
    return Role(
        instructions="Report what you find.",
        verify=False,
        lane="review",
        workspace="snapshot",
        tools=RoleTools(orbit=LENS_TOOLS),
        blocking_findings=blocking,
    )


def strip_sizes(events: Sequence[SizedEvent]) -> list[EventEnvelope]:
    return [event.envelope for event in events]


def strip_page_sizes(page: LogPage[SizedEvent]) -> LogPage:
    return LogPage(tuple(strip_sizes(page.events)), page.resume_seq)


class SeenLine:
    """A memory line watch noting in :attr:`seen` each wait's ``"begun"`` and ``"ended"``."""

    def __init__(self) -> None:
        self.seen: list[str] = []

    def begin_wait(self) -> None:
        self.seen.append("begun")

    def end_wait(self) -> None:
        self.seen.append("ended")
