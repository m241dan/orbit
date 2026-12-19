"""The application's core: one workspace's backend, which the control plane routes the
frontends' commands to.

It takes commands from the frontends, asks the domain what follows from them, drives the
ports to do it, and reports what happened as events.
"""

from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial

from orbit.agent.application.autopilot import Autopilot, AutopilotParts
from orbit.agent.application.check_slots import BACKGROUND, CheckSeat, CheckSlots
from orbit.agent.application.closing import close_all
from orbit.agent.application.coder_slots import CoderSeat, CoderSlots
from orbit.agent.application.connection import Connections, Place, SessionConnection
from orbit.agent.application.container_memory import UNLIMITED
from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.conversation_seats import ConversationSeats
from orbit.agent.application.desk import AgentDesk, Agents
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
from orbit.agent.application.lane_runner import LaneParts, LaneRunner, Lanes, RuntimePauses
from orbit.agent.application.lanes import Background, SessionGate
from orbit.agent.application.limit_pause import LimitPause
from orbit.agent.application.log_writer import Overflow
from orbit.agent.application.memory_gate import MemoryGate, MemorySeat
from orbit.agent.application.merge_holds import HoldParts, MergeHolds
from orbit.agent.application.outbox import Outbox, Shown
from orbit.agent.application.pair_parking import PairParking, PodParts
from orbit.agent.application.planner_seat import SeatHooks
from orbit.agent.application.planner_trace import PlannerTracing
from orbit.agent.application.ports import (
    CoderTree,
    ContractFilesFailed,
    Fallback,
    HabitatRuntime,
    MountContract,
    RepositoryLock,
    RuntimeFailed,
    SessionStore,
    UsageLedger,
    WriteContract,
)
from orbit.agent.application.ports import Place as ProcessPlace
from orbit.agent.application.record_moves import MoveHooks, RecordMoves
from orbit.agent.application.reports import ReportCommand, Reports
from orbit.agent.application.review_count import ReviewCount
from orbit.agent.application.review_lane import ReviewHooks, ReviewLane
from orbit.agent.application.review_trace import ReviewTracing
from orbit.agent.application.role_copies import RoleCopies, copy_ttls, saved_copies
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.schedules import (
    FiredTimes,
    ScheduleClock,
    ScheduleParts,
    Schedules,
)
from orbit.agent.application.session_state import SessionStates, StateParts
from orbit.agent.application.set_runs import SetRuns, SetSite
from orbit.agent.application.set_trace import SetTracing
from orbit.agent.application.settings import SessionSettings
from orbit.agent.application.startup_check import CheckSite, StartupCheck
from orbit.agent.application.startup_trace import StartupTracing
from orbit.agent.application.storage_halt import HaltHooks, StorageHalt
from orbit.agent.application.storage_resume import ResumeParts, StorageResume
from orbit.agent.application.switcher import (
    SessionCommand,
    SessionSwitcher,
    SwitchParts,
)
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
    mount_no_contract,
)
from orbit.agent.application.task_trace import TaskTracing
from orbit.agent.application.tasks import IdMaker, Tasks, make_id
from orbit.agent.application.tool_call_approvals import ToolCallApprovals
from orbit.agent.application.triggers import TriggerEngine, TriggerHooks
from orbit.agent.application.usage_accounting import AccountParts, UsageAccounting
from orbit.agent.application.usage_recorder import UsageRecorder
from orbit.agent.application.verifier import Verification, Verifier
from orbit.agent.application.views import SessionViews, ViewParts
from orbit.agent.application.work_commands import (
    CommandParts,
    QueuedWork,
    WorkCommand,
    WorkCommands,
)
from orbit.agent.application.work_lane import Beside, WorkLane
from orbit.agent.application.work_turns import WorkParts, WorkTurns
from orbit.agent.application.workspace_pairs import WorkspacePairs
from orbit.agent.domain.activity import Activity
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.catalog import trigger_entries
from orbit.agent.domain.containers import UNNAMED_ORBIT
from orbit.agent.domain.contract_changes import SideEnd, SideStop, find_side_end
from orbit.agent.domain.habitat_proofs import choose_test_access
from orbit.agent.domain.habitat_settings import (
    HabitatConfig,
    HabitatSettings,
    find_memory_limit,
)
from orbit.agent.domain.habitats import (
    BuildActivity,
    BuildBlocked,
    BuilderReady,
    HabitatMode,
    HabitatRecord,
    HabitatsOff,
    NoBuilder,
    check_build,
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
from orbit.agent.domain.refusals import STOPPING, Refused
from orbit.agent.domain.reviews import ReviewPlanner
from orbit.agent.domain.role_lanes import merging_lane, review_lane, task_lanes
from orbit.agent.domain.roles import Role, disabled_roles, enabled_roles
from orbit.agent.domain.run_images import check_habitat_ready
from orbit.agent.domain.run_proxy import word_gateway_failure
from orbit.agent.domain.runtimes import ModelAliases
from orbit.agent.domain.storage import StorageSettings
from orbit.agent.domain.tools import HABITAT_TOOLS
from orbit.agent.domain.triggers import (
    SetOutcome,
    VerificationState,
    can_queue_reviews,
    scheduled_crons,
    verification_state,
)
from orbit.agent.domain.usage_limits import Outages, RuntimeStop
from orbit.agent.domain.verification import CheckSet, StepFailed, StepOutcome, VerificationStep
from orbit.execution import ignore_change
from orbit.execution.sleeping import Sleep, sleep_for
from orbit.protocol import (
    HANDLED,
    INTERNAL,
    INVALID,
    PLANNER,
    REVIEW_ROLES,
    TASK_CHECKS,
    ActivateSession,
    Attach,
    ConfirmHabitat,
    DeleteReport,
    DeleteSession,
    Disposition,
    ErrorOccurred,
    Event,
    History,
    ListReports,
    MergeHold,
    NewSession,
    Notice,
    RenameSession,
    ResumeStorage,
    Settings,
    ShowReport,
    TakeOwnership,
    TaskStatus,
    TriggerEntry,
    UsageChanged,
    WorkspaceEntry,
)
from orbit.protocol.habitats import HABITATS_OFF, NOTHING_AWAITING
from orbit.tracing import AttributeKey, NoTelemetry, SpanName, Telemetry, current_span


def _make_run_site(parts: HostParts) -> RunSite | None:
    """Where the workspace's turns, steps and builds start their containers: through the
    ``parts``' runtime, holding their images in one set, each container's memory limited as
    the ``parts``' habitats settings say and labelled with their orbit's id, if habitats are
    enabled and there's a runtime; none otherwise. The host builds it once, and its turns,
    verifications, named sets and habitat builds share it."""
    runtime = parts.habitat_runtime
    if not parts.habitats.enabled or runtime is None:
        return None
    return RunSite(runtime, HeldImages(), find_memory_limit(parts.habitats), parts.orbit_id)


def _choose_step_images(
    parts: HostParts,
    detection: HabitatDetection | None,
    run_site: RunSite | None,
    find_env: Callable[[], Awaitable[Mapping[str, str]]],
) -> StepImages:
    """Where verification steps run: in containers from the slice of the habitat ``detection``
    holds, as it holds it when each run starts, started at ``run_site``, mounting their mirror,
    if habitats are enabled and there's a run site and checkouts to build it with, each given
    the variables ``find_env`` gives and the test Podman if the ``parts``' ``[habitat]`` table
    asks for it; on the host otherwise. The host builds it once, and its
    verifications and named sets share it."""
    made = parts.habitat_checkouts
    if detection is None or run_site is None or made is None:
        return StepImages()
    site = ContainerSite(
        run_site,
        parts.workspace_id,
        made.mirror,
        lambda: detection.record,
        made.checkouts,
        find_env,
        choose_test_access(parts.habitat_config),
    )
    return StepImages(site)


def _make_startup_notes(parts: HostParts) -> tuple[str, ...]:
    """The notes the ``parts``' host starts with: a notice naming their ``owner`` first, if
    another orbit owns the repository, then their ``startup_notes``."""
    owner_notes = () if parts.owner is None else (read_only_note(parts.owner),)
    return (*owner_notes, *parts.startup_notes)


def _make_habitat_checkouts(parts: HostParts) -> NumberedCheckouts | None:
    """The habitat checkouts the builder and its proposals share, made in the ``parts``'
    checkouts, if there are any; none otherwise."""
    made = parts.habitat_checkouts
    return None if made is None else NumberedCheckouts(made.checkouts, parts.workspace_id)


NO_STEP_RUNNER = "This orbit was given no way to run verification steps."
"""The output of a step run by a host given no verification, which starts with no steps."""


async def _run_no_step(step: VerificationStep, root: str, place: ProcessPlace) -> StepOutcome:
    """Fail ``step``, run at ``root`` in ``place``, as a host given no verification can run no
    step."""
    return StepFailed(NO_STEP_RUNNER)


_NO_VERIFICATION = Verification(_run_no_step)
_DEFAULT_STORAGE = StorageSettings()
_DEFAULT_HABITATS = HabitatSettings()
_NO_TELEMETRY = NoTelemetry()
_UTC_SCHEDULES = ScheduleClock()

UNREGISTERED_WORKSPACE = "unregistered"
"""The id of a host's workspace when it's given none, as one with no store isn't registered."""

NO_REPORTS_KEPT = "This orbit has no store to keep reports in."


async def _unannounced(entry: WorkspaceEntry) -> None:
    """Tell no one of ``entry``, as a host no control plane serves has no one to tell."""


async def _nothing_parked() -> Sequence[str]:
    """No notes, as a host given no fallback files to recover recovers none."""
    return ()


@dataclass(frozen=True)
class _LanePauses:
    """Pauses runtimes through the work lane's ``turns``, made after the lanes that use this."""

    turns: Callable[[], WorkTurns]

    def pause_for(self, stop: RuntimeStop, error: str) -> bool:
        return self.turns().pause_for(stop, error)

    def heard_from(self, runtime: str) -> None:
        self.turns().heard_from(runtime)


@dataclass(frozen=True, kw_only=True)
class HostParts:
    """What a :class:`WorkspaceHost` is built from, each with a default, so a caller gives only
    those it has; :class:`WorkspaceHost` says what each does. They're its ``settings``,
    ``verification`` (with no way to run a step unless given), ``agents``,
    ``workspace`` and ``workspace_id``, whether to ``check_at_startup``, raising
    ``session_started``, the ``store`` its sessions are saved in, the ``clock``, ``new_id``,
    ``pinned``, ``pick_session``, ``name``, ``startup_notes`` and ``storage`` of its sessions,
    the ``fallback`` and ``recover`` of a halt, the ``owner``, ``lock``, ``lock_retry`` and
    ``lock_declined_retry`` of a takeover, whether it's ``managed``, the ``ledger`` its usage is
    recorded in, the ``telemetry`` it's traced with, the ``schedule_clock`` its ``schedule``
    triggers tell the time by, what its takeover and its copies' checks ``sleep`` with, and the
    user's ``habitats`` settings and the project's ``habitat_config``, its ``[habitat]``
    table, by which its habitat is detected, the ``habitat_runtime`` its turns, steps and
    builds start their containers with and the ``habitat_checkouts`` its habitat is built and
    proven in, when habitats are enabled, and the ``orbit_id`` of the orbit serving it, by
    which its run containers are labelled."""

    settings: Settings | None = None
    verification: Verification = _NO_VERIFICATION
    agents: Agents | None = None
    workspace: str | None = None
    check_at_startup: bool = False
    workspace_id: str = UNREGISTERED_WORKSPACE
    store: SessionStore | None = None
    clock: Clock = local_now
    new_id: IdMaker = make_id
    pinned: Collection[str] = ()
    pick_session: bool = False
    name: str | None = None
    startup_notes: Sequence[str] = ()
    storage: StorageSettings = _DEFAULT_STORAGE
    fallback: Fallback | None = None
    recover: Callable[[], Awaitable[Sequence[str]]] = _nothing_parked
    owner: WorkspaceOwner | None = None
    lock: RepositoryLock | None = None
    lock_retry: timedelta = RETRY
    lock_declined_retry: timedelta = DECLINED_RETRY
    managed: bool = False
    ledger: UsageLedger | None = None
    telemetry: Telemetry = _NO_TELEMETRY
    schedule_clock: ScheduleClock = _UTC_SCHEDULES
    sleep: Sleep = sleep_for
    habitats: HabitatSettings = _DEFAULT_HABITATS
    habitat_config: HabitatConfig | None = None
    habitat_runtime: HabitatRuntime | None = None
    habitat_checkouts: HabitatCheckouts | None = None
    orbit_id: str = UNNAMED_ORBIT


_NO_PARTS = HostParts()


class WorkspaceHost:
    """One workspace's backend: takes the commands the control plane routes to it, runs work in
    the background and publishes its events. The collaborators and settings named below, from
    ``settings`` to ``telemetry``, are the fields of its ``parts``.

    The session owns the task board and reports it whole on every change. It starts the lanes
    of the conversational roles, whose turns answer prompts, and a lane for each lane of the
    enabled task roles: the work lane, the one whose roles merge, runs its tasks on the user's
    asking, and the others start theirs by themselves, each on a ``LaneRunner``.
    ``ConversationSeats`` holds a seat for the planner and for each other enabled conversational
    role, each with its own conversation, settings and turns in its role's lane; ``WorkLane``
    holds the rules of a task run: verification and fixes;
    ``WorkTurns`` decides when it runs; ``ReviewLane`` queues the reviews and runs them on the
    runner of the review roles' lane, if that isn't the work lane; ``SessionSwitcher`` switches
    between saved sessions; ``WorkCommands`` handles the other commands; ``SessionHistory``
    answers ``History``; ``SessionActivity``, ``SessionSnapshots`` and ``CatalogEntries``
    assemble what the frontends see of it, and ``UsageAccounting`` charges what its agents'
    turns cost. Its ``Outbox`` stamps its
    events, in envelopes naming the workspace by ``workspace_id``, and its ``Connections`` route
    them among the connections the control plane makes, whose ``Handshake`` greets each with
    the :attr:`greeting` as it first attaches here. Commands from every connection are handled
    as they arrive. Its catalog entry says it's ``managed`` if it's a clone orbit made.

    With ``check_at_startup``, starting its background work raises ``session_started``, as it
    opens the workspace with its session, unless read-only, and never again as it switches
    sessions, its ``verification`` field as the ``verification`` steps, the task checks, say;
    the agents hold the task checks, and a host without agents has none. A
    trigger on it with ``checks = "task-checks"``, such as ``startup-check``, runs those steps
    once in the background, on the base commit, where the agents work, once the session isn't
    halted; the step that fails raises ``startup_check_failed``, whose ``startup-fix`` trigger
    adds a draft task to fix it, unless the coder is disabled. A trigger with ``checks`` naming
    one of ``verification``'s sets, on whatever event, runs that set in the background, in a
    snapshot of the base's latest commit, while the agents work in a tree; one more run is queued
    if it fires while the set runs, and a halt cancels the runs as it does the startup check. A
    host without agents fires no triggers.

    Once ``session_started``'s triggers have fired, the enabled ``schedule`` triggers, as they
    stand then, fire on the ``schedule_clock``: once each that came due since it last fired,
    then each time it comes due, until the host closes, the time each last fired kept in
    ``store``, per repository. They raise ``schedule`` as any event is raised, so their tasks
    wait in their lanes as other triggers' do, and a set already running runs once more. A
    read-only host starts them only as it takes the repository over, after the work queued,
    without raising ``session_started``.

    Without task checks, tasks run all the same, and their work lands unverified.

    A disabled role is left out of its catalog entries: its agents, the triggers that queue its
    tasks and its lane, unless an enabled role shares it; it queues no reviews, and the work
    asked of it is refused.

    A task whose role works in the worktree, such as a coder's, takes one of
    :attr:`coder_slots` as it starts, waiting in line for one while every one is taken, and
    gives it back once it ends; the control plane serving the host shares its slots across its
    workspaces. Each check run, a task's verification, an agent's ``run_check``, the startup
    check or a named set's run, takes one of :attr:`check_slots` likewise for its whole run; the
    open session's activity says where its verification or ``run_check`` waits in line, and a
    switch of session drops its place. Holding its slot, a task's agent or a check run waits at
    :attr:`memory_gate` until enough memory is free, the open session's activity saying how much
    is and how much is needed, and a switch of session ends the wait. While habitats are
    enabled, each turn's container and each check run hold their containers' memory limit at
    :attr:`container_memory`, waiting first while the limits held leave too little of what the
    runner can give, the open session's activity saying how much is left and how much is
    needed.

    The one-off notices of a greeting are the workspace, no verification steps, the
    ``startup_notes`` and work left by earlier runs; like the rest of a greeting, they reach
    only the connection whose first ``Attach`` they answer, as a ``HistoryPage`` does the one
    asking.
    Every switch of session ends with a ``Catalog`` and a
    ``Snapshot`` too, and a rename or delete sends a ``Catalog``: :attr:`catalog_changed` is
    given the workspace's entry in it, and the control plane sends the ``Catalog`` to
    every listening connection, so every frontend's picker follows new, renamed and deleted
    sessions, and the ``Snapshot``, the session's new state, every connection viewing it.
    Every connection gets a ``SessionStateChanged`` whenever whether the open session runs
    work, or how many connections view a session, changes: a connection views the session it
    attaches to once its greeting is sent, until it closes or ``Attach``\\es to another.
    ``SessionViews`` attaches connections: to a saved session that isn't open, as a read-only
    view whose ``Snapshot`` comes from its record and its log, and where only ``History``,
    ``RenameSession``, ``DeleteSession`` and ``Attach`` work. A connection gets the events of
    the session it views and of none; a session another connection views can't be deleted,
    and once one is, those still attached to it, the one deleting it or one that attached while
    it was being deleted, view the open session, each sent its live ``Snapshot``.
    ``ActivateSession`` and ``NewSession`` switch the open session for the connection sending
    them, which views it live; the others viewing the session left keep it as a read-only view.

    The session open here is saved in ``store``, if there is one, once it's used, and its
    events are kept in the store's log, ``seq`` counting on from the highest there, with their
    text fields cut and each session's log trimmed as the ``storage`` settings say; ``clock``
    tells the time, ``new_id`` makes its id and ``name`` names it (by the time, if none). Each
    of its agents' turns that ends with usage is recorded in the ``ledger``, if there is one,
    in the background, with the session, the agent's role and model, and the time, and
    :attr:`usage_recorded` is called once its row is written. Its work is traced with
    ``telemetry``, recording nothing by default. The
    user can open another saved session, or a new one, in its place: one opened has its saved
    settings, but for those ``pinned``, by field name, which keep the ``settings`` given here.
    With ``pick_session``, the user picks a saved session from their frontend's picker; until
    they do, the session open is a new one, and what orbit adds to it carries over into the one
    picked.

    When a write to the store fails, the session halts: the agents running, the conversational
    roles' turns, the reviews and the startup check are cancelled, an ``ErrorOccurred`` coded
    ``storage_failed`` explains why, and every command but ``Hello``, a connection's first
    ``Attach`` and ``ResumeStorage`` is refused so. Nothing is written to the store from then
    on: the events not logged go to the ``fallback`` instead. ``ResumeStorage`` retries the
    writes; once they work, the events parked are logged, a ``LogGap`` is logged for each span
    of those lost, and the halt is lifted.

    With an ``owner``, another orbit owns the repository and this one is read-only: its
    ``Catalog`` and ``Snapshot`` say so, a notice naming the owner comes first among the
    startup notes, ``RunTasks``, ``FireTrigger`` and ``ReleaseHold`` are accepted and queued
    rather than run, and no work starts by itself: neither the startup check nor reviews run. It
    notes no leftovers, since only the owner can tell its own running work from what earlier runs
    left. Given the
    repository's ``lock``, ``Takeover`` offers it once it's free, trying it every ``lock_retry``
    and after a decline waiting up to ``lock_declined_retry``, and ``Snapshot`` says
    while the offer is open; ``Handover`` answers ``TakeOwnership``, calling ``owned`` first.
    """

    # The pairs of tasks across the workspaces served, which the control plane serving this host
    # keeps; none until it gives them.
    task_pairs: TaskPairs | None = None

    def __init__(self, parts: HostParts = _NO_PARTS) -> None:
        self.telemetry = parts.telemetry  # What its work will be traced with.
        self.owned: Callable[[], None] = ignore_change
        # The usage limits fetched last, which the control plane serving this host knows.
        self.latest_usage: Callable[[], UsageChanged | None] = lambda: None
        self.catalog_changed: Callable[[WorkspaceEntry], Awaitable[None]] = _unannounced
        self.usage_recorded: Callable[[], None] = ignore_change
        # The coders' and check runs' slots, and the gates on free memory and on containers'
        # memory limits they pass, shared by the control plane serving this host.
        self.coder_slots = CoderSlots()
        self.check_slots = CheckSlots()
        self.memory_gate = MemoryGate()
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
        self._usage = UsageRecorder(parts.ledger, self._halt, self._events.put, parts.clock)
        self._usage.recorded = lambda: self.usage_recorded()
        self._count_loader = Background("review count", self._events.put)
        self._opening = Background("session start", self._events.put)
        self._tasks = Tasks(TaskBoard(), self._events.put, self._save, parts.clock)
        self._board = self._tasks.board
        self._tool_calls = ToolCallApprovals(self._events.put_nowait, self._save)
        self._run_site = _make_run_site(parts)
        self._pairs = self._make_workspace_pairs(parts.workspace_id)
        self._desk = self._agent_desk(parts.agents, parts)
        self._habitat = self._make_habitat_detection(parts)
        self._images = self._make_step_images(parts)
        self._verifier = self._make_verifier(parts)
        self._reports = self._kept_reports(parts.store, parts.clock)
        self._workspace = parts.workspace
        self._managed = parts.managed
        self._recover = parts.recover
        self._owner = parts.owner
        self._startup_notes = _make_startup_notes(parts)
        self._closing = False
        self._started = False
        self._owned_started = False  # Whether the owner's background work was started.
        self._opens = parts.check_at_startup and not self._takeover.read_only
        self._check_asked = False  # Whether a trigger asked for the startup check.
        self._copies = self._role_copies(parts.clock)
        self._sleep = parts.sleep
        self._copy_keeper = Background("copies", self._events.put)
        self._detecting = Background("habitat detection", self._events.put)
        self._detection_started = False  # Whether the habitat's detection has been started.
        self._seats = self._conversation_seats()
        self._triggers = self._trigger_engine()
        self._lane = self._review_lane()
        self._runners = self._lane_runners()
        self._lanes = self._session_lanes()
        self._coders = self._make_coder_seat()
        self._memory = self._make_memory_seat()
        self._checks = self._make_session_seat()
        self._verifier.seat = self._checks
        self._record_moves = self._moves_kept_in(parts.store)
        self._startup = self._startup_check(parts.verification)
        self._habitat_checkouts = _make_habitat_checkouts(parts)
        self._builder = self._make_habitat_builder(parts)
        self._rebuilds = self._make_habitat_rebuilds(parts)
        self._proposals = self._make_habitat_proposals(parts)
        self._waits = self._make_habitat_waits()
        self._holds, self._sets = self._check_sets(parts.verification)
        self._outages = Outages()  # One backoff per runtime, which every lane counts on.
        self._work = self._work_lane()
        self._turns = self._work_turns()
        self._activity = self._session_activity()
        self._autopilot = self._make_autopilot()
        self._switcher = self._session_switcher(parts.pick_session)
        self._resume = self._storage_resume()
        self._commands = self._work_commands(parts.clock)
        self._handover = self._make_handover(parts.check_at_startup)
        self._greeting = self._host_greeting()
        self._history = SessionHistory(self._keeper, self._events)
        self._states = self._session_states()
        self._views = self._session_views()
        self._snapshots = self._session_snapshots()
        self._entries = self._catalog_entries()
        self._accounting = self._usage_accounting()
        self._watch_background()

    def _make_session_settings(self, parts: HostParts) -> SessionSettings:
        """The session's settings, from the ``parts``' own or the defaults, and those pinned."""
        settings = parts.settings or Settings()
        return SessionSettings(settings, parts.pinned, self._model_aliases, self._planner_role)

    def _make_takeover(self, parts: HostParts) -> Takeover:
        """What takes the repository over from the ``parts``' ``owner``, if another orbit owns
        it, through their ``lock``, trying it and offering it again as their retries say."""
        return Takeover(
            parts.owner is not None,
            parts.lock,
            lambda event: self._events.put(event),
            RetryTimes(parts.lock_retry, parts.lock_declined_retry),
            parts.sleep,
        )

    def _make_schedules(self, parts: HostParts) -> Schedules:
        """What fires the ``schedule`` triggers on the ``parts``' ``schedule_clock`` once the
        workspace opens, keeping the time each last fired in their ``store``."""
        times = FiredTimes(parts.store, self._halt, self._events.put)
        clock = parts.schedule_clock
        return Schedules(ScheduleParts(times, clock, self._fire_scheduled, self._events.put))

    def _make_habitat_detection(self, parts: HostParts) -> HabitatDetection | None:
        """What detects the workspace's habitat from the ``parts``' ``habitat_config``, in its
        agents' tree, if habitats are enabled, the record it holds picking the image each of the
        desk's contained turns starts from; none otherwise."""
        if not parts.habitats.enabled:
            return None
        tree = self._desk.agents.tree if self._desk is not None else None
        detection = DetectionParts(
            parts.workspace_id,
            parts.habitat_config,
            tree,
            parts.store,
            self._events.put,
            parts.telemetry,
        )
        made = HabitatDetection(detection)
        if self._desk is not None:
            self._desk.habitat_record = lambda: made.record
        return made

    def _make_step_images(self, parts: HostParts) -> StepImages:
        """Where the host's verification steps run, as :func:`_choose_step_images` says, with
        the habitat it detects, its run site and the variables :meth:`_find_run_env` finds."""
        return _choose_step_images(parts, self._habitat, self._run_site, self._find_run_env)

    def _make_habitat_builder(self, parts: HostParts) -> HabitatBuilder | None:
        """What builds and proves the workspace's habitat with the ``parts``' runtime, in their
        checkouts, if habitats are enabled and the agents work in a tree; none otherwise."""
        site = self._make_builder_site(parts)
        if self._habitat is None or site is None:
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
        )
        return HabitatBuilder(builder)

    def _find_bootstrap_slices(self) -> frozenset[str]:
        """The bootstrap slices the agents' turns built so far, none without contained turns."""
        containers = self._desk.agents.containers if self._desk is not None else None
        return frozenset() if containers is None else containers.slices.known

    def _make_habitat_rebuilds(self, parts: HostParts) -> HabitatRebuilds | None:
        """What rebuilds the workspace's habitat in the background as landings change its
        inputs, as the ``parts``' ``habitat_config`` names them, if there's a builder; none
        otherwise."""
        tree = self._desk.agents.tree if self._desk is not None else None
        if self._habitat is None or self._builder is None or tree is None:
            return None
        rebuilds = RebuildParts(self._habitat, self._builder, tree, parts.habitat_config)
        return HabitatRebuilds(rebuilds)

    def _make_habitat_proposals(self, parts: HostParts) -> HabitatProposals | None:
        """What takes the habitat builder's proposals, building them in the ``parts``'
        checkouts, and queues its tasks, in the session's lanes, if there's a builder; none
        otherwise. The desk hands it the proposals, and the builder its broken builds."""
        desk, builder, made = self._desk, self._builder, self._habitat_checkouts
        if self._habitat is None or builder is None or desk is None or made is None:
            return None
        tree = desk.agents.tree
        assert tree is not None  # A builder works only with a tree.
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
        )
        queue = BuilderQueue(
            self._tasks, lambda: desk.agents.roles, lambda role: self._lanes.kick_for(role)
        )
        proposals = HabitatProposals(proposal_parts, queue)
        desk.take_proposal = proposals.take
        builder.on_broken = proposals.queue_fix
        self._habitat.awaiting = proposals.show_awaiting
        return proposals

    def _make_habitat_waits(self) -> HabitatWaits | None:
        """The work lane's wait for the habitat, asking the builder for what its tasks need and
        seeing each change of the habitat, if habitats are enabled; none otherwise."""
        detection = self._habitat
        if detection is None:
            return None
        parts = WaitParts(
            lambda: detection.record,
            self._events.put_nowait,
            self._wait_changed,
            self._ask_builder,
        )
        waits = HabitatWaits(parts)
        detection.watch = partial(self._see_habitat, waits)
        return waits

    async def _see_habitat(self, waits: HabitatWaits, record: HabitatRecord) -> None:
        """Have the work lane's ``waits`` see the habitat's ``record``, then run the tasks
        waiting in the lanes that start by themselves, as those of the roles the habitat wasn't
        ready for may start now."""
        await waits.see(record)
        self._lanes.kick()

    def _is_habitat_ready(self, role: str | None) -> bool:
        """Whether work of ``role``, or of every role but those exempt when none is named, may
        start, as :func:`~orbit.agent.domain.run_images.check_habitat_ready` says of the
        habitat's record; always while habitats are off, and until the habitat's detection
        starts, as on a read-only orbit, whose work is queued and judged as it runs once
        this orbit owns the repository and has detected it."""
        detection = self._habitat
        if detection is None or not self._detection_started:
            return True
        return check_habitat_ready(role, detection.record) is None

    async def _wait_changed(self) -> None:
        """Publish the work lane's pause and save the session, as its wait for the habitat
        changed."""
        self._states.check()
        await self._save()

    async def _ask_builder(self, need: str) -> None:
        """Ask the habitat builder for ``need``, if there's a builder."""
        if self._proposals is not None:
            await self._proposals.add_need(need)

    def _make_builder_site(self, parts: HostParts) -> BuilderSite | None:
        """Where the workspace's habitat is built and proven, at the host's run site, with the
        ``parts``' checkouts and step runner, in the agents' tree, holding a background check
        slot; none without any of them."""
        run_site, made = self._run_site, parts.habitat_checkouts
        tree = self._desk.agents.tree if self._desk is not None else None
        checkouts = self._habitat_checkouts
        if run_site is None or made is None or tree is None or checkouts is None:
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
        """The variables a contained step or build gets, sending its traffic through the
        gateway's proxy, as the desk finds them, which tells the gateway what runs may reach;
        none without a desk.

        Raises :class:`RuntimeFailed` when the runtime refuses or fails the gateway.
        """
        return {} if self._desk is None else await self._desk.find_run_env()

    async def _tell_gateway(self) -> None:
        """Tell the gateway what the workspace's runs may reach, with the habitat as it stands,
        if there's one, a failure recorded on the span current, as the next contained run or
        build tells it again."""
        try:
            await self._find_run_env()
        except RuntimeFailed as error:
            current_span().error(word_gateway_failure(str(error)), error)

    def _connections_changed(self) -> None:
        """Publish the sessions' states, and tell the seats and the agents' calls held for
        approval how many frontends view the open session, as connections come, go or move."""
        self._states.check()
        viewers = self._connections.viewed()[self._keeper.id]
        self._seats.note_viewers(viewers)
        self._tool_calls.note_viewers(viewers)

    def _make_verifier(self, parts: HostParts) -> Verifier:
        """What checks the tasks with the ``parts``' verification and the task checks the desk's
        agents hold as each verification starts, in their tree, if any, with none without a
        desk, timing the steps agents' calls run with the ``parts``' telemetry and running its
        steps where the host's step images say, as the named sets do."""
        desk = self._desk
        verifier = Verifier(
            parts.verification,
            lambda: desk.agents.checks.task_checks if desk else (),
            self._tasks,
            self._events.put,
            desk.agents.tree if desk else None,
        )
        verifier.telemetry = parts.telemetry
        verifier.images = self._images
        return verifier

    def _agent_desk(self, agents: Agents | None, parts: HostParts) -> AgentDesk | None:
        """The desk launching ``agents`` for the ``parts``' workspace, in the session open,
        publishing as :meth:`_publish_agents` does, tracing with their telemetry, holding the
        agents' calls that need approval among the session's, answering the tools that read
        its task list and telling the session's outbox what's known of its agents, its contained
        turns starting at the host's run site, its paired tasks' mail kept by the control plane's
        pairs; none without agents. With habitats off, no role is granted the habitat's tools."""
        if agents is None:
            return None
        desk = AgentDesk(
            agents, self._publish_agents, parts.telemetry, parts.workspace_id, self._tool_calls
        )
        desk.withheld = frozenset() if parts.habitats.enabled else HABITAT_TOOLS
        desk.run_site = self._run_site
        desk.session = lambda: self._keeper.id
        desk.task_list_tools = build_task_list_tools(self._board)
        desk.planner_depth_in_effect = lambda: self._settings.depth_in_effect
        desk.container_memory = lambda: self.container_memory
        desk.pairs = self._pairs
        self._events.find_agent = desk.describe
        return desk

    def _make_workspace_pairs(self, workspace_id: str) -> WorkspacePairs:
        """The pairs of the workspace ``workspace_id``, as the control plane's pairs, once
        given, keep them, in the open session, a fix's place being that of the task it fixes."""
        return WorkspacePairs(
            workspace_id,
            lambda: self._keeper.id,
            lambda: self.task_pairs,
            self._find_fixed,
            self._find_contract_revisions,
        )

    def _find_contract_revisions(self) -> int | None:
        """The changes a paired task's contract may have, as the agents' limits say; none
        without agents."""
        return None if self._desk is None else self._desk.agents.limits.contract_revisions

    def _find_fixed(self, task_id: str) -> str | None:
        """The task that task ``task_id`` of the session's board was added to fix, if any."""
        state = self._board.find(task_id)
        return None if state is None else state.fixes

    def _make_mount_contract(self) -> MountContract:
        """What writes a contract's files for this workspace's runs to mount, where its runs'
        mounts write them, a failure published as an error, as the next run that mounts them
        tries again; nothing where no runs mount them."""
        mounts = None if self._desk is None else self._desk.agents.mounts
        return (
            mount_no_contract
            if mounts is None
            else partial(self._write_contract, mounts.write_contract)
        )

    async def _write_contract(self, write: WriteContract, contract: Contract) -> None:
        """Write ``contract``'s files with ``write``, publishing an error if they can't be."""
        try:
            await write(contract)
        except ContractFilesFailed as exc:
            await self._events.put(ErrorOccurred(code=INTERNAL, message=str(exc)))

    def make_pair_side(self) -> PairSide | NoOpenSession:
        """This workspace as a side of a pair: its open session's tasks and events, its habitat
        and roles; no open session once closing."""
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
            self._is_habitat_ready,
            lambda text: self._seats.planner.deliver(text, None),
            self._give_up_pair,
            self._make_mount_contract(),
            self._make_pair_lane(),
        )

    def _make_pair_lane(self) -> PairParking | None:
        """This workspace's work lane as a side of its pairs, taking its place in their
        integration pods where its steps run in containers, mounting its contracts' files and
        holding a check slot of the open session; none without a work lane in a tree."""
        work, desk = self._work, self._desk
        tree = None if desk is None else desk.agents.tree
        if work is None or desk is None or tree is None:
            return None
        mounts = desk.agents.mounts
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
        """Give up task ``task_id``, this workspace's side of the pair ``pair_id``, for
        ``reason``: it and each fix of it waiting to run first, so none starts unpaired, their
        waits for the habitat dropped, then each agent running on the pair or on one of them,
        stopped as :meth:`AgentDesk.give_up_pair` does; returns how that ended, as
        :func:`find_side_end` says."""
        now = self._tasks.now()
        waiting = await self._tasks.change(
            lambda board: board.give_up_waiting(task_id, reason, now)
        )
        for each in waiting:
            await self._turns.drop_task(each)
        fixes = self._tasks.board.list_fixes(task_id)
        desk = self._desk
        ids = [state.id for state in fixes]
        stopped = desk is not None and await desk.give_up_pair(pair_id, ids, reason)
        stop: SideStop = "stopped" if waiting or stopped else "nothing_stopped"
        return find_side_end(self._tasks.board.list_fixes(task_id), stop)

    def _find_side_habitat(self) -> SideHabitat:
        """Where the workspace's habitat stands for a pair, as
        :func:`~orbit.agent.domain.pair_proposals.find_side_habitat` says."""
        detection = self._habitat
        return "off" if detection is None else find_side_habitat(detection.record)

    def _conversation_seats(self) -> ConversationSeats:
        """The conversational roles' seats in this session, their turns traced with
        :attr:`telemetry`."""
        tracing = PlannerTracing(self.telemetry, self._workspace_id, lambda: self._keeper.id)
        hooks = SeatHooks(
            self._save,
            self._keeper.use,
            self._step_names,
            self._halt.check,
            tracing,
            self._copies,
            lambda role: self._settings.of(role),
            halted=self._gate.halted,
            ended=lambda turn: self._autopilot.turn_ended(turn),
        )
        return ConversationSeats(self._desk, self._tasks, self._events, hooks)

    def _kept_reports(self, store: SessionStore | None, clock: Clock) -> Reports | None:
        """The reports kept in ``store``, dated by ``clock``, whose tools the desk's agents are
        given; none without a store."""
        if store is None:
            return None
        reports = Reports(store, lambda: self._keeper.id, clock)
        if self._desk is not None:
            self._desk.report_tools = reports.tools
        return reports

    def _role_copies(self, clock: Clock) -> RoleCopies | None:
        """The copies the conversational roles work in, their turns timed by ``clock``, saving
        the session as copies are removed by age; none without agents that make copies."""
        made = self._desk.agents.copies if self._desk else None
        if made is None:
            return None
        copies = RoleCopies(made, clock, self._events.put)
        copies.changed = self._save
        return copies

    async def _keep_copies(self, copies: RoleCopies) -> None:
        """Remove ``copies`` and those of the other saved sessions past their roles' TTL, and
        those left over, then this session's past their TTL every hour."""
        assert self._desk is not None  # Only agents make copies.
        desk = self._desk
        await copies.keep(
            lambda: saved_copies(self._store, self._keeper.id),
            lambda: copy_ttls(desk.agents.roles),
            sleep=self._sleep,
        )

    def _storage_halt(self) -> StorageHalt:
        """What halts the session as a write to the store fails: it stops the log and the work,
        and retries the writes once resumed."""
        hooks = HaltHooks(
            lambda: self._events.stop_log(self._keeper.id),
            self._stop_work,
            lambda: self._resume.retry(),
        )
        return StorageHalt(lambda event: self._events.put(event), hooks)

    def _storage_resume(self) -> StorageResume:
        """What resumes the session once storage works again: it retries the session record,
        the review count, the usage, the record moves, the schedules' last-fired times and the
        holds on merges, then appends to the event log again."""
        parts = ResumeParts(
            self._keeper,
            self._switcher.contents,
            (
                self._review_count,
                self._usage,
                self._record_moves,
                self._schedules.times,
                *self._kept_holds(),
            ),
            self._events,
            self._turns,
            self._restart_background,
            lambda: self._closing,
        )
        return StorageResume(self._halt, parts)

    def _session_states(self) -> SessionStates:
        """What publishes the open session's state as it changes, its run paused as the work
        lane's turns say, telling the auto depth whenever it's idle."""
        parts = StateParts(
            lambda: self._keeper.id,
            self._activity.now,
            self._connections,
            self._events.put_nowait,
            lambda: self._turns.paused,
            lambda: self._switcher.spend,
            self._find_hold_views,
            lambda: () if self._work is None else self._work.waiting_to_merge,
            lambda: self._autopilot.note_idle(),
        )
        return SessionStates(parts)

    def _find_hold_views(self) -> tuple[MergeHold, ...]:
        """The holds on merges, as frontends see them, then those of the paired work parked
        until its pairs pass their integration checks."""
        holds = () if self._holds is None else self._holds.views
        parked = () if self._work is None else self._work.parked_holds
        return (*holds, *parked)

    def _kept_holds(self) -> tuple[MergeHolds, ...]:
        """The holds on merges, as a save resuming retries, if there are any."""
        return () if self._holds is None else (self._holds,)

    def _session_views(self) -> SessionViews:
        """What attaches connections to sessions."""
        parts = ViewParts(
            self._keeper,
            self._events,
            self._connections,
            self._states,
            self._settings,
            self._snapshot,
            self._halt,
            self._takeover,
            lambda: None if self._habitat is None else self._habitat.current,
            self._pairs.describe,
        )
        return SessionViews(parts)

    def _session_activity(self) -> SessionActivity:
        """What reads what's in progress in the open session."""
        parts = ActivityParts(
            self._turns,
            self._work,
            self._lane,
            self._runners,
            self._seats,
            self._startup,
            self._checks,
            self._memory,
        )
        return SessionActivity(parts)

    def _session_snapshots(self) -> SessionSnapshots:
        """What makes the open session's snapshot."""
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
            self._startup,
            self._verifier,
            self._desk,
            self._states,
            self._views,
            self._tool_calls,
            self._sets,
        )
        return SessionSnapshots(parts)

    def _catalog_entries(self) -> CatalogEntries:
        """What makes this workspace's entry in the catalog."""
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
        """What publishes the agents' events, charging what their turns cost to the open session
        and publishing its state as that changes."""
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
        """Have the open session's state checked whenever the reviews, the other lanes that start
        by themselves or the startup check stop, as nothing is published then: the lanes make it
        running, and the startup check is among the activity it reports."""
        for part in (self._lane, self._startup, *self._runners):
            if part is not None:
                part.on_stopped(self._states.check)

    def _session_switcher(self, picking: bool) -> SessionSwitcher:
        """What switches this session between saved ones, still ``picking`` one if so."""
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
        )
        return SessionSwitcher(parts, self._settings, self._events, picking)

    def _switching(self, kept: bool) -> None:
        """A switch is under way, with whether the session left stays ``kept``: its views
        follow, and its run, if the usage limit stopped one, no longer starts again, nor waits in
        line for a coder, nor for free memory, nor does the planner carry on a cut-off turn; the
        work queued while read-only is dropped, with a note if any was."""
        self._views.switching(kept)
        self._turns.forget_wait()
        self._autopilot.drop()
        self._coders.drop()
        self._checks.drop()
        self._memory.drop()
        dropped = self._commands.drop_queued()
        if dropped:
            self._events.put_nowait(Notice(message=queued_dropped_note(dropped)))

    def _work_commands(self, clock: Clock) -> WorkCommands:
        """What handles the work commands on this session, dating the files messages carry by
        ``clock``."""
        parts = CommandParts(
            self._settings,
            self._events,
            self._tasks,
            self._seats,
            self._turns,
            self._lane,
            self._desk,
            self._startup,
            self._save,
            self._reviews_changed,
            self._tool_calls,
            self._gate,
            self._lanes,
            self._sets,
            self._holds,
            self._triggers,
            self._autopilot,
            clock,
            self._is_habitat_ready,
            self._pairs,
        )
        return WorkCommands(parts)

    def _make_autopilot(self) -> Autopilot:
        """What carries out the planner's auto depth, through the work commands, its waits to
        carry on a cut-off turn timed as the work lane's pauses are."""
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
            pause=self._desk.agents.pause if self._desk else LimitPause(),
            usage=lambda: self.latest_usage(),
            outages=self._outages,
            announce=self._events.put_nowait,
            save=self._save,
        )
        return Autopilot(parts)

    def _make_handover(self, check_at_startup: bool) -> Handover:
        """What answers the offer of the repository, starting the schedules once it's taken if
        ``check_at_startup``, as opening the workspace would have, and the background work only
        the owner does."""
        parts = HandoverParts(
            self._takeover,
            self._commands,
            self._events,
            lambda: self.owned(),
            lambda: self._switcher.publish_catalog(),
            self._recover,
            self._reread_saved,
            self._kick_lanes,
            self._start_schedules if check_at_startup else lambda: None,
            # Offers open only once start_background has started the takeover.
            self._start_owned_background,
        )
        return Handover(parts)

    def _kick_lanes(self) -> None:
        """Start the tasks waiting in the lanes that start by themselves, the reviews among
        them, unless closing."""
        if not self._closing:
            self._lanes.kick()

    def _host_greeting(self) -> HostGreeting:
        """What the handshake of a connection publishes of this host as it first attaches."""
        return HostGreeting(
            lambda: self._keeper.id,
            lambda since: self._events.missed(self._keeper.id, since),
            self._workspace,
            self._no_steps,
            self._startup_notes,
            self._leftovers,
            self.start_background,
            lambda: self._closing,
        )

    def _work_turns(self) -> WorkTurns:
        """What decides when the work lane runs, publishing the open session's state as its run's
        pause changes, and starting the run again as the wait for the habitat, if any, lifts."""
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
        )
        turns = WorkTurns(parts)
        if self._waits is not None:
            self._waits.resume = turns.resume_habitat
        return turns

    def _moves_kept_in(self, store: SessionStore | None) -> RecordMoves:
        """What moves the records tasks name whose numbers others took, keeping each move in
        ``store``; records keep their numbers without agents that can list files."""
        names = self._desk.agents.file_names if self._desk else None
        hooks = MoveHooks(names, self._events.put, self._seats.tell)
        return RecordMoves(self._tasks, store, self._halt, hooks)

    def _work_lane(self) -> WorkLane | None:
        if self._desk is None:
            return None
        desk = self._desk  # Its agents' roles may be read again, so asked as each task runs.
        tracing = TaskTracing(
            self.telemetry,
            self._workspace_id,
            lambda: self._keeper.id,
            lambda role: desk.agents.runtime(role),
        )
        beside = Beside(
            self._lane,
            self._startup,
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
            self._recheck_startup,
            self._memory,
            self._rebuilds,
            self._waits,
            self._is_habitat_ready,
        )
        return WorkLane(self._desk, self._tasks, self._verifier, beside)

    def _startup_check(self, verification: Verification) -> StartupCheck | None:
        """The check a trigger with ``checks = "task-checks"`` runs as the workspace opens, if it
        raises ``session_started``, and again as a landing changes the task checks, where the
        agents work, traced with this host's telemetry; none without agents, whose triggers
        would run it, or while habitats are enabled, as the habitat's proof replaces it. Without
        steps, it doesn't start until a landing gives it some."""
        desk = self._desk
        if not self._opens or desk is None or self._habitat is not None:
            return None
        site = CheckSite(desk.agents.tree, desk.agents.root, self._make_background_seat())
        steps = desk.agents.checks.task_checks
        check = StartupCheck(verification, steps, site, self._events.put, self._startup_failed)
        check.tracing = StartupTracing(self.telemetry, self._workspace_id)
        return check

    def _check_sets(self, verification: Verification) -> tuple[MergeHolds | None, SetRuns | None]:
        """The holds on merges of the agents' named sets and their runs, through
        ``verification``, as :meth:`_merge_holds` and :meth:`_set_runs` say; neither without
        agents in a tree, whose triggers run the sets in its snapshots, leaving the coder's tree
        alone, and whose sets' runs hold merges."""
        agents = self.agents
        if agents is None or agents.tree is None:
            return None, None
        sets = agents.checks.sets
        holds = self._merge_holds(sets, verification, agents.tree)
        return holds, self._set_runs(sets, verification, agents.tree, holds)

    def _set_runs(
        self,
        sets: tuple[CheckSet, ...],
        verification: Verification,
        tree: CoderTree,
        holds: MergeHolds,
    ) -> SetRuns:
        """The runs of the named ``sets``, and of those a reloaded config gives, that triggers
        naming them ask for, through ``verification``'s step runner, in snapshots of the base of
        ``tree``, where this host's verifications run their steps, traced with this host's
        telemetry, the runs of those that hold merges holding
        them while they fail, as ``holds`` keeps them, and each run that ends raising
        ``set_finished``."""
        site = SetSite(
            tree,
            verification.run_step,
            self._events.put,
            self._gate.halted,
            holds.heard,
            self._set_finished,
            self._make_background_seat(),
            self._images,
        )
        return SetRuns(sets, site, SetTracing(self.telemetry, self._workspace_id))

    def _make_session_seat(self) -> CheckSeat:
        """The open session's seat at :attr:`check_slots`, where its verifications and agents'
        ``run_check`` calls wait."""
        return CheckSeat(
            lambda: self.check_slots,
            self._workspace_id,
            lambda: self._keeper.id,
            lambda: self.memory_gate,
            lambda: self.container_memory,
            self._images.memory,
        )

    def _make_coder_seat(self) -> CoderSeat:
        """The open session's seat at :attr:`coder_slots`, where its coders' tasks wait."""
        return CoderSeat(lambda: self.coder_slots, self._workspace_id, lambda: self._keeper.id)

    def _make_memory_seat(self) -> MemorySeat:
        """The open session's place at :attr:`memory_gate`, where its coders' tasks and check
        runs wait for free memory, and at :attr:`container_memory`, where its turns' and check
        runs' containers wait for memory free of the limits held."""
        return MemorySeat(
            lambda: self.memory_gate,
            self._workspace_id,
            lambda: self._keeper.id,
            lambda: self.container_memory,
        )

    def _make_background_seat(self) -> CheckSeat:
        """The seat at :attr:`check_slots` of the check runs no session owns: the startup check
        and the named sets' runs."""
        return CheckSeat(
            lambda: self.check_slots,
            self._workspace_id,
            lambda: BACKGROUND,
            lambda: self.memory_gate,
            lambda: self.container_memory,
            self._images.memory,
        )

    def _merge_holds(
        self, sets: tuple[CheckSet, ...], verification: Verification, tree: CoderTree
    ) -> MergeHolds:
        """The holds on merges of those of the named ``sets`` that hold them, and of those a
        reloaded config has hold them, kept in the store, each queuing as many fixes as
        ``verification``'s fallback fixes, a fix listing the commits of ``tree``; the review
        lane's merge passes filing blocking tasks hold them too."""
        desk = self._desk
        assert desk is not None  # Only agents work in a tree.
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
            self._lane.holds = holds  # Its merge passes' blocking tasks hold merges.
        return holds

    def _release_waiting(self) -> None:
        """Land the work waiting for the holds on merges, as the last lifts or a halt does."""
        if self._work is not None:
            self._work.release()

    def _rerun_set(self, name: str, trigger: str) -> None:
        """Run the set ``name`` again, as the trigger named ``trigger`` fired, as a fix for it
        landed."""
        assert self._sets is not None  # Sets that hold merges run here, or none would hold.
        self._sets.run(name, trigger)

    async def _open_session(self) -> None:
        """Raise ``session_started`` in the session open once no switch is under way, as the
        workspace opens with it, with the checks configured now, and run the tasks its triggers
        queued, then start the schedules of the enabled ``schedule`` triggers; without agents,
        there are no triggers to fire."""
        engine = self._triggers
        if engine is None:
            return
        queued = await self._switcher.between_switches(engine.started)
        engine.run(queued)
        self._start_schedules()

    def _start_schedules(self) -> None:
        """Start firing the enabled ``schedule`` triggers, as they stand now, first those that
        came due while closed, as the workspace opens or this orbit takes the repository over;
        not while closing, nor once started, nor without agents, whose triggers they'd be."""
        desk = self._desk
        if self._closing or desk is None:
            return
        self._schedules.start(scheduled_crons(desk.agents.triggers))

    async def _fire_scheduled(self, names: tuple[str, ...]) -> None:
        """Raise ``schedule`` for the triggers ``names``, come due, in the session open once no
        switch is under way, and run the tasks they queued."""
        engine = self._triggers
        assert engine is not None  # Only agents' triggers are scheduled.
        queued = await self._switcher.between_switches(lambda: engine.scheduled(names))
        engine.run(queued)

    async def _startup_failed(self, step: VerificationStep, output: str) -> bool:
        """Raise ``startup_check_failed`` for ``step``, which failed at startup with ``output``,
        in the session open once no switch is under way, and run the tasks its triggers queued;
        returns whether they queued any."""
        engine = self._triggers
        assert engine is not None  # Only agents' triggers run the startup check.
        queued = await self._switcher.between_switches(lambda: engine.check_failed(step, output))
        engine.run(queued)
        return bool(queued)

    async def _set_finished(self, outcome: SetOutcome) -> bool:
        """Raise ``set_finished`` for ``outcome``, a named set's run ending, in the session open
        once no switch is under way, through the review lane, which books the finding roles'
        tasks into a review of the set's report, if reviews run, and run the tasks its triggers
        queued; returns whether they queued any, a task that carries its output."""
        engine = self._triggers
        assert engine is not None  # Only agents' triggers run the sets.
        lane = self._lane
        if lane is not None:
            booked = await self._switcher.between_switches(lambda: lane.set_finished(outcome))
            return bool(booked)
        queued = await self._switcher.between_switches(lambda: engine.set_finished(outcome))
        engine.run(queued)
        return bool(queued)

    @property
    def workspace_id(self) -> str:
        """The id of the workspace this host serves."""
        return self._workspace_id

    @property
    def path(self) -> str | None:
        """The path of the workspace this host serves, if it's given one."""
        return self._workspace

    @property
    def display_name(self) -> str:
        """What the workspace this host serves is called when it's told of: its path, or its id
        if it's given none."""
        return self._workspace or self._workspace_id

    @property
    def managed(self) -> bool:
        """Whether the workspace this host serves is a clone orbit made."""
        return self._managed

    @property
    def activity(self) -> Activity:
        """What's in progress in the open session now."""
        return self._activity.now()

    @property
    def settings(self) -> Settings:
        return self._settings.current

    @property
    def saved_session(self) -> SessionKeeper:
        """The session open here, which is saved as it changes."""
        return self._keeper

    @property
    def pinned(self) -> tuple[str, ...]:
        """The settings, by field name, that a session opened keeps as given here."""
        return self._settings.pinned

    def _model_aliases(self, role: str) -> ModelAliases | None:
        """The models role ``role``'s agents may be given, those its runtime takes; none
        without agents, or if they aren't known."""
        return self._desk.agents.model_aliases(role) if self._desk else None

    def _planner_role(self) -> Role | None:
        """The planner's role as it is now; none without agents or a planner role."""
        return self._desk.agents.roles.get(PLANNER) if self._desk else None

    @property
    def agents(self) -> Agents | None:
        return self._desk.agents if self._desk else None

    @property
    def verification(self) -> Verification:
        return self._verifier.verification

    @property
    def read_only(self) -> bool:
        """Whether another orbit owns the repository, so the work asked for is queued."""
        return self._takeover.read_only

    @property
    def owner(self) -> WorkspaceOwner | None:
        """The other orbit that owns the repository while this one is read-only, if any."""
        return self._owner if self._takeover.read_only else None

    @property
    def storage_halted(self) -> bool:
        """Whether a write to the store failed, so the session is halted until resumed."""
        return self._halt.halted

    @property
    def queued_work(self) -> tuple[QueuedWork, ...]:
        """The commands that start work, queued while read-only, oldest first."""
        return self._commands.queued

    @property
    def outbox(self) -> Outbox:
        """Where this host's events are published, each stamped as it is."""
        return self._events

    @property
    def connections(self) -> Connections:
        """The connections among which this host's events are routed."""
        return self._connections

    @property
    def place(self) -> Place:
        """Where a connection attached to this workspace is."""
        return Place(self._events, self._events.stamp, self._connections)

    @property
    def greeting(self) -> HostGreeting:
        """What the handshake of a connection publishes of this host as it first attaches."""
        return self._greeting

    async def entry(self) -> WorkspaceEntry:
        """This workspace's entry in the catalog: its sessions as they are now, and its agents'
        enabled roles."""
        return await self._switcher.entry()

    @property
    def pending_tasks(self) -> int:
        """How many of the open session's tasks are pending."""
        return self._board.pending

    def find_task_status(self, task_id: str, session: str | None) -> TaskStatus | None:
        """The status of task ``task_id`` of ``session``, or of the open session if None; None
        if ``session`` isn't the open session, or there's no such task."""
        if session is not None and session != self._keeper.id:
            return None
        task = self._board.find(task_id)
        return None if task is None else task.status

    @property
    def log_size(self) -> int:
        """The bytes the logs of this workspace's sessions hold in the store, as it last knew
        them; 0 without a store."""
        return 0 if self._store is None else self._store.log_size()

    @property
    def roles(self) -> dict[str, Role]:
        """The enabled roles of this workspace's agents, by name; none without agents."""
        return enabled_roles(self._roles())

    @property
    def personal(self) -> frozenset[str]:
        """The names of this workspace's roles defined whole in the user config, its personal
        roles; none without agents."""
        return self._desk.agents.personal if self._desk else frozenset()

    @property
    def usage_unknown(self) -> frozenset[str]:
        """The names of this workspace's roles whose agents' usage is unknown, as their runtime
        doesn't report it; none without agents."""
        return self._desk.agents.usage_unknown if self._desk else frozenset()

    @property
    def triggers(self) -> tuple[TriggerEntry, ...]:
        """The catalog's entries for this workspace's triggers: those enabled whose roles aren't
        all disabled, with their tabs, then the built-in triggers that can be fired here but
        aren't among them."""
        triggers = self._desk.agents.triggers if self._desk else {}
        return trigger_entries(triggers, self._roles())

    @property
    def lanes(self) -> tuple[str, ...]:
        """The names of this workspace's lanes: the work lane, the conversational roles', a
        disabled planner's only while another role answers there, and those that start by
        themselves, which only enabled roles have."""
        return self._lanes.names

    @property
    def conversational(self) -> tuple[str, ...]:
        """The roles the user can message here: the planner and the other enabled conversational
        roles."""
        return self._seats.names

    def _roles(self) -> Mapping[str, Role]:
        """The roles of this workspace's agents, whether enabled or not; none without
        agents."""
        return self._desk.agents.roles if self._desk else {}

    async def attach(self, connection: SessionConnection, session: str) -> None:
        """Have ``connection`` view the session ``session`` and publish its snapshot to it;
        refused for a session there's none of."""
        await self._views.attach(connection, session)

    @property
    def closing(self) -> bool:
        """Whether this host is closing, or closed."""
        return self._closing

    async def open_latest(self) -> None:
        """Open the most recently active saved session no other orbit has open in place of the
        new one, if there's one that can be opened, as the user would: one refused, as another
        orbit opened it meanwhile, is passed over for the next. The new one stays open if none
        can be."""
        for summary in await self._keeper.summaries():
            if summary.locked or summary.unreadable is not None:
                continue
            with suppress(Refused):
                await self._switcher.handle(ActivateSession(session=summary.id))
                return

    async def hold_auto(self, session: str) -> None:
        """Disarm the auto wake-up of the session ``session``, if it's the open one, as
        ``ctrl+s`` does, until its planner hears a message, so a planner turn running arms none
        either, but leave the work running in it to finish, saving the session: the batch
        runner stops a batch so. Nothing once closing."""
        if self._closing or session != self._keeper.id:
            return
        await self._autopilot.stop()

    def build_habitat(self) -> None:
        """Start building and proving the workspace's habitat in the background, as the owner
        asks; refused once closing, when habitats are off, without a builder or a Dockerfile to
        build, and while a build runs or is about to."""
        if self._closing:
            raise Refused(INVALID, STOPPING)
        builder = self._builder
        activity: BuildActivity = "idle" if builder is None else builder.activity
        checked = check_build(self._find_habitat_mode(), activity)
        if isinstance(checked, BuildBlocked):
            raise refuse_build(checked.reason)
        assert builder is not None  # check_build refuses without one.
        builder.start(ASKED)

    async def confirm_habitat(self, command: ConfirmHabitat) -> None:
        """Confirm the habitat proposal awaiting the owner, as ``command`` names its verify
        steps and new hosts, starting its build, as :meth:`HabitatProposals.confirm` does, and
        telling the gateway what runs may reach now; refused once closing, when habitats are
        off, and when no proposal awaits, there being no builder to propose one."""
        if self._closing:
            raise Refused(INVALID, STOPPING)
        if self._habitat is None:
            raise refuse_confirmation(HABITATS_OFF)
        if self._proposals is None:
            raise refuse_confirmation(NOTHING_AWAITING)
        await self._proposals.confirm(command.verify, command.allowed_hosts)
        await self._tell_gateway()

    def _find_habitat_mode(self) -> HabitatMode:
        """Whether the workspace's habitat can be built: habitats off, no builder, or a builder
        ready with the record detected."""
        if self._habitat is None:
            return HabitatsOff()
        if self._builder is None:
            return NoBuilder()
        return BuilderReady(self._habitat.record)

    def check_addressed(self, connection: SessionConnection, session: str | None) -> None:
        """Refuse a command for ``session``, if it names one, unless it's the session
        ``connection`` views."""
        self._views.check_addressed(connection, session)

    async def handle(
        self,
        command: SessionCommand
        | WorkCommand
        | History
        | ResumeStorage
        | TakeOwnership
        | Attach
        | ReportCommand,
        command_id: str,
        connection: SessionConnection,
    ) -> Disposition:
        """Handle ``command``, sent as ``command_id`` from ``connection`` once its handshake is
        done, and return what came of it, as :meth:`WorkCommands.handle` says for work: refused
        once closing, and while the session is halted, but for ``ResumeStorage``, or but for
        those a view lets through while ``connection`` views a session that isn't open."""
        self._views.admit(connection, command)
        return await self._admitted(command, command_id, connection)

    async def _admitted(
        self,
        command: SessionCommand
        | WorkCommand
        | History
        | ResumeStorage
        | TakeOwnership
        | Attach
        | ReportCommand,
        command_id: str,
        connection: SessionConnection,
    ) -> Disposition:
        """Handle ``command``, sent as ``command_id`` from ``connection`` once the handshake is
        done, and return what came of it: refused once closing, and while the session is halted,
        but for ``ResumeStorage``, which resumes it."""
        if self._closing:
            raise Refused(INVALID, STOPPING)
        if isinstance(command, ResumeStorage):
            await self._resume.resume()
            return HANDLED
        self._halt.check()
        if isinstance(command, Attach):
            await self._views.attach(connection, command.session)
            return HANDLED
        if isinstance(command, ActivateSession | NewSession):
            await self._activate(command, connection)
            return HANDLED
        return await self._handle(command, command_id, connection)

    async def _activate(
        self, command: ActivateSession | NewSession, connection: SessionConnection
    ) -> None:
        """Make the session ``command`` names, or a new one, the open one, viewed live by
        ``connection``, then give the other connections the snapshots of what they view now:
        the session left a read-only view. Activating the open session attaches to it."""
        # The session left is the one the switch left, as others' switches may run meanwhile.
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
        | TakeOwnership
        | ReportCommand,
        command_id: str,
        connection: SessionConnection,
    ) -> Disposition:
        if isinstance(command, History):
            await self._events.put(await self._history.page(command))
        elif isinstance(command, ListReports | ShowReport | DeleteReport):
            await self._answer_reports(command, connection)
        elif isinstance(command, RenameSession | DeleteSession):
            await self._change_saved(command)
        elif isinstance(command, TakeOwnership):
            await self._handover.answer(command, command_id)
        else:
            await self._wait_habitat_detected()
            self._switcher.stay()
            return await self._commands.handle(command, command_id)
        return HANDLED

    async def _wait_habitat_detected(self) -> None:
        """Wait until the habitat's first detection has ended, if it has started, so a work
        command sent as the workspace opens is judged by the habitat stored, not refused for
        want of a record not yet read."""
        if self._habitat is not None and self._detection_started:
            await self._habitat.wait_detected()

    async def _answer_reports(self, command: ReportCommand, connection: SessionConnection) -> None:
        """Carry out ``command``, sending ``connection`` alone the list or the report it asks
        for; refused without a store to keep reports in."""
        if self._reports is None:
            raise Refused(INVALID, NO_REPORTS_KEPT)
        await self._reports.answer(command, connection.publish_here)

    async def _change_saved(self, command: RenameSession | DeleteSession) -> None:
        """Rename or delete the session ``command`` names, and only once it's done, have the
        connections attached to it name it so, or view the open session in its place."""
        if isinstance(command, RenameSession):
            if await self._switcher.change_saved(command):
                self._views.renamed(command.session_id, command.name)
            return
        await self._views.check_deletable(command.session_id)
        if await self._switcher.change_saved(command):
            await self._views.deleted(command.session_id)

    def _restart_background(self) -> None:
        """Start the tasks waiting in the lanes that start by themselves, the reviews among them,
        the startup check and the sets' runs triggers asked for that the halt kept from
        starting, and the conversational roles' turns waiting, such as those hearing of the
        consultations the halt cancelled, and times the consultations and the agents' calls held
        for approval to expire again, as the halt lifts. A startup check the halt cancelled stays
        cancelled, as one the user cancelled does: it runs once as orbit starts, the conversation
        has said it was cancelled, and the first task's verification runs the same steps; so do
        the sets' runs the halt cancelled, until their triggers fire again."""
        self._lanes.kick()
        self._start_startup_check()
        if self._sets is not None:
            self._sets.restart()
        self._release_waiting()
        self._seats.start_waiting()
        self._seats.restart_expiry()
        self._tool_calls.unpause()

    def _trigger_engine(self) -> TriggerEngine | None:
        """What fires the agents' triggers on events, queuing their tasks on the session's board
        and running each in its role's lane if that starts by itself, or running the startup
        check for those with ``checks = "task-checks"`` and the set named for those naming one;
        none without agents."""
        if self._desk is None:
            return None
        hooks = TriggerHooks(lambda role: self._lanes.kick_for(role), self._run_check)
        return TriggerEngine(self._desk, self._tasks, hooks)

    def _review_lane(self) -> ReviewLane | None:
        """The review lane, if reviews are on and run beside the work: in a tree, with a review
        role enabled and the enabled ones in a lane of their own; none otherwise. Reviews of
        commits are queued only while a trigger ``review-rounds`` guards can fire, as the
        agents' triggers stand."""
        desk = self._desk
        if desk is None or not desk.agents.review or desk.agents.tree is None:
            return None
        roles = desk.agents.roles
        reviewers = REVIEW_ROLES - disabled_roles(roles)
        if not reviewers or review_lane(roles) == merging_lane(roles):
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
        )
        lane = ReviewLane(desk, self._tasks, planner, hooks)
        desk.suggest = lane.suggest  # Set here, as the lane needs the desk it takes calls from.
        desk.report_finding = lane.report
        desk.dismiss_finding = lane.dismiss
        desk.completion_refusal = lane.completion_refusal
        return lane

    def _lane_runners(self) -> tuple[LaneRunner, ...]:
        """The runners of the lanes that start by themselves but the review lane: every lane of
        the enabled task roles but the one whose roles merge; none without agents."""
        desk = self._desk
        if desk is None:
            return ()
        roles = desk.agents.roles
        taken = {merging_lane(roles), *((self._lane.runner.lane,) if self._lane else ())}
        post = self._events.put_nowait
        parts = LaneParts(
            desk, self._tasks, self._gate, self._paused, post, self._pauses, self._is_habitat_ready
        )
        return tuple(
            LaneRunner(lane, names, parts)
            for lane, names in task_lanes(roles).items()
            if lane not in taken
        )

    def _session_lanes(self) -> Lanes:
        """The session's lanes: the one whose roles merge, which runs on the user's asking, the
        conversational roles', as they stand each time they're named, and those that start by
        themselves, the review lane among them."""
        review = (self._lane.runner,) if self._lane else ()
        runners = (*review, *self._runners)
        return Lanes(merging_lane(self._roles()), runners, lambda: self._seats.lanes)

    @property
    def _pauses(self) -> RuntimePauses:
        """What pauses the runtime of a task in a lane that starts by itself whose agent hit
        its limit or an outage: the work lane's turns, which say each pause."""
        return _LanePauses(lambda: self._turns)

    def _paused(self) -> str | None:
        """The runtime paused, on which no lane that starts by itself starts a task; none while
        none is."""
        return self._turns.runtime_paused

    async def _reviews_changed(self) -> None:
        """Save the review state, which may have changed, and the repository's super review
        count."""
        assert self._lane is not None  # Only the review lane changes it.
        await self._review_count.save(self._lane.planner.super_count)
        await self._save()

    async def _load_saved(self) -> None:
        """Have the review planner count on from the repository's saved super review count, and
        the holds on merges take on those kept, as the background work starts."""
        await self._load_review_count()
        if self._holds is not None:
            await self._holds.restore()

    async def _load_review_count(self) -> None:
        """Have the review planner, if there is one, count on from the repository's saved super
        review count, read once, as the background work starts."""
        if self._lane is not None:
            await self._review_count.count_on(self._lane.planner)

    async def _reread_saved(self) -> None:
        """Read the repository's saved super review count and the holds on merges kept again,
        now this orbit owns it: the orbit that owned it may have counted on, or started or
        lifted holds, since they were read; and detect its habitat, waiting for the first
        detection to end, so the work queued meanwhile is judged by the habitat stored."""
        if self._lane is not None:
            await self._review_count.recount_on(self._lane.planner)
        if self._holds is not None:
            await self._holds.restore()
        if self._habitat is not None:
            self._start_detection(self._habitat)
            await self._habitat.wait_detected()

    async def _save(self) -> None:
        """Save the session, if it's used, as it is now."""
        await self._switcher.save()

    async def _publish_agents(self, event: Event) -> None:
        """Publish ``event``, from the agents, charging what a turn that ends cost to the open
        session, as :class:`UsageAccounting` does."""
        await self._accounting.publish(event)

    def _step_names(self) -> tuple[str, ...]:
        """The names of the steps verifying tasks now."""
        return self._verifier.step_names

    async def close(self) -> None:
        """Stop a storage halt under way, the tries of the repository's lock, the loading of
        the super review count, the raising of ``session_started``, the schedules and the
        keeping of the copies, then decline the agents' calls held for approval, then drop the
        planner's wait to carry on a cut-off turn, then the work,
        as :meth:`_stop_work` does: the review lane, the other lanes that start by themselves,
        the startup check and the sets' runs, so that nothing wakes the work lane, then the work
        in progress, which stops its agent, and the conversational roles' turns; then stop their
        retired conversations, their conversations, the agents' host and the recording of turns'
        usage; then save the session as it ends, with the goal the planner's auto depth held,
        then stop saving it, releasing its lock, and the writing of its events to
        the store, then end every connection's stream, in that order.
        Each is stopped even if one before it fails or the close is cancelled, as
        :func:`close_all` does."""
        self._closing = True
        await close_all(self._stops())

    def _stops(self) -> list[Callable[[], Awaitable[None]]]:
        """What :meth:`close` awaits, in order: nothing that could wake the work lane runs once
        its turn is cancelled, as in :meth:`_stop_work`."""
        stops: list[Callable[[], Awaitable[None]]] = [
            self._halt.close,
            self._takeover.close,
            self._count_loader.close,
            self._opening.close,
            self._schedules.close,
            self._copy_keeper.close,
            self._detecting.close,
        ]
        if self._proposals is not None:
            stops.append(self._proposals.close)
        if self._builder is not None:
            stops.append(self._builder.close)
        stops += [self._decline_tool_calls, self._autopilot.close]
        stops += self._work_stops(self._stop_turns, final=True)
        stops += [self._seats.close_retired, self._seats.close]
        if self._desk is not None:
            stops.append(self._desk.stop)
        stops += [self._usage.close, self._save, self._keeper.close]
        stops += [self._events.close, self._end_connections]
        return stops

    async def _decline_tool_calls(self) -> None:
        """Decline the agents' calls held for approval, as orbit closes."""
        self._tool_calls.decline_all()

    async def _end_connections(self) -> None:
        """End every connection's stream once what it has queued is read."""
        self._connections.end()

    async def _stop_turns(self) -> None:
        """Cancel the work lane's and the conversational roles' turns, and wait for them to end;
        the work lane's turns stop for good."""
        await self._turns.close()
        await self._seats.stop_turns(final=True)

    async def _halt_turns(self) -> None:
        """Cancel the work lane's and the conversational roles' turns as the session halts, and
        wait for them to end; a run the usage limit stopped still starts again. The agents' calls
        held for approval stop expiring until the halt lifts."""
        self._tool_calls.pause()
        await self._turns.stop_turn()
        await self._seats.stop_turns(final=False)

    async def _stop_work(self) -> None:
        """Cancel the reviews, the other lanes that start by themselves, the startup check and the
        sets' runs, then the work lane's and the conversational roles' turns, as the session
        halts, and wait for them to end, each even if stopping one before it fails, as
        :func:`close_all` does; nothing that could wake the work lane runs once its turn is
        cancelled, but a run the usage limit stopped still waits to start again."""
        await close_all(self._work_stops(self._halt_turns, final=False))

    def _work_stops(
        self, stop_turns: Callable[[], Awaitable[None]], *, final: bool
    ) -> list[Callable[[], Awaitable[None]]]:
        """What :meth:`_stop_work` awaits, in order: the review lane, the other lanes that start
        by themselves, the startup check, the sets' runs, then ``stop_turns``, which stops the
        work lane's and the conversational roles' turns. The lanes and the checks are closed for
        good if ``final``, else stopped, to start again later."""
        parts = (self._lane, *self._runners, self._startup, self._sets)
        stops: list[Callable[[], Awaitable[None]]] = [
            p.close if final else p.stop for p in parts if p is not None
        ]
        landing = [] if self._work is None else [self._work.stop_releasing]
        return [*stops, *landing, stop_turns]

    def check_state(self) -> None:
        """Publish the open session's state, if that changed."""
        self._states.check()

    def start_background(self) -> None:
        """Start loading the super review count, raising ``session_started``, if it raises it,
        the tries of the repository's lock, and the keeping of the copies and the detection of
        the habitat, if habitats are enabled, unless read-only, as the owner's copies would look
        left over and its habitat is the owner's to keep, unless they were started for an
        earlier connection attaching here. A startup check a halt kept from starting starts
        once the halt lifts."""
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
        """Start the keeping of the copies and the detection of the habitat, then its build if
        it's due, each if there's one, as only the orbit owning the repository does; once."""
        if self._owned_started:
            return
        self._owned_started = True
        if self._copies is not None:
            self._copy_keeper.start(self._keep_copies(self._copies))
        if self._habitat is not None:
            self._start_detection(self._habitat)

    def _start_detection(self, detection: HabitatDetection) -> None:
        """Start opening the habitat ``detection`` owns, then its build if it's due, once; the
        waits for its first detection end as that work stops, even if closing stops it before
        it starts, or closed already, it never starts."""
        if self._detection_started:
            return
        self._detection_started = True
        self._detecting.ended = detection.stop_waiting
        if not self._detecting.start(self._open_habitat(detection)):
            detection.stop_waiting()

    async def _open_habitat(self, detection: HabitatDetection) -> None:
        """Open the habitat ``detection`` owns, through its proposals, which build it, if
        there's a builder, else through the detection alone, and tell the gateway what runs may
        reach as it stands, in an ``orbit.habitat.gateway`` span, then hold the wait for it the
        session open saved, if any, against it as it stands, once no switch is under way: a
        habitat stored proven anew while orbit was stopped publishes no change."""
        proposals = self._proposals
        await (detection.detect() if proposals is None else proposals.open())
        attributes = {AttributeKey.WORKSPACE_ID: self._workspace_id}
        # A span of its own: opening runs with none current, so a failure would go unrecorded.
        with self.telemetry.span(SpanName.HABITAT_GATEWAY, attributes):
            await self._tell_gateway()
        work = self._work
        if work is not None:
            await self._switcher.between_switches(work.recheck_habitat)

    def _run_check(self, checks: str, trigger: str) -> None:
        """Run the checks a trigger's ``checks`` names, as the trigger named ``trigger`` fired,
        now, unless the session is halted, else once the halt lifts: the startup check, for
        ``"task-checks"``, or else the set it names, if sets run here."""
        if checks != TASK_CHECKS:
            if self._sets is not None:
                self._sets.run(checks, trigger)
            return
        self._check_asked = True
        self._start_startup_check()

    def _start_startup_check(self) -> None:
        """Start the startup check, if there is one, once a trigger asked for it, unless it was
        started already, it has no steps to run or the session is halted."""
        startup = self._startup
        if startup is None or not self._check_asked:
            return
        if not startup.started and startup.steps and not self._halt.halted:
            startup.start()

    async def _recheck_startup(self) -> None:
        """Run the startup check again over the task checks that verify tasks now, as a landing
        changed them, stopping the one running, if any, first: now, unless the session is
        halted, else once the halt lifts; not if there's no startup check or no steps."""
        startup = self._startup
        if startup is None:
            return
        await startup.renew(self._verifier.task_checks)
        self._check_asked = True
        self._start_startup_check()

    def _no_steps(self) -> bool:
        """Whether there are no steps to verify tasks."""
        return self._verification_state() == "missing"

    def _verification_state(self) -> VerificationState:
        """What verification is now, as ``session_started`` says it: configured with at least
        one step, missing with none, until a reloaded config sets some."""
        return verification_state(self._verifier.task_checks)

    async def _leftovers(self) -> list[str]:
        """Notes on the work earlier runs left in the coder's tree; none while read-only, as
        the owner's live work would look left over."""
        tree = self._desk.agents.tree if self._desk and not self._takeover.read_only else None
        return await tree.leftovers() if tree else []

    async def _snapshot(self, last_active: datetime | None = None) -> Shown:
        """The session open here, last active at ``last_active``, as it stands now, with its
        latest events, and why it shows none if they can't be read."""
        return await self._snapshots.snapshot(last_active)
