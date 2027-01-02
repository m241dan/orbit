from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import partial
from typing import assert_never

from orbit.agent.application.appeal_repairs import AppealRepairs, RepairSite
from orbit.agent.application.appeals import AppealParts, Appeals
from orbit.agent.application.autopilot import Autopilot, AutopilotParts
from orbit.agent.application.background_place import MachinePlace
from orbit.agent.application.background_reports import FindingsReporter
from orbit.agent.application.background_runs import (
    BackgroundTests,
    NoBackgroundTests,
)
from orbit.agent.application.carried_proofs import (
    ProofRetry,
    ProofStore,
    ProofStoreSite,
    land_proofs,
    read_carried_proofs,
)
from orbit.agent.application.check_slots import BACKGROUND, CheckSeat, CheckSlots
from orbit.agent.application.closing import close_all
from orbit.agent.application.coder_slots import CoderSeat, CoderSlots
from orbit.agent.application.connection import Connections, Place, SessionConnection
from orbit.agent.application.container_memory import UNLIMITED, ContainerWaits
from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.conversation_seats import ConversationSeats
from orbit.agent.application.desk import AgentDesk, Agents, DeskWorkspace
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.fails_before import FailsBefore, FailsBeforeSite
from orbit.agent.application.finding_details import FindingDetails, show_stored_finding
from orbit.agent.application.finding_list import build_finding_list_tools
from orbit.agent.application.habitat_builder import (
    ASKED,
    BuilderParts,
    BuilderSite,
    HabitatBuilder,
    HabitatCheckouts,
)
from orbit.agent.application.habitat_checkouts import NumberedCheckouts
from orbit.agent.application.habitat_detection import DetectionParts, HabitatDetection
from orbit.agent.application.habitat_proposals import (
    BuilderQueue,
    HabitatProposals,
    ProposalParts,
    RecipeKeeping,
)
from orbit.agent.application.habitat_rebuilds import HabitatRebuilds, RebuildParts
from orbit.agent.application.habitat_waits import HabitatWaits, WaitParts
from orbit.agent.application.handover import Handover, HandoverParts
from orbit.agent.application.handshake import HostGreeting
from orbit.agent.application.held_images import HeldImages
from orbit.agent.application.history import SessionHistory
from orbit.agent.application.host_views import (
    ActivityParts,
    CatalogEntries,
    EntryParts,
    SessionActivity,
    SessionSnapshots,
    SnapshotParts,
)
from orbit.agent.application.keeper import (
    AlreadyOpen,
    Clock,
    NewSessions,
    SessionKeeper,
    local_now,
)
from orbit.agent.application.kept_findings import KeptFindings, read_no_findings
from orbit.agent.application.lane_runner import LaneParts, LaneRunner, Lanes, RuntimePauses
from orbit.agent.application.lanes import Background, SessionGate
from orbit.agent.application.left_copies import drop_left_copies
from orbit.agent.application.log_writer import Overflow
from orbit.agent.application.merge_holds import HoldParts, MergeHolds
from orbit.agent.application.outbox import Outbox, Shown
from orbit.agent.application.pair_parking import PairParking, PodParts
from orbit.agent.application.planner_seat import SeatHooks
from orbit.agent.application.planner_trace import PlannerTracing
from orbit.agent.application.pod_commands import CommandSite
from orbit.agent.application.ports import (
    BackgroundFindingStore,
    CoderTree,
    ContractFilesFailed,
    DrawSeed,
    Fallback,
    HabitatRuntime,
    IdentityStates,
    MountContract,
    ReadFailed,
    ReadFindings,
    ReadFindingsFolder,
    RepositoryLock,
    RoundEnd,
    RoundRequest,
    RoundStart,
    RuntimeFailed,
    SessionStore,
    StoreFailed,
    TreeFailed,
    UsageLedger,
    WriteContract,
)
from orbit.agent.application.proof_runs import ProofRuns, ProofSite
from orbit.agent.application.recipe_images import RecipeImages, WorkRecipes
from orbit.agent.application.recipe_landings import RecipeLandingParts, RecipeLandings
from orbit.agent.application.record_moves import MoveHooks, RecordMoves
from orbit.agent.application.reports import ReportCommand, Reports
from orbit.agent.application.review_count import ReviewCount
from orbit.agent.application.review_lane import ReviewHooks, ReviewLane
from orbit.agent.application.review_trace import ReviewTracing
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.scenario_judging import JudgingParts, ScenarioJudging
from orbit.agent.application.scenario_runs import ScenarioRunParts, ScenarioRuns
from orbit.agent.application.scenario_tools import (
    ScenarioCopies,
    ScenarioHeard,
    ScenarioTools,
    record_queued,
    save_stopped,
)
from orbit.agent.application.scenario_writing import (
    InterfaceChanges,
    ProofScenarios,
    ScenarioRepairs,
    ScenarioWriting,
)
from orbit.agent.application.scenarios import Scenarios
from orbit.agent.application.schedules import (
    FiredTimes,
    ScheduleClock,
    ScheduleParts,
    Schedules,
)
from orbit.agent.application.session_state import SessionStates, StateParts
from orbit.agent.application.set_runs import SetResult, SetRuns, SetSite
from orbit.agent.application.set_trace import SetTracing
from orbit.agent.application.settings import SessionSettings
from orbit.agent.application.spec_steps import SpecSteps
from orbit.agent.application.storage_halt import HaltHooks, StorageHalt
from orbit.agent.application.storage_resume import ResumeParts, StorageResume
from orbit.agent.application.switcher import SessionSwitcher, SwitchParts
from orbit.agent.application.takeover import (
    DECLINED_RETRY,
    RETRY,
    RetryTimes,
    Takeover,
)
from orbit.agent.application.task_list import build_task_list_tools
from orbit.agent.application.task_pairs import (
    NoOpenSession,
    PairSide,
    TaskPairs,
)
from orbit.agent.application.task_trace import TaskTracing
from orbit.agent.application.tasks import IdMaker, Tasks, make_id
from orbit.agent.application.tool_call_approvals import ToolCallApprovals
from orbit.agent.application.tree_setup import SetupSite, make_setup_runners
from orbit.agent.application.triggers import TriggerEngine, TriggerHooks
from orbit.agent.application.turn_memory import TurnMemoryLog
from orbit.agent.application.usage_accounting import AccountParts, UsageAccounting
from orbit.agent.application.usage_recorder import UsageRecorder
from orbit.agent.application.verifier import (
    CheckFailsBefore,
    ReadWorkChecks,
    Verification,
    Verifier,
)
from orbit.agent.application.views import SessionViews, ViewParts
from orbit.agent.application.work_checks import WorkCheckReader, read_no_work_checks
from orbit.agent.application.work_commands import (
    CommandParts,
    WorkCommand,
    WorkCommands,
)
from orbit.agent.application.work_lane import Beside, WorkLane
from orbit.agent.application.work_turns import WorkParts, WorkTurns
from orbit.agent.application.workspace_pairs import WorkspacePairs
from orbit.agent.domain.activity import Activity
from orbit.agent.domain.background_findings import FindingsRead
from orbit.agent.domain.background_tests import (
    NotInUse,
    Readiness,
    UseState,
    find_background_sets,
    find_readiness,
    find_use_state,
)
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.catalog import ListedRole, list_roles, trigger_entries
from orbit.agent.domain.command_places import is_pod_workspace
from orbit.agent.domain.containers import UNNAMED_ORBIT
from orbit.agent.domain.contract_changes import SideEnd, SideStop, find_side_end
from orbit.agent.domain.fix_chains import find_root_id_even_removed
from orbit.agent.domain.habitat_proofs import choose_test_access, choose_tmp_size
from orbit.agent.domain.habitat_settings import (
    HabitatConfig,
    HabitatSettings,
    find_memory_sizes,
)
from orbit.agent.domain.habitat_waits import BuilderEnding, HabitatWait, read_builder_ending
from orbit.agent.domain.habitats import (
    BuildActivity,
    BuildBlocked,
    HabitatRecord,
    check_build,
    find_proven_slice,
    refuse_build,
    refuse_confirmation,
)
from orbit.agent.domain.merge_holds import holding_sets
from orbit.agent.domain.ownership import WorkspaceOwner, queued_dropped_note, read_only_note
from orbit.agent.domain.pair_proposals import (
    SideHabitat,
    find_side_habitat,
)
from orbit.agent.domain.pairs import Contract
from orbit.agent.domain.proofs import FindingKey, OfferedCommand, ProofsUnread, StoredProof
from orbit.agent.domain.recipes import RecipeImage, list_ended_images, list_recipe_carriers
from orbit.agent.domain.refusals import STOPPING, Refused
from orbit.agent.domain.reviews import ReviewPlanner
from orbit.agent.domain.role_lanes import (
    count_lane_slots,
    find_lane_reviewers,
    merging_lane,
    review_lane,
    task_lanes,
)
from orbit.agent.domain.roles import (
    Role,
    disabled_roles,
    enabled_roles,
    find_enabled_role,
    role_task,
)
from orbit.agent.domain.run_images import DetectionPhase, WorkspaceKind, refuse_workspace_work
from orbit.agent.domain.run_proxy import word_gateway_failure
from orbit.agent.domain.runtimes import ModelAliases
from orbit.agent.domain.scenario_writing import (
    approve_line,
    word_lines_unmarked,
    word_listings_undecided,
)
from orbit.agent.domain.scenarios import ScenarioRefused, StoredScenario
from orbit.agent.domain.step_images import DigestSteps, StepImage
from orbit.agent.domain.storage import StorageSettings
from orbit.agent.domain.tools import choose_prover_job
from orbit.agent.domain.triggers import (
    SetOutcome,
    VerificationState,
    can_queue_reviews,
    scheduled_crons,
    verification_state,
)
from orbit.agent.domain.turn_memory import show_memory_use
from orbit.agent.domain.usage_limits import Outages, RuntimeStop
from orbit.agent.domain.usage_totals import UsageRow
from orbit.agent.domain.verification import SCENARIO_SET, CheckSet
from orbit.execution import ignore_awaited, ignore_change
from orbit.execution.pending import PendingWrites
from orbit.execution.sleeping import Sleep, sleep_for
from orbit.protocol import (
    APPEAL_ORIGIN,
    HABITAT_BUILDER,
    HANDLED,
    INTERNAL,
    INVALID,
    PLANNER,
    PROVER,
    UNSETTLED_STATUSES,
    ActivateSession,
    Attach,
    ConfirmHabitat,
    DeleteReport,
    DeleteSession,
    Disposition,
    ErrorOccurred,
    Event,
    FindingShown,
    History,
    ListReports,
    MemoryUse,
    MergeHold,
    NewSession,
    Notice,
    RenameSession,
    ResumeStorage,
    ScenarioApprover,
    ScenarioShown,
    Settings,
    ShowFinding,
    ShowReport,
    ShowScenario,
    ShowTask,
    TakeOwnership,
    TaskStatus,
    TriggerEntry,
    UsageChanged,
    WorkspaceEntry,
)
from orbit.protocol.habitats import (
    NOT_A_REPOSITORY,
    NOTHING_AWAITING,
    WorkRefusal,
    word_work_refusal,
)
from orbit.protocol.scenarios import REWRITE_QUEUED_STEP
from orbit.tracing import AttributeKey, SpanName, Telemetry, current_span

HostCommand = (
    ActivateSession
    | NewSession
    | RenameSession
    | DeleteSession
    | WorkCommand
    | History
    | ShowTask
    | ResumeStorage
    | TakeOwnership
    | Attach
    | ReportCommand
    | ShowScenario
    | ShowFinding
)


def _make_run_site(parts: HostParts) -> RunSite:
    memory = find_memory_sizes(parts.habitats)
    return RunSite(
        parts.habitat_runtime, HeldImages(), memory, parts.orbit_id, addresses=parts.run_addresses
    )


def _make_work_recipes(
    parts: HostParts, images: RecipeImages, tree: CoderTree | None
) -> WorkRecipes | None:
    made = parts.habitat_checkouts
    listed = is_pod_workspace(parts.workspace_id, parts.habitats.pod_commands)
    if made is None or tree is None or not listed:
        return None
    return WorkRecipes(images, tree, made.checkouts)


def _make_work_check_reader(parts: HostParts, desk: AgentDesk) -> ReadWorkChecks:
    made, agents = parts.habitat_checkouts, desk.agents
    if made is None or agents.tree is None:
        return read_no_work_checks
    reader = WorkCheckReader(
        agents.tree, made.checkouts, agents.load_checks, lambda: desk.agents.checks
    )
    return reader.read


def _choose_step_images(
    parts: HostParts,
    detection: HabitatDetection,
    run_site: RunSite,
    find_env: Callable[[], Awaitable[Mapping[str, str]]],
    recipes: WorkRecipes | None,
) -> StepImages:
    made = parts.habitat_checkouts
    if made is None:
        return StepImages()
    site = ContainerSite(
        run_site,
        parts.workspace_id,
        made.mirror,
        lambda: detection.record,
        made.checkouts,
        find_env,
        choose_test_access(parts.habitat_config),
        choose_tmp_size(parts.habitat_config),
        made.spec_copies,
        recipes,
    )
    return StepImages(site)


def _make_findings_reader(parts: HostParts) -> ReadFindings:
    made = parts.habitat_checkouts
    if made is None:
        return read_no_findings
    return KeptFindings(made.checkouts, parts.read_findings_folder)


def _make_owner_notes(parts: HostParts) -> tuple[str, ...]:
    return () if parts.owner is None else (read_only_note(parts.owner),)


def _make_habitat_checkouts(parts: HostParts) -> NumberedCheckouts | None:
    made = parts.habitat_checkouts
    return None if made is None else NumberedCheckouts(made.checkouts, parts.workspace_id)


def _make_scenario_copies(parts: HostParts) -> ScenarioCopies | None:
    made, tree = parts.habitat_checkouts, parts.agents.tree
    return None if made is None or tree is None else ScenarioCopies(tree, made.checkouts)


def _find_workspace_kind(parts: HostParts) -> WorkspaceKind:
    return "directory" if parts.habitat_checkouts is None else "repository"


def _find_no_usage() -> UsageChanged | None:
    return None


UNREGISTERED_WORKSPACE = "unregistered"


@dataclass(frozen=True)
class _UseTimes:
    opened_at: datetime | None = None
    last_message_at: datetime | None = None


@dataclass(frozen=True)
class _LanePauses:
    turns: Callable[[], WorkTurns]

    def pause_for(self, stop: RuntimeStop, error: str) -> bool:
        return self.turns().pause_for(stop, error)

    def heard_from(self, runtime: str) -> None:
        self.turns().heard_from(runtime)


@dataclass(frozen=True, kw_only=True)
class HostParts:
    agents: Agents
    store: SessionStore
    ledger: UsageLedger
    habitat_runtime: HabitatRuntime
    settings: Settings
    fallback: Fallback
    verification: Verification
    storage: StorageSettings
    recover: Callable[[], Awaitable[Sequence[str]]]
    telemetry: Telemetry
    schedule_clock: ScheduleClock
    habitats: HabitatSettings
    run_addresses: RunAddresses
    draw_seed: DrawSeed
    read_findings_folder: ReadFindingsFolder
    background_findings: BackgroundFindingStore
    workspace: str | None = None
    opens_session: bool = False
    workspace_id: str = UNREGISTERED_WORKSPACE
    clock: Clock = local_now
    new_id: IdMaker = make_id
    pinned: Collection[str] = ()
    pick_session: bool = False
    name: str | None = None
    startup_notes: Sequence[str] = ()
    owner: WorkspaceOwner | None = None
    lock: RepositoryLock | None = None
    lock_retry: timedelta = RETRY
    lock_declined_retry: timedelta = DECLINED_RETRY
    managed: bool = False
    sleep: Sleep = sleep_for
    habitat_config: HabitatConfig | None = None
    habitat_checkouts: HabitatCheckouts | None = None
    orbit_id: str = UNNAMED_ORBIT


@dataclass(frozen=True)
class _BackgroundParts:
    place: MachinePlace | None
    read_findings: ReadFindings
    reporter: FindingsReporter


class WorkspaceHost:
    """Commands are handled as they arrive, refused once closing and while a failed write to the
    store halts the session; :meth:`close` stops what :meth:`start_background` and the commands
    started."""

    task_pairs: TaskPairs | None = None
    background_tests: BackgroundTests = NoBackgroundTests()

    def __init__(self, parts: HostParts) -> None:
        self.telemetry = parts.telemetry
        self.owned: Callable[[], None] = ignore_change
        self.latest_usage: Callable[[], UsageChanged | None] = _find_no_usage
        self.catalog_changed: Callable[[WorkspaceEntry], Awaitable[None]] = ignore_awaited
        self.usage_recorded: Callable[[UsageRow], None] = ignore_change
        self.coder_slots = CoderSlots()
        self.check_slots = CheckSlots()
        self.container_memory = UNLIMITED
        self._takeover = self._make_takeover(parts)
        self._settings = self._make_session_settings(parts)
        self._storage = parts.storage
        self._halt = self._storage_halt()
        self._gate = SessionGate(
            lambda: self._halt.halted,
            lambda: self._takeover.read_only,
            self._halt.check,
        )
        overflow = Overflow(parts.fallback, self._halt.log_failed)
        self._connections = Connections(self._connections_changed, lambda: self._keeper.id)
        self._workspace_id = parts.workspace_id
        self._store = parts.store
        self._carries = PendingWrites[str]()
        self._events = Outbox(lambda: self._keeper.id, parts.store, parts.storage, overflow)
        self._events.workspace = parts.workspace_id
        self._events.telemetry = parts.telemetry
        new_sessions = NewSessions(
            parts.clock, parts.new_id, self._events.forget, self._events.catch_up
        )
        self._keeper = SessionKeeper(parts.store, self._events.put, self._halt, new_sessions)
        self._keeper.rename(parts.name)
        self._review_count = ReviewCount(parts.store, self._halt, self._events.put)
        self._schedules = self._make_schedules(parts)
        self._usage = self._make_usage_recorder(parts)
        self._count_loader = Background("review count", self._events.put)
        self._opening = Background("session start", self._events.put)
        self._tasks = Tasks(TaskBoard(), self._publish_tasks, self._save_tasks, parts.clock)
        self._use_times = _UseTimes()
        self._board = self._tasks.board
        self._tool_calls = ToolCallApprovals(self._events.put_nowait, self._save)
        self._run_site = _make_run_site(parts)
        self._pairs = self._make_workspace_pairs(parts.workspace_id)
        self._scenarios = self._make_scenarios(parts.store)
        self._desk = self._agent_desk(parts)
        self._habitat = self._make_habitat_detection(parts)
        self._images = self._make_step_images(parts)
        self._verifier = self._make_verifier(parts)
        self._reports = self._kept_reports(parts.store, parts.clock)
        self._workspace = parts.workspace
        self._managed = parts.managed
        self._recover = parts.recover
        self._owner = parts.owner
        self._owner_notes = _make_owner_notes(parts)
        self._startup_notes = tuple(parts.startup_notes)
        self._closing = False
        self._started = self._owned_started = False
        self._opens = parts.opens_session and not self._takeover.read_only
        self._copy_dropping = Background("copies", self._events.put)
        self._detecting = Background("habitat detection", self._events.put)
        self._seats = self._conversation_seats()
        self._triggers = self._trigger_engine()
        self._lane = self._review_lane(parts)
        self._runners = self._lane_runners()
        self._lanes = self._session_lanes()
        self._coders = self._make_coder_seat()
        self._container_waits = self._make_container_waits()
        self._checks = self._make_session_seat()
        self._verifier.seat = self._checks
        self._verifier.fails_before = self._make_fails_before(parts)
        self._place_setups()
        self._record_moves = self._moves_kept_in(parts.store)
        self._habitat_checkouts = _make_habitat_checkouts(parts)
        self._workspace_kind = _find_workspace_kind(parts)
        self._builder = self._make_habitat_builder(parts)
        self._rebuilds = self._make_habitat_rebuilds(parts)
        self._proposals = self._make_habitat_proposals(parts)
        self._waits = self._make_habitat_waits()
        self._appeals = self._make_appeals(parts)
        self._writing = self._make_scenario_writing()
        self._judging = self._make_scenario_judging()
        self._scenario_runs = self._make_scenario_runs(parts.draw_seed, parts.clock)
        self._holds, self._sets = self._check_sets(parts)
        self._background = self._make_background_parts(parts)
        self._outages = Outages()
        self._work = self._work_lane()
        self._turns = self._work_turns()
        self._activity = self._session_activity()
        self._autopilot = self._make_autopilot()
        self._switcher = self._session_switcher(parts.pick_session)
        self._resume = self._storage_resume()
        self._commands = self._work_commands(parts.clock)
        self._handover = self._make_handover(parts.opens_session)
        self._greeting = self._host_greeting()
        self._history = SessionHistory(self._keeper, self._events, self._board)
        self._states = self._session_states()
        self._views = self._session_views()
        self._snapshots = self._session_snapshots()
        self._entries = self._catalog_entries()
        self._accounting = self._usage_accounting()
        self._watch_background()

    def _make_usage_recorder(self, parts: HostParts) -> UsageRecorder:
        recorder = UsageRecorder(parts.ledger, self._halt, self._events.put, parts.clock)
        recorder.recorded = lambda row: self.usage_recorded(row)
        return recorder

    def _make_scenarios(self, store: SessionStore) -> Scenarios:
        scenarios = Scenarios(store, self._events.put)
        scenarios.find_task = self._board.find
        scenarios.fix_limit = self._read_fix_limit
        return scenarios

    def _read_fix_limit(self) -> int:
        return self._verifier.verification.fallback_fixes

    def _make_scenario_runs(self, draw_seed: DrawSeed, clock: Clock) -> ScenarioRuns:
        return ScenarioRuns(
            ScenarioRunParts(
                self._scenarios,
                lambda: self._board.tasks,
                lambda: self._sets,
                self._repairs.repair,
                self._judging.hear_confirmed,
                draw_seed,
                clock,
            )
        )

    def _make_scenario_judging(self) -> ScenarioJudging:
        self._repairs = ScenarioRepairs(self._writing, self._events.put)
        self._repairs.stop = partial(save_stopped, self._scenarios, self._tasks.now)
        self._interfaces = InterfaceChanges(self._scenarios, self._repairs)
        judging = ScenarioJudging(
            JudgingParts(
                self._tasks,
                self._scenarios,
                self._roles,
                self._lanes.kick_for,
                self._repairs,
                self._events.put,
                self._read_fix_limit,
            )
        )
        self._desk.judge_scenario = judging.judge
        self._scenarios.changed = self._hear_scenario_changed
        self._scenarios.changed_together = judging.hear_changed
        return judging

    def _hear_scenario_changed(self, stored: StoredScenario) -> None:
        self._judging.hear_changed(stored)
        self._autopilot.note_scenarios()

    async def _hear_set_ended(self, result: SetResult) -> None:
        await self._scenario_runs.hear(result)
        if result.check_set.name == SCENARIO_SET:
            self._autopilot.note_scenarios()

    def _make_scenario_writing(self) -> ScenarioWriting:
        writing = ScenarioWriting(
            self._tasks,
            self._roles,
            self._lanes.kick_for,
            lambda: self._scenarios.stored,
        )
        writing.repair_queued = partial(
            record_queued, self._scenarios, self._tasks.now, REWRITE_QUEUED_STEP
        )
        self._proof_scenarios = self._make_proof_scenarios(writing)
        return writing

    def _make_proof_scenarios(self, writing: ScenarioWriting) -> ProofScenarios:
        return ProofScenarios(
            writing,
            self._store.list_task_proofs,
            lambda batch, finding: (
                None if self._lane is None else self._lane.find_finding(batch, finding)
            ),
        )

    def _make_session_settings(self, parts: HostParts) -> SessionSettings:
        return SessionSettings(
            parts.settings, parts.pinned, self._model_aliases, self._planner_role
        )

    def _make_takeover(self, parts: HostParts) -> Takeover:
        return Takeover(
            parts.owner is not None,
            parts.lock,
            lambda event: self._events.put(event),
            RetryTimes(parts.lock_retry, parts.lock_declined_retry),
            parts.sleep,
        )

    def _make_schedules(self, parts: HostParts) -> Schedules:
        times = FiredTimes(parts.store, self._halt, self._events.put)
        clock = parts.schedule_clock
        return Schedules(ScheduleParts(times, clock, self._fire_scheduled, self._events.put))

    def _make_habitat_detection(self, parts: HostParts) -> HabitatDetection:
        detection = DetectionParts(
            parts.workspace_id,
            parts.habitat_config,
            self._desk.agents.tree,
            parts.store,
            self._events.put,
            parts.telemetry,
        )
        made = HabitatDetection(detection)
        self._desk.habitat_record = lambda: made.record
        return made

    def _make_step_images(self, parts: HostParts) -> StepImages:
        self._recipe_images = RecipeImages(parts.store)
        self._work_recipes = _make_work_recipes(parts, self._recipe_images, self._desk.agents.tree)
        made = _choose_step_images(
            parts, self._habitat, self._run_site, self._find_run_env, self._work_recipes
        )
        self._desk.command_site = CommandSite(
            made, parts.verification.run_step, self._events.put, parts.clock, parts.sleep
        )
        return made

    def _make_habitat_builder(self, parts: HostParts) -> HabitatBuilder | None:
        site = self._make_builder_site(parts)
        if site is None:
            return None
        builder = BuilderParts(
            parts.workspace_id,
            site,
            self._habitat,
            parts.habitat_config,
            lambda: self._verifier.task_checks,
            parts.store,
            self._events.put_nowait,
            parts.clock,
            parts.telemetry,
            bootstrap_slices=self._find_bootstrap_slices,
            recipe_digests=self._recipe_images.list_digests,
        )
        return HabitatBuilder(builder)

    def _find_bootstrap_slices(self) -> frozenset[str]:
        assert self._desk.agents.containers is not None
        return self._desk.agents.containers.slices.known

    def _make_habitat_rebuilds(self, parts: HostParts) -> HabitatRebuilds | None:
        self._recipe_landings: RecipeLandings | None = None
        self._recipe_cleanup = Background("recipe cleanup", self._events.put)
        self._recheck_recipes = False
        tree = self._desk.agents.tree
        if self._builder is None or tree is None:
            return None
        self._recipe_landings = self._make_recipe_landings(parts, self._builder)
        rebuilds = RebuildParts(
            self._habitat,
            self._builder,
            tree,
            parts.habitat_config,
            recipes=self._recipe_landings,
        )
        return HabitatRebuilds(rebuilds)

    def _make_recipe_landings(
        self, parts: HostParts, builder: HabitatBuilder
    ) -> RecipeLandings | None:
        recipes = self._work_recipes
        if recipes is None:
            return None
        landing = RecipeLandingParts(
            recipes,
            self._habitat,
            builder,
            parts.habitat_config,
            lambda: self._keeper.id,
            parts.clock,
            self._board.find,
        )
        return RecipeLandings(landing)

    async def _publish_tasks(self, event: Event) -> None:
        await self._events.put(event)
        await self._scenarios.hear_tasks(event)

    async def _save_tasks(self) -> None:
        await self._save()
        self._clean_up_recipes()

    def _clean_up_recipes(self) -> None:
        landings = self._recipe_landings
        if landings is None or not self._has_ended_recipes(landings):
            return
        if self._recipe_cleanup.running:
            self._recheck_recipes = True
            return
        self._recipe_cleanup.start(self._clean_up_ended(landings))

    def _has_ended_recipes(self, landings: RecipeLandings) -> bool:
        known = landings.known
        if not known or self._closing or self._takeover.read_only:
            return False
        return bool(list_ended_images(known, self._keeper.id, self._list_live_tasks()))

    async def _clean_up_ended(self, landings: RecipeLandings) -> None:
        again = True
        while again:
            self._recheck_recipes = False
            await landings.clean_up(self._list_live_tasks())
            again = self._recheck_recipes

    def _list_live_tasks(self) -> frozenset[str]:
        unsettled = (state.id for state in self._board.tasks if state.status in UNSETTLED_STATUSES)
        wait = self._waits.wait
        waiting = () if wait is None else (wait.task_id,)
        return list_recipe_carriers(
            (*unsettled, *self._work.held_tasks, *waiting), self._board.find
        )

    def _make_habitat_proposals(self, parts: HostParts) -> HabitatProposals | None:
        desk, builder, made = self._desk, self._builder, self._habitat_checkouts
        if builder is None or made is None:
            return None
        tree = desk.agents.tree
        assert tree is not None
        proposal_parts = ProposalParts(
            parts.workspace_id,
            self._habitat,
            builder,
            tree,
            made,
            parts.habitat_config,
            lambda: self._verifier.task_checks,
            parts.clock,
            self._events.put,
            parts.habitats,
            spec_folder=desk.agents.spec_folder,
            keeping=RecipeKeeping(
                self._find_wait,
                self._recipe_images,
                self._see_recipe,
                lambda: self._waits.asking,
                lambda: self._waits.pause_held(),
            ),
        )
        queue = BuilderQueue(
            self._tasks, lambda: desk.agents.roles, lambda role: self._lanes.kick_for(role)
        )
        proposals = HabitatProposals(proposal_parts, queue)
        desk.take_proposal = proposals.take
        builder.on_broken = proposals.queue_fix
        self._habitat.awaiting = proposals.show_awaiting
        return proposals

    def _make_habitat_waits(self) -> HabitatWaits:
        detection = self._habitat
        parts = WaitParts(
            lambda: detection.record,
            self._events.put_nowait,
            lambda: self._note_habitat_wait(waits),
            self._ask_builder,
            self._write_recipe,
            self._ask_builder_anew,
            self._wait_for_builder,
        )
        waits = HabitatWaits(parts)
        detection.watch = partial(self._see_habitat, waits)
        desk = self._desk
        desk.find_coder_asking = lambda: waits.asking
        if self._work_recipes is not None and self._proposals is not None:
            desk.hold_need = waits.hold
            desk.prepare_copy = self._prepare_copy
        return waits

    def _make_appeals(self, parts: HostParts) -> Appeals:
        desk, lane = self._desk, self._lane
        appeal_parts = AppealParts(
            self._tasks,
            parts.store,
            desk.carried_proofs,
            desk.session_commands,
            desk.agents.tree,
            desk.agents.spec_folder,
            lambda text: self._seats.planner.deliver(text, None),
            self._events.put_nowait,
            self._wait_changed,
            self._is_planner_ready,
            self._queue_repair,
            self._is_prover_ready,
            _find_no_lens if lane is None else lane.find_lens,
            lambda task_id: self._work.find_work_start(task_id),
        )
        appeals = Appeals(appeal_parts)
        if lane is not None:
            lane.appeals = lambda: appeals.book.appeals
        desk.agreed_changes = lambda task_id: appeals.collect_agreed((task_id,))
        desk.appealable = appeals.is_offered
        desk.appeal_spec = appeals.open
        desk.answer_appeal = appeals.answer
        desk.prover_job = lambda task_id: choose_prover_job(self._board.find(task_id))
        self._make_appeal_repairs(parts, appeals)
        return appeals

    def _make_appeal_repairs(self, parts: HostParts, appeals: Appeals) -> None:
        desk, lane, tree = self._desk, self._lane, self._desk.agents.tree
        runs = None if tree is None else self._make_proof_runs(parts, tree)
        if lane is None or tree is None or runs is None:
            return
        site = RepairSite(appeals, self._tasks, desk, tree, runs, desk.agents.spec_folder)
        repairs = AppealRepairs(site)
        lane.repairs = repairs
        desk.repair_proof = repairs.repair
        desk.refer_appeal = appeals.refer

    def _is_planner_ready(self) -> bool:
        return find_enabled_role(self._roles(), PLANNER) is not None

    def _is_prover_ready(self) -> bool:
        return self._find_repairing_prover() is not None

    def _find_repairing_prover(self) -> Role | None:
        repairs = None if self._lane is None else self._lane.repairs
        return None if repairs is None else find_enabled_role(self._roles(), PROVER)

    async def _queue_repair(self, prompt: str) -> str | None:
        role = self._find_repairing_prover()
        if role is None:
            return None
        task = role_task(PROVER, role, prompt)
        task_id = await self._tasks.change(lambda board: board.add_first(task, APPEAL_ORIGIN))
        self._lanes.kick_for(PROVER)
        return task_id

    async def _see_habitat(self, waits: HabitatWaits, record: HabitatRecord) -> None:
        await waits.see(record)
        self._lanes.kick()

    def _find_wait(self) -> tuple[str, HabitatWait | None]:
        return self._keeper.id, self._waits.wait

    async def _see_recipe(self, image: RecipeImage) -> None:
        if image.session_id != self._keeper.id:
            return
        await self._waits.see_recipe(image.task_id)
        self._lanes.kick()

    async def _write_recipe(self, task_id: str, root: str) -> tuple[str, ...]:
        """Write the recipe proven for task ``task_id`` into the checkout at ``root``, returning
        the paths written. Raises :class:`TreeFailed` when it can't be written or the recipes
        kept can't be read."""
        if self._work_recipes is None:
            return ()
        try:
            return await self._work_recipes.write_task_recipe(self._keeper.id, task_id, root)
        except ReadFailed as exc:
            raise TreeFailed(str(exc)) from exc

    async def _wait_for_builder(self, task_id: str) -> BuilderEnding:
        """How the forge smith's task ``task_id`` ended, once it has; never while the host
        closes, whose stopping of the task is no answer to the coder waiting for it."""
        while self._closing or self._is_unsettled(task_id):
            await self._tasks.moved()
        return read_builder_ending(self._board.find(task_id))

    def _is_unsettled(self, task_id: str) -> bool:
        state = self._board.find(task_id)
        return state is not None and state.status in UNSETTLED_STATUSES

    async def _prepare_copy(self, role: str, root: str) -> None:
        """Write the recipe of the work whose coder waits for the forge smith into the forge
        smith's copy at ``root``. Raises :class:`TreeFailed` when it can't be written or the
        recipes kept can't be read."""
        if role != HABITAT_BUILDER:
            return
        await self._waits.prepare_builder_copy(root)

    def _is_habitat_ready(self, role: str | None) -> bool:
        return self._refuse_work(role) is None

    def _refuse_work(self, role: str | None) -> WorkRefusal | None:
        return refuse_workspace_work(
            role, self._habitat.record, self._workspace_kind, self._habitat.phase
        )

    async def _note_habitat_wait(self, waits: HabitatWaits) -> None:
        await self._wait_changed()
        if waits.wait is None:
            self._release_waiting()

    async def _wait_changed(self) -> None:
        self._states.check()
        await self._save()
        self._clean_up_recipes()

    async def _ask_builder(self, need: str) -> None:
        assert self._proposals is not None
        await self._proposals.add_need(need)

    async def _ask_builder_anew(self, need: str) -> str | None:
        assert self._proposals is not None
        return await self._proposals.ask_anew(need)

    def _make_builder_site(self, parts: HostParts) -> BuilderSite | None:
        run_site, made = self._run_site, parts.habitat_checkouts
        tree = self._desk.agents.tree
        checkouts = self._habitat_checkouts
        if made is None or tree is None or checkouts is None:
            return None
        return BuilderSite(
            run_site,
            parts.habitats.tools_image,
            checkouts,
            made.mirror,
            tree,
            parts.verification.run_step,
            self._make_background_seat(),
            self._find_run_env,
        )

    async def _find_run_env(self) -> Mapping[str, str]:
        return await self._desk.find_run_env()

    async def _tell_gateway(self) -> None:
        try:
            await self._find_run_env()
        except RuntimeFailed as error:
            current_span().error(word_gateway_failure(str(error)), error)

    def _connections_changed(self) -> None:
        self._states.check()
        viewers = self._connections.viewed()[self._keeper.id]
        self._seats.note_viewers(viewers)
        self._tool_calls.note_viewers(viewers)

    def _make_verifier(self, parts: HostParts) -> Verifier:
        desk = self._desk
        verifier = Verifier(
            parts.verification,
            lambda: desk.agents.checks.task_checks,
            self._tasks,
            self._events.put,
            desk.agents.tree,
        )
        verifier.telemetry = parts.telemetry
        verifier.images = self._images
        verifier.spec_steps = SpecSteps(
            desk.agents.tree,
            desk.agents.spec_folder,
            self._events.put,
            lambda task_id: self._work.find_work_start(task_id),
        )
        verifier.session_commands = desk.session_commands
        verifier.work_checks = _make_work_check_reader(parts, desk)
        return verifier

    def _place_setups(self) -> None:
        tree = self._desk.agents.tree
        if tree is None:
            return
        run_step = self._verifier.verification.run_step
        site = SetupSite(self._images, run_step, self._checks, self._events.put, self._prepare_tree)
        tree.use_setup_runners(make_setup_runners(site))

    async def _prepare_tree(self, root: str) -> StepImage | None:
        """Write the recipe proven for the task the coder's tree is readied for, if any, into it
        at ``root``, returning the image proven for it. Raises :class:`TreeFailed` when it can't
        be written or the recipes kept can't be read."""
        task_id = await self._waits.prepare_tree(root)
        kept = None if task_id is None else await self._find_task_image(task_id)
        return None if kept is None else DigestSteps(kept.slice_digest)

    async def _find_task_image(self, task_id: str) -> RecipeImage | None:
        return await self._recipe_images.find_task_image(self._keeper.id, task_id)

    def _agent_desk(self, parts: HostParts) -> AgentDesk:
        desk = AgentDesk(
            parts.agents,
            self._publish_agents,
            parts.telemetry,
            self._tool_calls,
            workspace=DeskWorkspace(
                parts.workspace_id,
                parts.habitats.pod_commands,
                self._read_carried_proofs,
                self._land_proofs,
                self._list_path_proofs,
                self._list_session_commands,
                self._list_newest_proofs,
                TurnMemoryLog(parts.store, parts.clock),
                parts.clock,
            ),
        )
        desk.run_site = self._run_site
        desk.session = lambda: self._keeper.id
        desk.task_list_tools = {
            **build_task_list_tools(self._board),
            **build_finding_list_tools(self._board, self._keeper, parts.agents.tree),
        }
        desk.planner_depth_in_effect = lambda: self._settings.depth_in_effect
        desk.container_memory = lambda: self.container_memory
        desk.pairs = self._pairs
        desk.scenario_tools = ScenarioTools(
            self._scenarios,
            lambda: self._keeper.id,
            parts.clock,
            _make_scenario_copies(parts),
            ScenarioHeard(self._queue_late_lines, self._fire_scenario_saved),
        )
        desk.held_scenarios = lambda: self._scenarios.stored
        desk.answer_finish_goal = lambda: self._autopilot.answer_finish_goal()
        desk.ask_background_tests = lambda names, length: self.background_tests.ask(
            self, names, length
        )
        self._events.find_agent = desk.describe
        return desk

    async def _land_proofs(self, proofs: Sequence[StoredProof]) -> None:
        await land_proofs(self._store, self._events.put, proofs)

    async def _list_kept_paths(self) -> list[str]:
        return await self._store.list_kept_proof_paths(self._keeper.id)

    async def _list_path_proofs(self, path: str) -> list[StoredProof]:
        return await self._store.list_path_proofs(self._keeper.id, path)

    async def _list_session_commands(self) -> list[OfferedCommand]:
        return await self._store.list_offered_commands(self._keeper.id)

    async def _list_newest_proofs(self, findings: Collection[FindingKey]) -> list[StoredProof]:
        return await self._store.list_newest_proofs(self._keeper.id, findings)

    async def _read_carried_proofs(self, task_id: str) -> tuple[StoredProof, ...] | ProofsUnread:
        find = self._board.find
        return await read_carried_proofs(self._store, self._carries, self._keeper.id, find, task_id)

    def _make_workspace_pairs(self, workspace_id: str) -> WorkspacePairs:
        return WorkspacePairs(
            workspace_id,
            lambda: self._keeper.id,
            lambda: self.task_pairs,
            self._find_pairing_root,
            self._find_contract_revisions,
        )

    def _find_contract_revisions(self) -> int:
        return self._desk.agents.limits.contract_revisions

    def _find_pairing_root(self, task_id: str) -> str:
        return find_root_id_even_removed(task_id, self._board.find)

    def _make_mount_contract(self) -> MountContract:
        mounts = self._desk.agents.mounts
        return (
            ignore_awaited
            if mounts is None
            else partial(self._write_contract, mounts.write_contract)
        )

    async def _write_contract(self, write: WriteContract, contract: Contract) -> None:
        try:
            await write(contract)
        except ContractFilesFailed as exc:
            await self._events.put(ErrorOccurred(code=INTERNAL, message=str(exc)))

    def make_pair_side(self) -> PairSide | NoOpenSession:
        if self._closing:
            return NoOpenSession(self._workspace_id)
        return PairSide(
            self._workspace_id,
            self._keeper.id,
            self._workspace,
            self._find_side_habitat(),
            self._tasks,
            self._events.put,
            self._roles(),
            self._lanes.kick_for,
            self._refuse_work,
            lambda text: self._seats.planner.deliver(text, None),
            self._give_up_pair,
            self._make_mount_contract(),
            self._make_pair_lane(),
        )

    def _make_pair_lane(self) -> PairParking | None:
        work, tree = self._work, self._desk.agents.tree
        if tree is None:
            return None
        mounts = self._desk.agents.mounts
        parts = (
            None
            if mounts is None
            else PodParts(
                tree,
                self._images,
                self._make_session_seat(),
                mounts.write_contract,
                self._verifier.verification.run_step,
            )
        )
        return PairParking(self._workspace_id, work, parts, self._lanes.kick_for)

    async def _give_up_pair(self, pair_id: str, task_id: str, reason: str) -> SideEnd:
        now = self._tasks.now()
        waiting = await self._tasks.change(
            lambda board: board.give_up_waiting(task_id, reason, now)
        )
        for each in waiting:
            await self._turns.drop_task(each)
        fixes = self._tasks.board.list_fixes(task_id)
        ids = [state.id for state in fixes]
        stopped = await self._desk.give_up_pair(pair_id, ids, reason)
        stop: SideStop = "stopped" if waiting or stopped else "nothing_stopped"
        return find_side_end(self._tasks.board.list_fixes(task_id), stop)

    def _find_side_habitat(self) -> SideHabitat:
        return find_side_habitat(self._habitat.record)

    def _conversation_seats(self) -> ConversationSeats:
        tracing = PlannerTracing(self.telemetry, self._workspace_id, lambda: self._keeper.id)
        hooks = SeatHooks(
            self._save,
            self._keeper.use,
            self._step_names,
            self._halt.check,
            tracing,
            lambda role: self._settings.of(role),
            self._gate.halted,
            lambda turn: self._autopilot.turn_ended(turn),
        )
        return ConversationSeats(self._desk, self._tasks, self._events, hooks)

    def _kept_reports(self, store: SessionStore, clock: Clock) -> Reports:
        reports = Reports(store, lambda: self._keeper.id, clock)
        self._desk.report_tools = reports.tools
        return reports

    def _storage_halt(self) -> StorageHalt:
        hooks = HaltHooks(
            lambda: self._events.stop_log(self._keeper.id),
            self._stop_work,
            lambda: self._resume.retry(),
        )
        return StorageHalt(lambda event: self._events.put(event), hooks)

    def _storage_resume(self) -> StorageResume:
        parts = ResumeParts(
            self._keeper,
            self._switcher.contents,
            (
                self._review_count.kept,
                self._usage,
                self._record_moves,
                self._schedules.times.kept,
                *self._kept_holds(),
                *self._make_proof_retries(),
            ),
            self._events,
            self._turns,
            self._restart_background,
            lambda: self._closing,
        )
        return StorageResume(self._halt, parts)

    def _session_states(self) -> SessionStates:
        parts = StateParts(
            lambda: self._keeper.id,
            self._activity.now,
            self._connections,
            self._events.put_nowait,
            lambda: self._turns.paused,
            lambda: self._switcher.spend,
            self._find_hold_views,
            lambda: self._work.waiting_to_merge,
            lambda: self._autopilot.note_idle(),
            lambda task_id: self._writing.is_writing(task_id),
        )
        return SessionStates(parts)

    def _find_hold_views(self) -> tuple[MergeHold, ...]:
        holds = () if self._holds is None else self._holds.views
        return (*holds, *self._work.parked_holds)

    def _make_proof_retries(self) -> tuple[ProofRetry, ...]:
        retry = None if self._lane is None else self._lane.make_proof_retry()
        return () if retry is None else (retry,)

    def _kept_holds(self) -> tuple[MergeHolds, ...]:
        return () if self._holds is None else (self._holds,)

    def _session_views(self) -> SessionViews:
        parts = ViewParts(
            self._keeper,
            self._events,
            self._connections,
            self._states,
            self._settings,
            self._snapshot,
            self._halt,
            self._takeover,
            lambda: self._habitat.current,
            self._pairs.describe,
            self._scenarios.read,
        )
        return SessionViews(parts)

    def _session_activity(self) -> SessionActivity:
        parts = ActivityParts(
            self._turns,
            self._work,
            self._lane,
            self._runners,
            self._seats,
            self._checks,
            self._container_waits,
        )
        return SessionActivity(parts)

    def _session_snapshots(self) -> SessionSnapshots:
        parts = SnapshotParts(
            lambda: self._keeper.id,
            self._events.transcript,
            self._switcher,
            self._settings,
            self._seats,
            self._board,
            self._turns,
            self._lanes,
            self._lane,
            self._verifier,
            self._desk,
            self._states,
            self._views,
            self._tool_calls,
            lambda: self._scenarios.snapshot,
            lambda: self.background_tests.find_agents(self._workspace_id),
            self._sets,
        )
        return SessionSnapshots(parts)

    def _catalog_entries(self) -> CatalogEntries:
        parts = EntryParts(
            self._workspace_id,
            self._workspace,
            self._managed,
            lambda: self._takeover.read_only,
            self._states,
            lambda: self.agents,
            self._seats,
        )
        return CatalogEntries(parts)

    def _usage_accounting(self) -> UsageAccounting:
        parts = AccountParts(
            self._switcher,
            self._desk,
            self._seats.asker,
            self._usage,
            self._workspace_id,
            lambda: self._keeper.id,
            self._events.put,
            self._states.check,
        )
        return UsageAccounting(parts)

    def _watch_background(self) -> None:
        for part in (self._lane, *self._runners):
            if part is not None:
                part.on_stopped(self._states.check)

    def _session_switcher(self, picking: bool) -> SessionSwitcher:
        parts = SwitchParts(
            self._keeper,
            self._tasks,
            self._seats,
            self._lane,
            self._work,
            self._activity.now,
            self._snapshot,
            lambda sessions: self._entries.entry(sessions),
            lambda entry: self.catalog_changed(entry),
            self._switching,
            self._tool_calls,
            self._autopilot,
            lambda session, spent: self._usage.fill(self._workspace_id, session, spent),
            self._reopen,
        )
        return SessionSwitcher(parts, self._settings, self._events, picking)

    def _switching(self, kept: bool) -> None:
        self._views.switching(kept)
        self._turns.forget_wait()
        self._autopilot.drop()
        self._coders.drop()
        self._checks.drop()
        dropped = self._commands.drop_queued()
        if dropped:
            self._events.put_nowait(Notice(message=queued_dropped_note(dropped)))

    def _work_commands(self, clock: Clock) -> WorkCommands:
        parts = CommandParts(
            self._settings,
            self._events,
            self._tasks,
            self._seats,
            self._turns,
            self._lane,
            self._desk,
            self._save,
            self._reviews_changed,
            self._tool_calls,
            self._triggers,
            self._gate,
            self._lanes,
            self._sets,
            self._holds,
            self._autopilot,
            clock,
            self._refuse_work,
            self._pairs,
            self._scenarios,
            self._approve_line,
            self._hear_scenario_approved,
            self._judging.hear_retired,
            self._judging.answer,
            self._hear_message,
            lambda agent_id: self.background_tests.cancel(self._workspace_id, agent_id),
        )
        return WorkCommands(parts)

    def _hear_message(self, heard_at: datetime) -> None:
        self._use_times = replace(self._use_times, last_message_at=heard_at)

    def _make_autopilot(self) -> Autopilot:
        parts = AutopilotParts(
            board=self._board,
            handle=lambda command, command_id: self._commands.handle(command, command_id),
            lane=self._turns,
            depth=lambda: self._settings.depth_in_effect,
            check=self._halt.check,
            post=self._events.put,
            carry_on=lambda note: self._seats.planner.carry_on(note),
            drop_carry_ons=lambda: self._seats.planner.drop_carry_ons(),
            carrying_on=lambda: self._seats.planner.carrying_on,
            awaiting_reply=lambda: self._seats.is_awaiting_reply(PLANNER),
            pause=self._desk.agents.pause,
            usage=lambda: self.latest_usage(),
            outages=self._outages,
            announce=self._events.put_nowait,
            save=self._save,
            phase_queued=self._queue_phase,
            phase_opening=self._writing.open_phase,
            scenarios=lambda: self._scenarios.stored,
            fix_cap=lambda: self._verifier.verification.fallback_fixes,
            running=lambda: self._scenario_runs.running,
            waiting=lambda: self._work.waiting_to_merge,
        )
        return Autopilot(parts)

    def _make_handover(self, opens_session: bool) -> Handover:
        parts = HandoverParts(
            self._takeover,
            self._commands,
            self._events,
            lambda: self.owned(),
            lambda: self._switcher.publish_catalog(),
            self._recover,
            self._reread_saved,
            self._detect_owned,
            self._check_modes,
            self._kick_lanes,
            self._start_schedules if opens_session else ignore_change,
            self._start_owned_background,
        )
        return Handover(parts)

    def _kick_lanes(self) -> None:
        if not self._closing:
            self._lanes.kick()

    def _host_greeting(self) -> HostGreeting:
        return HostGreeting(
            lambda: self._keeper.id,
            lambda since: self._events.missed(self._keeper.id, since),
            self._workspace,
            self._no_steps,
            self._read_startup_notes,
            self._leftovers,
            self.start_background,
            lambda: self._closing,
        )

    def _work_turns(self) -> WorkTurns:
        parts = WorkParts(
            self._work,
            self._lanes,
            self._tasks,
            self._desk,
            self._events.put_nowait,
            self._gate,
            lambda: self.latest_usage(),
            lambda: self._states.check(),
            self._lanes.work,
            self._outages,
            self._waits,
            lambda: self._autopilot.note_run(),
            self._appeals,
        )
        turns = WorkTurns(parts)
        self._waits.resume = turns.resume_habitat
        self._appeals.resume = turns.resume_appeal
        return turns

    def _moves_kept_in(self, store: SessionStore) -> RecordMoves:
        names = self._desk.agents.file_names
        hooks = MoveHooks(names, self._events.put, self._seats.tell)
        return RecordMoves(self._tasks, store, self._halt, hooks)

    def _work_lane(self) -> WorkLane:
        desk = self._desk
        tracing = TaskTracing(
            self.telemetry,
            self._workspace_id,
            lambda: self._keeper.id,
            lambda role: desk.agents.runtime(role),
        )
        beside = Beside(
            self._lane,
            self._gate,
            self._coders,
            tracing,
            self._record_moves,
            self._lanes.elsewhere,
            disabled_roles(self._roles()),
            self._outages,
            self._triggers,
            self._sets,
            self._holds,
            self._save,
            self._rebuilds,
            self._waits,
            self._is_habitat_ready,
            self._appeals,
            self._interfaces.hear_landed,
        )
        return WorkLane(self._desk, self._tasks, self._verifier, beside)

    def _check_sets(self, parts: HostParts) -> tuple[MergeHolds | None, SetRuns | None]:
        agents = self.agents
        if agents.tree is None:
            return None, None
        sets = agents.checks.sets
        holds = self._merge_holds(sets, parts.verification, agents.tree)
        return holds, self._set_runs(sets, parts, agents.tree, holds)

    def _set_runs(
        self,
        sets: tuple[CheckSet, ...],
        parts: HostParts,
        tree: CoderTree,
        holds: MergeHolds,
    ) -> SetRuns:
        site = SetSite(
            tree,
            parts.verification.run_step,
            self._events.put,
            self._gate.halted,
            holds.heard,
            self._set_finished,
            self._make_background_seat(),
            self._images,
            self._scenario_runs.read_hidden_files,
            self._hear_set_ended,
            self._scenario_runs.read_hidden_variables,
            clock=parts.clock,
        )
        return SetRuns(sets, site, SetTracing(self.telemetry, self._workspace_id))

    def _make_background_parts(self, parts: HostParts) -> _BackgroundParts:
        reporter = FindingsReporter(
            parts.background_findings,
            self._set_finished,
            lambda: self._desk.agents.review_limits.lens_findings,
        )
        return _BackgroundParts(
            self._make_background_place(parts), _make_findings_reader(parts), reporter
        )

    def _make_background_place(self, parts: HostParts) -> MachinePlace | None:
        tree = parts.agents.tree
        if tree is None:
            return None
        return MachinePlace(
            tree,
            parts.verification.run_step,
            self._images,
            lambda: self.container_memory,
            self._images.memory,
            parts.clock,
            parts.sleep,
            SetTracing(self.telemetry, self._workspace_id).trace_steps,
        )

    async def run_background_round(
        self, request: RoundRequest, started: Callable[[RoundStart], None]
    ) -> RoundEnd:
        """Run a round of a background set, as :data:`~orbit.agent.application.ports.RunRound`
        says; a workspace that isn't a git repository finds it broken before it starts."""
        place = self._background.place
        if place is None:
            return RoundEnd("broken", None, word_work_refusal(NOT_A_REPOSITORY))
        return await place.run(request, started)

    def find_background_sets(self) -> tuple[CheckSet, ...]:
        return find_background_sets(self.agents.checks.sets)

    def find_background_readiness(self) -> Readiness:
        return find_readiness(
            "read_only" if self.read_only else "writable",
            "halted" if self.storage_halted else "running",
            "unproven" if find_proven_slice(self._habitat.record) is None else "proven",
        )

    async def find_branch_commit(self) -> str:
        """The latest commit of the workspace's branch. Raises :class:`TreeFailed` when git can't
        read it, and in a workspace that isn't a git repository."""
        tree = self.agents.tree
        if tree is None:
            raise TreeFailed(word_work_refusal(NOT_A_REPOSITORY))
        return await tree.base_commit()

    async def read_findings(self, set_name: str) -> FindingsRead:
        """Read the findings folder in the kept folder of the background set ``set_name``; a
        workspace that isn't a git repository has none. Raises :class:`FindingsUnread` when it
        can't be listed."""
        return await self._background.read_findings(self._workspace_id, set_name)

    @property
    def findings_reporter(self) -> FindingsReporter:
        return self._background.reporter

    def note(self, message: str) -> None:
        self._events.put_nowait(Notice(message=message))

    def publish(self, event: Event) -> None:
        self._events.put_nowait(event)

    def _make_session_seat(self) -> CheckSeat:
        return CheckSeat(
            lambda: self.check_slots,
            self._workspace_id,
            lambda: self._keeper.id,
            lambda: self.container_memory,
            self._images.memory,
        )

    def _make_coder_seat(self) -> CoderSeat:
        return CoderSeat(lambda: self.coder_slots, self._workspace_id, lambda: self._keeper.id)

    def _make_container_waits(self) -> ContainerWaits:
        return ContainerWaits(
            lambda: self.container_memory,
            self._workspace_id,
            lambda: self._keeper.id,
        )

    def _make_background_seat(self) -> CheckSeat:
        return CheckSeat(
            lambda: self.check_slots,
            self._workspace_id,
            lambda: BACKGROUND,
            lambda: self.container_memory,
            self._images.memory,
        )

    def _merge_holds(
        self, sets: tuple[CheckSet, ...], verification: Verification, tree: CoderTree
    ) -> MergeHolds:
        desk = self._desk
        parts = HoldParts(
            self._tasks,
            lambda: desk.agents.roles,
            tree,
            self._events.put,
            self._store,
            self._halt,
            lambda role: self._lanes.kick_for(role),
            self._rerun_set,
        )
        holds = MergeHolds(holding_sets(sets), verification.fallback_fixes, parts)
        holds.changed = lambda: self._states.check()
        holds.released = self._release_waiting
        if self._lane is not None:
            self._lane.holds = holds
        return holds

    def _release_waiting(self) -> None:
        self._work.release()

    def _rerun_set(self, name: str, trigger: str) -> None:
        assert self._sets is not None
        self._sets.run(name, trigger)

    async def _open_session(self) -> None:
        engine = self._triggers
        queued = await self._switcher.between_switches(engine.started)
        engine.run(queued)
        self._start_schedules()

    def _start_schedules(self) -> None:
        if self._closing:
            return
        self._schedules.start(scheduled_crons(self._desk.agents.triggers))

    async def _fire_scheduled(self, names: tuple[str, ...]) -> None:
        engine = self._triggers
        queued = await self._switcher.between_switches(lambda: engine.scheduled(names))
        engine.run(queued)

    async def _fire_scenario_saved(self) -> None:
        engine = self._triggers
        engine.run(await engine.fire_scenario_saved())

    async def _set_finished(self, outcome: SetOutcome) -> bool:
        engine = self._triggers
        lane = self._lane
        if lane is not None:
            booked = await self._switcher.between_switches(lambda: lane.set_finished(outcome))
            return bool(booked)
        queued = await self._switcher.between_switches(lambda: engine.set_finished(outcome))
        engine.run(queued)
        return bool(queued)

    @property
    def workspace_id(self) -> str:
        return self._workspace_id

    @property
    def path(self) -> str | None:
        return self._workspace

    @property
    def identities(self) -> IdentityStates | None:
        containers = self._desk.agents.containers
        return None if containers is None else containers.identities

    @property
    def display_name(self) -> str:
        return self._workspace or self._workspace_id

    @property
    def managed(self) -> bool:
        return self._managed

    @property
    def activity(self) -> Activity:
        return self._activity.now()

    @property
    def settings(self) -> Settings:
        return self._settings.current

    @property
    def scenarios(self) -> Scenarios:
        return self._scenarios

    @property
    def saved_session(self) -> SessionKeeper:
        return self._keeper

    def _model_aliases(self, role: str) -> ModelAliases | None:
        return self._desk.agents.model_aliases(role)

    def _planner_role(self) -> Role | None:
        return self._desk.agents.roles.get(PLANNER)

    @property
    def agents(self) -> Agents:
        return self._desk.agents

    @property
    def verification(self) -> Verification:
        return self._verifier.verification

    @property
    def read_only(self) -> bool:
        return self._takeover.read_only

    @property
    def owner(self) -> WorkspaceOwner | None:
        return self._owner if self._takeover.read_only else None

    @property
    def storage_halted(self) -> bool:
        return self._halt.halted

    @property
    def outbox(self) -> Outbox:
        return self._events

    @property
    def connections(self) -> Connections:
        return self._connections

    @property
    def place(self) -> Place:
        return Place(self._events, self._events.stamp, self._connections)

    @property
    def greeting(self) -> HostGreeting:
        return self._greeting

    async def entry(self) -> WorkspaceEntry:
        return await self._switcher.entry()

    @property
    def pending_tasks(self) -> int:
        return self._board.pending

    def find_task_status(self, task_id: str, session: str | None) -> TaskStatus | None:
        if session is not None and session != self._keeper.id:
            return None
        task = self._board.find(task_id)
        return None if task is None else task.status

    @property
    def log_size(self) -> int:
        return self._store.log_size()

    @property
    def roles(self) -> dict[str, Role]:
        return enabled_roles(self._roles())

    @property
    def listed_roles(self) -> tuple[ListedRole, ...]:
        return list_roles(self._roles(), self.personal, self.usage_unknown)

    @property
    def personal(self) -> frozenset[str]:
        return self._desk.agents.personal

    @property
    def usage_unknown(self) -> frozenset[str]:
        return self._desk.agents.usage_unknown

    @property
    def triggers(self) -> tuple[TriggerEntry, ...]:
        return trigger_entries(self._desk.agents.triggers, self._roles())

    @property
    def lanes(self) -> tuple[str, ...]:
        return self._lanes.names

    @property
    def conversational(self) -> tuple[str, ...]:
        return self._seats.names

    def _roles(self) -> Mapping[str, Role]:
        return self._desk.agents.roles

    async def attach(self, connection: SessionConnection, session: str) -> None:
        """Raises :class:`Refused` for a session there's none of."""
        await self._views.attach(connection, session)

    @property
    def closing(self) -> bool:
        return self._closing

    async def open_latest(self) -> None:
        self._use_times = replace(self._use_times, opened_at=self._tasks.now())
        for summary in await self._keeper.summaries():
            if summary.locked or summary.unreadable is not None:
                continue
            with suppress(Refused):
                await self._switcher.activate(ActivateSession(session=summary.id))
                return

    def find_use_state(self) -> UseState:
        """Whether the workspace is in use, by its counted tasks and the person's last message
        since :meth:`open_latest` opened it; never before."""
        times = self._use_times
        if times.opened_at is None:
            return NotInUse()
        return find_use_state(
            self._tasks.now(), times.opened_at, times.last_message_at, self._board.tasks
        )

    async def hold_auto(self, session: str) -> None:
        """Disarm the auto wake-up of the session ``session``, if it's the open one, until its
        planner hears a message, leaving the work running in it to finish; nothing once closing."""
        if self._closing or session != self._keeper.id:
            return
        await self._autopilot.stop()

    def build_habitat(self) -> None:
        """Raises :class:`Refused` once closing, when habitats are off, without a builder or a
        Dockerfile to build, and while a build runs or is about to."""
        if self._closing:
            raise Refused(INVALID, STOPPING)
        builder = self._builder
        activity: BuildActivity = "idle" if builder is None else builder.activity
        record = None if builder is None else self._habitat.record
        checked = check_build(record, activity)
        if isinstance(checked, BuildBlocked):
            raise refuse_build(checked.reason)
        assert builder is not None
        builder.start(ASKED)

    async def confirm_habitat(self, command: ConfirmHabitat) -> None:
        """Raises :class:`Refused` once closing, and when no proposal awaits."""
        if self._closing:
            raise Refused(INVALID, STOPPING)
        if self._proposals is None:
            raise refuse_confirmation(NOTHING_AWAITING)
        await self._proposals.confirm(command.verify, command.allowed_hosts)
        await self._tell_gateway()

    async def read_memory_use(self) -> MemoryUse:
        """Raises :class:`Refused` once closing, and :class:`ReadFailed` when the store can't list
        the turns."""
        if self._closing:
            raise Refused(INVALID, STOPPING)
        turns = await self._store.list_turn_memory([self._workspace_id])
        return show_memory_use(self._workspace_id, turns)

    def check_addressed(self, connection: SessionConnection, session: str | None) -> None:
        """Raises :class:`Refused` when ``session`` names one other than the session
        ``connection`` views."""
        self._views.check_addressed(connection, session)

    async def handle(
        self, command: HostCommand, command_id: str, connection: SessionConnection
    ) -> Disposition:
        """Raises :class:`Refused` once closing, while the session is halted but for
        ``ResumeStorage``, and for a command a read-only view doesn't let through."""
        self._views.admit(connection, command)
        self._check_modes(command)
        if isinstance(command, ResumeStorage):
            await self._resume.resume()
            self.background_tests.kick_for(self._workspace_id)
            return HANDLED
        if isinstance(command, Attach):
            await self._views.attach(connection, command.session)
            return HANDLED
        if isinstance(command, ActivateSession | NewSession):
            await self._activate(command, connection)
            return HANDLED
        return await self._handle(command, command_id, connection)

    def _check_modes(self, command: HostCommand) -> None:
        if self._closing:
            raise Refused(INVALID, STOPPING)
        if not isinstance(command, ResumeStorage):
            self._halt.check()

    async def _activate(
        self, command: ActivateSession | NewSession, connection: SessionConnection
    ) -> None:
        left = await self._switcher.activate(command)
        if isinstance(left, AlreadyOpen):
            await self._views.attach(connection, self._keeper.id)
        elif left is not None:
            await self._views.activated(left)

    async def _handle(
        self,
        command: RenameSession
        | DeleteSession
        | WorkCommand
        | History
        | ShowTask
        | TakeOwnership
        | ReportCommand
        | ShowScenario
        | ShowFinding,
        command_id: str,
        connection: SessionConnection,
    ) -> Disposition:
        if isinstance(command, History | ShowTask):
            await self._answer_history(command)
        elif isinstance(command, ListReports | ShowReport | DeleteReport):
            await self._answer_reports(command, connection)
        elif isinstance(command, ShowScenario | ShowFinding):
            await self._show(command, connection)
        elif isinstance(command, RenameSession | DeleteSession):
            await self._change_saved(command)
        elif isinstance(command, TakeOwnership):
            await self._handover.answer(command, command_id)
        else:
            await self._wait_habitat_detected()
            self._check_modes(command)
            self._switcher.stay()
            return await self._commands.handle(command, command_id)
        return HANDLED

    async def _wait_habitat_detected(self) -> None:
        if self._habitat.phase is not DetectionPhase.NOT_STARTED:
            await self._habitat.wait_detected()

    async def _answer_history(self, command: History | ShowTask) -> None:
        history = self._history
        answer = await (
            history.page(command) if isinstance(command, History) else history.show_task(command)
        )
        if answer is not None:
            await self._events.put(answer)

    async def _answer_reports(self, command: ReportCommand, connection: SessionConnection) -> None:
        await self._reports.answer(command, connection.publish_here)

    async def _show(
        self, command: ShowScenario | ShowFinding, connection: SessionConnection
    ) -> None:
        shown = await self._read_shown(connection.viewed_session_id, command)
        await connection.publish_here(shown)

    async def _read_shown(
        self, session_id: str, command: ShowScenario | ShowFinding
    ) -> ScenarioShown | FindingShown:
        match command:
            case ShowScenario(scenario_id=scenario_id):
                current_span().set_attributes({AttributeKey.SCENARIO_ID: scenario_id})
                return await self._scenarios.show(session_id, command)
            case ShowFinding(task_id=task_id):
                current_span().set_attributes({AttributeKey.TASK_ID: task_id})
                return await show_stored_finding(self._store, session_id, command)
            case _:
                assert_never(command)

    async def _change_saved(self, command: RenameSession | DeleteSession) -> None:
        if isinstance(command, RenameSession):
            if await self._switcher.change_saved(command):
                self._views.renamed(command.session_id, command.name)
            return
        await self._views.check_deletable(command.session_id)
        if await self._switcher.change_saved(command):
            await self._views.deleted(command.session_id)

    def _restart_background(self) -> None:
        self._lanes.kick()
        if self._sets is not None:
            self._sets.restart()
        self._release_waiting()
        self._seats.start_waiting()
        self._seats.restart_expiry()
        self._tool_calls.unpause()

    def _trigger_engine(self) -> TriggerEngine:
        hooks = TriggerHooks(
            lambda role: self._lanes.kick_for(role),
            self._run_check,
            lambda: self._scenario_runs.count_ready(),
            lambda state: self._judging.hear_landed(state),
        )
        return TriggerEngine(self._desk, self._tasks, hooks)

    def _review_lane(self, parts: HostParts) -> ReviewLane | None:
        desk = self._desk
        tree = desk.agents.tree
        if not desk.agents.review or tree is None:
            return None
        roles = desk.agents.roles
        if not find_lane_reviewers(roles) or review_lane(roles) == merging_lane(roles):
            return None
        enabled = enabled_roles(roles)
        planner = ReviewPlanner(
            desk.agents.review_limits, lambda: can_queue_reviews(desk.agents.triggers, enabled)
        )
        hooks = ReviewHooks(
            lambda: self._turns.wake(),
            self._reviews_changed,
            self._gate,
            ReviewTracing(self.telemetry, self._workspace_id, lambda: self._keeper.id),
            self._paused,
            self._events.put_nowait,
            self._pauses,
            self._triggers,
            self._is_habitat_ready,
            self._make_proof_runs(parts, tree),
            self._make_proof_store(parts),
            FindingDetails(parts.store, lambda: self._keeper.id),
        )
        lane = ReviewLane(desk, self._tasks, planner, hooks)
        desk.suggest = lane.suggest
        desk.report_finding = lane.report
        desk.cannot_prove = lane.cannot_prove
        desk.attach_proof = lane.attach_proof
        desk.dismiss_finding = lane.dismiss
        desk.verify_finding = lane.verify
        desk.completion_refusal = lane.completion_refusal
        return lane

    def _make_proof_runs(self, parts: HostParts, tree: CoderTree) -> ProofRuns | None:
        made = parts.habitat_checkouts
        if made is None:
            return None
        site = ProofSite(
            tree,
            made.checkouts,
            self._verifier.verification.run_step,
            self._events.put,
            self._make_session_seat(),
            self._images,
            self._list_kept_paths,
            self._list_session_commands,
            self._desk.agents.spec_folder,
        )
        return ProofRuns(site)

    def _make_proof_store(self, parts: HostParts) -> ProofStore | None:
        if parts.habitat_checkouts is None:
            return None
        site = ProofStoreSite(
            self._store,
            self._halt,
            parts.clock,
            lambda: self._keeper.id,
            self._carries,
            lambda filing: self._proof_scenarios.hear_given(filing),
        )
        return ProofStore(site)

    def _make_fails_before(self, parts: HostParts) -> CheckFailsBefore:
        desk = self._desk
        tree = desk.agents.tree
        verification = self._verifier.verification
        changed_paths, open_tree_files = verification.changed_paths, verification.open_tree_files
        runs = None if tree is None else self._make_proof_runs(parts, tree)
        if tree is None or runs is None or changed_paths is None or open_tree_files is None:
            return self._verifier.fails_before
        site = FailsBeforeSite(
            tree,
            lambda task_id: self._work.find_work_start(task_id),
            runs,
            changed_paths,
            open_tree_files,
            lambda: desk.agents.checks.test_paths,
            desk.agents.spec_folder,
            self._events.put,
        )
        return FailsBefore(site).check

    def _lane_runners(self) -> tuple[LaneRunner, ...]:
        desk = self._desk
        roles = desk.agents.roles
        taken = {merging_lane(roles), *((self._lane.runner.lane,) if self._lane else ())}
        post = self._events.put_nowait
        parts = LaneParts(
            desk, self._tasks, self._gate, self._paused, post, self._pauses, self._is_habitat_ready
        )
        slots = desk.agents.scenario_slots
        return tuple(
            LaneRunner(lane, names, parts, slots=count_lane_slots(roles, lane, slots))
            for lane, names in task_lanes(roles).items()
            if lane not in taken
        )

    def _session_lanes(self) -> Lanes:
        review = (self._lane.runner,) if self._lane else ()
        runners = (*review, *self._runners)
        return Lanes(merging_lane(self._roles()), runners, lambda: self._seats.lanes)

    @property
    def _pauses(self) -> RuntimePauses:
        return _LanePauses(lambda: self._turns)

    def _paused(self) -> str | None:
        return self._turns.runtime_paused

    async def _reviews_changed(self) -> None:
        assert self._lane is not None
        await self._review_count.save(self._lane.planner.super_count)
        await self._save()

    async def _load_saved(self) -> None:
        await self._reread_scenarios()
        await self._load_review_count()
        if self._holds is not None:
            await self._holds.restore()

    async def _load_review_count(self) -> None:
        if self._lane is not None:
            await self._review_count.count_on(self._lane.planner)

    async def _reread_scenarios(self) -> None:
        await self._switcher.between_switches(self._reopen_scenarios)

    async def _reopen_scenarios(self) -> None:
        await self._scenarios.reopen(self._keeper.id)
        await self._queue_undecided_lines()
        self._fire_retried_scenarios()

    async def _reopen(self, session_id: str) -> None:
        await self._open_scenarios(session_id)
        self._clean_up_recipes()

    async def _open_scenarios(self, session_id: str) -> None:
        await self._scenarios.open(session_id)
        await self._queue_undecided_lines()
        self._fire_retried_scenarios()

    async def _queue_undecided_lines(self) -> None:
        if not self._closing and not self._takeover.read_only:
            await self._decide_listings()
        await self._queue_late_lines()

    def _fire_retried_scenarios(self) -> None:
        if not self._closing and not self._takeover.read_only:
            self._scenario_runs.fire_retried(SCENARIO_SET)

    async def _decide_listings(self) -> None:
        try:
            await self._scenarios.decide_listings(self._board.tasks, self._writing.opening)
        except StoreFailed as error:
            current_span().error(word_listings_undecided(str(error)), error)

    def _approve_line(
        self, stored: StoredScenario, approved_by: ScenarioApprover
    ) -> StoredScenario | ScenarioRefused:
        return approve_line(stored, self._board.tasks, self._writing.opening, approved_by)

    async def _hear_scenario_approved(self, stored: StoredScenario) -> None:
        await self._judging.queue_arbiter(stored)
        await self._queue_late_lines()

    async def _queue_phase(self, task_ids: Sequence[str]) -> None:
        await self._writing.queue_phase(task_ids, self._autopilot.phase)
        await self._mark_listed()

    async def _queue_late_lines(self) -> None:
        if not self._closing and not self._takeover.read_only:
            await self._writing.queue_late_lines()
            await self._mark_listed()

    async def _mark_listed(self) -> None:
        try:
            await self._scenarios.mark_listed(self._board.tasks)
        except StoreFailed as error:
            current_span().error(word_lines_unmarked(str(error)), error)

    async def _reread_saved(self) -> None:
        await self._reread_scenarios()
        if self._lane is not None:
            await self._review_count.recount_on(self._lane.planner)
        if self._holds is not None:
            await self._holds.restore()

    async def _detect_owned(self) -> None:
        self._start_detection(self._habitat)
        await self._habitat.wait_detected()

    async def _save(self) -> None:
        await self._switcher.save()

    async def _publish_agents(self, event: Event) -> None:
        await self._accounting.publish(event)

    def _step_names(self) -> tuple[str, ...]:
        return self._verifier.step_names

    async def close(self) -> None:
        """Stop the background work, then what could wake the work lane, then the turns, the
        agents and the usage, then save the session and end its log and every connection's stream;
        each is stopped even if one before it fails or the close is cancelled."""
        self._closing = True
        await close_all(self._stops())

    def _stops(self) -> list[Callable[[], Awaitable[None]]]:
        stops: list[Callable[[], Awaitable[None]]] = [
            self._halt.close,
            self._takeover.close,
            self._count_loader.close,
            self._opening.close,
            self._schedules.close,
            self._copy_dropping.close,
            self._detecting.close,
            self._recipe_cleanup.close,
            self._scenario_runs.close,
        ]
        if self._proposals is not None:
            stops.append(self._proposals.close)
        if self._builder is not None:
            stops.append(self._builder.close)
        stops += [self._decline_tool_calls, self._autopilot.close]
        stops += self._work_stops(self._stop_turns, final=True)
        stops += [self._seats.close_retired, self._seats.close, self._desk.stop]
        stops += [self._usage.close, self._save, self._keeper.close]
        stops += [self._events.close, self._end_connections]
        return stops

    async def _decline_tool_calls(self) -> None:
        self._tool_calls.decline_all()

    async def _end_connections(self) -> None:
        self._connections.end()

    async def _stop_turns(self) -> None:
        await self._turns.close()
        await self._seats.stop_turns(final=True)

    async def _halt_turns(self) -> None:
        self._tool_calls.pause()
        await self._turns.stop_turn()
        await self._seats.stop_turns(final=False)

    async def _stop_work(self) -> None:
        await close_all(self._work_stops(self._halt_turns, final=False))

    def _work_stops(
        self, stop_turns: Callable[[], Awaitable[None]], *, final: bool
    ) -> list[Callable[[], Awaitable[None]]]:
        parts = (self._lane, *self._runners, self._sets)
        stops: list[Callable[[], Awaitable[None]]] = [
            p.close if final else p.stop for p in parts if p is not None
        ]
        return [*stops, self._work.stop_releasing, stop_turns]

    def check_state(self) -> None:
        self._states.check()

    def start_background(self) -> None:
        if self._started:
            return
        self._started = True
        self._count_loader.start(self._load_saved())
        if self._opens:
            self._opening.start(self._open_session())
        self._takeover.start()
        if not self._takeover.read_only:
            self._start_owned_background()

    def _start_owned_background(self) -> None:
        if self._owned_started:
            return
        self._owned_started = True
        tree = self._desk.agents.tree
        if tree is not None:
            self._copy_dropping.start(drop_left_copies(tree, self._events.put))
        self._start_detection(self._habitat)

    def _start_detection(self, detection: HabitatDetection) -> None:
        if not detection.start():
            return
        self._detecting.ended = partial(self._end_detection, detection)
        if not self._detecting.start(self._open_habitat(detection)):
            self._end_detection(detection)

    def _end_detection(self, detection: HabitatDetection) -> None:
        detection.stop_waiting()
        self.background_tests.kick_for(self._workspace_id)

    async def _open_habitat(self, detection: HabitatDetection) -> None:
        proposals = self._proposals
        await (detection.detect() if proposals is None else proposals.open())
        await self._open_recipe_images()
        await self._switcher.between_switches(self._check_recipes)
        attributes = {AttributeKey.WORKSPACE_ID: self._workspace_id}
        with self.telemetry.span(SpanName.HABITAT_GATEWAY, attributes):
            await self._tell_gateway()
        await self._switcher.between_switches(self._work.recheck_habitat)

    async def _check_recipes(self) -> None:
        self._clean_up_recipes()

    async def _open_recipe_images(self) -> None:
        try:
            await self._recipe_images.open()
        except ReadFailed as error:
            current_span().error(str(error), error)

    def _run_check(self, checks: str, trigger: str) -> None:
        if checks == SCENARIO_SET:
            self._scenario_runs.fire(trigger)
        elif self._sets is not None:
            self._sets.run(checks, trigger)

    def _read_startup_notes(self) -> tuple[str, ...]:
        return (
            *self._owner_notes,
            *dict.fromkeys(self._desk.agents.checks.skipped),
            *self._startup_notes,
        )

    def _no_steps(self) -> bool:
        return self._verification_state() == "missing"

    def _verification_state(self) -> VerificationState:
        return verification_state(self._verifier.task_checks)

    async def _leftovers(self) -> list[str]:
        tree = None if self._takeover.read_only else self._desk.agents.tree
        return await tree.leftovers() if tree else []

    async def _snapshot(self, last_active: datetime | None = None) -> Shown:
        return await self._snapshots.snapshot(last_active)


def _find_no_lens(stored: StoredProof) -> str | None:
    return None
