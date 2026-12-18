"""Routes each backend event to the widgets and hosts that show it."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol, assert_never

from orbit.protocol import (
    HIDDEN_EVENTS,
    PLANNER,
    PLANNER_LANE,
    STORAGE_FAILED,
    WORK_LANE,
    AgentEntry,
    AgentsChanged,
    ApprovalDecided,
    ApprovalRequested,
    AutoEnded,
    BatchChanged,
    BatchDeleted,
    BatchFinished,
    BusyChanged,
    BusyLane,
    Catalog,
    CommandRefused,
    ContractChanged,
    ConversationReset,
    DirectoryListing,
    ErrorOccurred,
    Event,
    HabitatChanged,
    HabitatProgress,
    HistoryPage,
    MergeHold,
    MessageSent,
    OwnershipOffered,
    OwnershipTaken,
    PairChanged,
    PeerMessageSent,
    PlannerDepth,
    PlannerDepthChanged,
    ReportShown,
    ReportsListed,
    ReviewStatus,
    SessionStateChanged,
    SessionSummary,
    Settings,
    SettingsChanged,
    Snapshot,
    StepState,
    TaskChanged,
    TasksChanged,
    TaskState,
    ToolCallDecided,
    ToolCallHeld,
    TriggerEntry,
    Usage,
    UsageChanged,
    UsageTotals,
    VerificationChanged,
    WorkspaceCloning,
)
from orbit.tui.view.approvals import HeldDecision, HeldRequest
from orbit.tui.view.auto_end import Toast, ToastSeverity, word_auto_ended
from orbit.tui.view.batch_end import word_batch_finished
from orbit.tui.view.commands import CommandDesk
from orbit.tui.view.common import TaskWait
from orbit.tui.view.events import (
    ANSWER_EVENTS,
    FEED_EVENTS,
    OWNERSHIP_EVENTS,
    SESSION_EVENTS,
    STATE_EVENTS,
    AnswerEvent,
    ApprovalEvent,
    BatchChange,
    OwnershipEvent,
    PairEvent,
    ProgressEvent,
    ReportEvent,
    SessionEvent,
    StateEvent,
    StreamEvent,
    in_group,
)
from orbit.tui.view.feed import ConversationFeed
from orbit.tui.view.history import HistoryPager
from orbit.tui.view.navigation import Navigation
from orbit.tui.view.reports import ReportShelf
from orbit.tui.view.rules import reset_entry
from orbit.tui.view.seats import Seats
from orbit.tui.view.settings import ReportedDepth
from orbit.tui.view.spend import UsageCorner
from orbit.tui.view.storage import StorageHalt
from orbit.tui.view.takeover import TakeoverOffer
from orbit.tui.view.tasks import map_role_skills, role_lanes, usage_unknown_roles
from orbit.tui.view.triggers import trigger_key_labels


class TranscriptPane(Protocol):
    """The conversation window, as the router shows events in it."""

    def track(self, event: Event, roles: Mapping[str, str]) -> None: ...

    def show_session(self, name: str | None) -> None: ...


class TabsPane(Protocol):
    """The conversation's tabs, as the router shows events in them."""

    @property
    def roles(self) -> Mapping[str, str]: ...

    def track(self, event: Event) -> None: ...

    def pin(self, lanes: Mapping[str, BusyLane]) -> None: ...

    def group(self, triggers: Sequence[TriggerEntry]) -> None: ...

    def set_busy(self, lane: BusyLane, busy: bool) -> None: ...


class PromptPane(Protocol):
    """The prompt, as the router marks it."""

    def show_target(self, role: str, label: str) -> None: ...

    def show_busy(self, busy: bool) -> None: ...

    def show_read_only(self, read_only: bool) -> None: ...

    def show_settings(self, settings: Settings, depth: PlannerDepth | None) -> None: ...


class StatusPane(Protocol):
    """A line showing a status, hidden while there's none."""

    def show(self, note: str | None) -> None: ...


class TaskListPane(Protocol):
    """The task list, as the router shows the tasks in it."""

    def show(self, tasks: Sequence[TaskState]) -> None: ...

    def show_task(self, task: TaskState) -> None: ...

    def show_lanes(self, lanes: Mapping[str, str]) -> None: ...

    def show_usage_unknown(self, roles: frozenset[str]) -> None: ...

    def show_role_skills(self, skills: Mapping[str, tuple[str, ...]]) -> None: ...

    def show_mapped_skills(self, skills: Sequence[str]) -> None: ...

    @property
    def merge_holds(self) -> tuple[MergeHold, ...]: ...

    def show_waiting(self, waiting: tuple[TaskWait, ...]) -> None: ...

    def show_merge_holds(self, holds: Sequence[MergeHold], waiting: Sequence[str]) -> None: ...

    def widen(self) -> None: ...

    def let_go(self) -> None: ...

    def reset_usage(self, usage: Usage) -> None: ...


class StepsPane(Protocol):
    """The verification steps, as the router shows them."""

    def show(self, steps: Sequence[StepState], title: str = "", output: str = "") -> None: ...


class UsagePane(Protocol):
    """The usage limits, as the router shows them."""

    def show(self, event: UsageChanged) -> None: ...


class AgentsPane(Protocol):
    """The agents running, as the router shows them."""

    def track(self, event: Event) -> None: ...

    def show_review(self, status: ReviewStatus | None) -> None: ...


class Approvals(Protocol):
    """The consultations and the agents' calls held for the user's approval, as the router
    follows them."""

    def show(self, request: HeldRequest) -> None: ...

    def settle(self, event: HeldDecision) -> None: ...

    def follow(self, requests: tuple[HeldRequest, ...]) -> None: ...


class ModelChoices(Protocol):
    """The settings pickers, as the router offers model choices in them, with the id each
    resolves to."""

    def show_choices(self, choices: tuple[str, ...], ids: Mapping[str, str]) -> None: ...


@dataclass(frozen=True)
class Panes:
    """The app's widgets that show events: the conversation's ``transcript`` and ``tabs``, the
    ``prompt`` and, by it, the ``viewing`` mark and the line saying the run is ``paused``, and
    the sidebar's ``task_list``, ``verification`` steps, ``usage`` and ``agents``."""

    transcript: TranscriptPane
    tabs: TabsPane
    prompt: PromptPane
    viewing: StatusPane
    paused: StatusPane
    task_list: TaskListPane
    verification: StepsPane
    usage: UsagePane
    agents: AgentsPane


@dataclass(frozen=True)
class Handlers:
    """The app's hosts and helpers that follow events."""

    feed: ConversationFeed
    pager: HistoryPager
    desk: CommandDesk
    approvals: Approvals
    pickers: ModelChoices
    navigation: Navigation
    halt: StorageHalt
    takeover: TakeoverOffer
    reports: ReportShelf
    corner: UsageCorner


@dataclass(frozen=True)
class AppHooks:
    """What the router asks of the app itself: to ``label_triggers``' keys, to
    ``leave_closed_detail`` once the conversation's detail pane closed, to
    ``unfocus_task_list`` if it has the focus, to ``refresh_keys`` shown, as the holds on
    merges change, and to show a ``toast`` and ring the terminal ``bell``, as the auto depth's
    goal ends or a batch finishes."""

    label_triggers: Callable[[dict[str, str | None]], None]
    leave_closed_detail: Callable[[], None]
    unfocus_task_list: Callable[[], None]
    refresh_keys: Callable[[], None]
    toast: Callable[[str, ToastSeverity], None]
    bell: Callable[[], None]


class EventRouter:
    """Shows each event in the ``panes`` and the ``handlers`` it concerns, asking the app for
    what only it does through ``hooks``; it keeps which lanes are busy, as last reported, and
    the conversational roles' ``seats``, with their settings, those of the workspace this
    frontend is on."""

    def __init__(self, panes: Panes, handlers: Handlers, hooks: AppHooks) -> None:
        self._panes = panes
        self._handlers = handlers
        self._hooks = hooks
        # Which lanes have work in progress, as last reported (or just requested).
        self._busy: dict[BusyLane, bool] = {WORK_LANE: False, PLANNER_LANE: False}
        self.seats = Seats(panes.prompt, self.busy)
        self._agents: tuple[AgentEntry, ...] = ()  # The roles shown, those of no workspace.
        self._mapped_skills: tuple[str, ...] = ()  # The mapped skills shown, likewise.

    def busy(self, lane: BusyLane) -> bool:
        """Whether ``lane`` has work in progress, as last reported or set; a lane not reported
        yet has none."""
        return self._busy.get(lane, False)

    def render(self, event: Event) -> None:
        """Show ``event`` wherever it concerns."""
        self._follow_agents(event)
        self._show(event)
        self._follow_halt(event)
        # Last, once the turn it ends is counted in the session's total.
        self._handlers.corner.track(event)
        if isinstance(event, ErrorOccurred):
            self._handlers.navigation.follow_error(event)

    def _show(self, event: Event) -> None:
        """Show ``event`` in the panes or the handler of its group."""
        if in_group(event, STATE_EVENTS):
            self._render_state(event)
        elif in_group(event, FEED_EVENTS):
            self._handlers.feed.render(event)
        elif in_group(event, SESSION_EVENTS):
            self._render_session(event)
        elif in_group(event, ANSWER_EVENTS):
            self._render_answer(event)
        elif in_group(event, HIDDEN_EVENTS):
            pass  # Kept in the log and sent to telemetry, but shown nowhere.
        else:
            assert_never(event)

    def set_busy(self, lane: BusyLane, busy: bool) -> None:
        """Note whether ``lane`` is ``busy``, showing it on the tabs of the conversational roles
        answering in it, and on the prompt if it talks to one."""
        self._busy[lane] = busy
        self._panes.tabs.set_busy(lane, busy)
        self.seats.follow_busy(lane, busy)

    def show_viewing(self) -> None:
        """Mark the prompt while the session viewed isn't the active one, or hide the mark, say
        by it while the session viewed's run is paused, and have the tasks waiting say when the
        session viewed waits for a coder, or its checks for a slot, and follow the roles of the
        workspace this frontend is on, and the skills its project maps, if it moved or they
        changed."""
        place = self._handlers.navigation.place
        self._panes.viewing.show(place.mark)
        self._panes.paused.show(place.paused)
        self._panes.task_list.show_waiting(place.task_waits)
        self._follow_roles()
        self._follow_mapped_skills()

    def _follow_roles(self) -> None:
        """Pin a tab for each conversational role of the workspace this frontend is on, which
        the prompt talks to while its tab is shown, and tag the tasks with their roles' lanes,
        whether their usage is unknown and their skills, once those roles differ from the ones
        shown; before a workspace is open there's only the planner."""
        navigation = self._handlers.navigation
        agents = navigation.catalog.agents(navigation.place.workspace)
        if agents == self._agents:
            return
        self._agents = agents
        self.seats.follow_catalog(agents)
        self._panes.tabs.pin(self.seats.lanes)
        self._panes.task_list.show_lanes(role_lanes(agents))
        self._panes.task_list.show_usage_unknown(usage_unknown_roles(agents))
        self._panes.task_list.show_role_skills(map_role_skills(agents))

    def _follow_mapped_skills(self) -> None:
        """Have the tasks show the skills the project of the workspace this frontend is on maps,
        once they differ from the ones shown."""
        navigation = self._handlers.navigation
        mapped = navigation.catalog.mapped_skills(navigation.place.workspace)
        if mapped == self._mapped_skills:
            return
        self._mapped_skills = mapped
        self._panes.task_list.show_mapped_skills(mapped)

    def _render_answer(self, event: AnswerEvent) -> None:
        """Follow what the backend made of a command, noting the role a message it accepted went
        to as answering in its lane."""
        if isinstance(event, MessageSent):
            self.seats.follow_message(event.agent)
        self._handlers.desk.answer(event)

    def _render_ownership(self, event: OwnershipEvent) -> None:
        """Ask whether to take over the repository offered, or close the offer once it's
        settled, clearing the read-only mark if this orbit owns it."""
        takeover = self._handlers.takeover
        if isinstance(event, OwnershipOffered):
            takeover.offered()
            return
        takeover.settled()
        if isinstance(event, OwnershipTaken):
            self._panes.prompt.show_read_only(False)

    def _follow_halt(self, event: Event) -> None:
        """Show the halt a storage error or a command refused for it reports."""
        match event:
            case (
                ErrorOccurred(code=code, message=message)
                | CommandRefused(code=code, message=message)
            ) if code == STORAGE_FAILED:
                self._handlers.halt.halted(message)

    def _render_session(self, event: SessionEvent) -> None:
        """Rule off a conversational role's conversation where it was reset, show a snapshot of
        the session viewed or a page of its history, follow a catalog, or follow the session's
        hold on the repository, or tell the user the auto depth's goal ended, with a toast and
        the bell, beside the notice that comes with it."""
        if isinstance(event, Snapshot):
            self._render_snapshot(event)
        elif isinstance(event, Catalog):
            self._render_catalog(event)
        elif isinstance(event, HistoryPage):
            self._handlers.pager.show(event)
        else:
            self._follow_session(event)

    def _follow_session(self, event: OwnershipEvent | ConversationReset | AutoEnded) -> None:
        """Follow the session's hold on the repository, rule off a conversational role's
        conversation where it was reset, or tell the user the auto depth's goal ended."""
        if in_group(event, OWNERSHIP_EVENTS):
            self._render_ownership(event)
        elif isinstance(event, ConversationReset):
            self._handlers.feed.append(*reset_entry(event.agent), event.agent)
        else:
            self._announce(word_auto_ended(event))

    def _announce(self, toast: Toast) -> None:
        """Show ``toast``, and ring the bell once."""
        self._hooks.toast(toast.message, toast.severity)
        self._hooks.bell()

    def _render_catalog(self, catalog: Catalog) -> None:
        """Label the trigger keys from ``catalog``, pin a tab for each tab its triggers name,
        list its workspaces and sessions, titling
        the conversation with the name of the session viewed, renamed perhaps, and follow the
        roles of the workspace the app is on; one that no longer lists the workspace the app is
        on opens the workspace picker. In process, the first catalog opens the session picker,
        if the app picks one."""
        self._hooks.label_triggers(trigger_key_labels(catalog.triggers))
        self._panes.tabs.group(catalog.triggers)
        navigation = self._handlers.navigation
        navigation.follow_catalog(catalog)
        attached = navigation.place.attached_session
        if attached is not None:
            self._panes.transcript.show_session(attached.name)
        self.show_viewing()

    def _open_session(self, session: SessionSummary) -> None:
        """Title the conversation with ``session``'s name, take the task list out of list
        mode, show all its tasks again, let it follow again and start its total from what
        ``session`` spent."""
        self._panes.transcript.show_session(session.name)
        self._hooks.unfocus_task_list()
        self._panes.task_list.widen()
        self._panes.task_list.let_go()
        self._panes.task_list.reset_usage(session.usage)

    def _render_snapshot(self, snapshot: Snapshot) -> None:
        """Replace the state shown with ``snapshot``'s, the conversation with its transcript's,
        and open the session it holds, asking about the repository while it says it's offered;
        the agents pane follows it as it follows every event, and the working row once its
        roles are known."""
        panes, handlers = self._panes, self._handlers
        handlers.pickers.show_choices(snapshot.model_choices, snapshot.model_ids)
        self.seats.follow_depth(
            ReportedDepth(
                snapshot.planner_depth,
                snapshot.planner_depth_in_effect,
                snapshot.planner_depth_default,
            )
        )
        self.seats.replace_settings({**snapshot.role_settings, PLANNER: snapshot.settings})
        self.seats.forget_answering()
        for lane, busy in snapshot.busy.items():
            self.set_busy(lane, busy)
        self._show_tasks(snapshot.tasks)
        self._show_merge_holds(snapshot.merge_holds, snapshot.waiting_to_merge)
        panes.verification.show(snapshot.steps, snapshot.steps_title, snapshot.steps_output)
        panes.agents.show_review(snapshot.review)
        handlers.approvals.follow((*snapshot.approvals, *snapshot.tool_calls))
        # Its tasks shown first, as the transcript's notes on them read them, and its usage
        # set after, as the transcript's turns count theirs.
        handlers.feed.replace(
            (envelope.payload for envelope in snapshot.transcript), snapshot.agents
        )
        self._hooks.leave_closed_detail()
        panes.transcript.track(snapshot, panes.tabs.roles)
        handlers.pager.follow(snapshot)
        self._open_session(snapshot.session)
        handlers.navigation.view(snapshot)
        self.show_viewing()
        panes.prompt.show_read_only(snapshot.read_only)
        handlers.takeover.follow(snapshot.ownership_offered)
        if snapshot.storage_halt is None:
            handlers.halt.lifted()
        else:
            handlers.halt.halted(snapshot.storage_halt)

    def _render_state(self, event: StateEvent) -> None:
        """Show a snapshot of backend state, or a decision it waits for."""
        match event:
            case SettingsChanged() | PlannerDepthChanged():
                self._follow_settings(event)
            case BusyChanged(busy=busy, lane=lane):
                self.set_busy(lane, busy)
            case TasksChanged() | TaskChanged():
                self._show_board(event)
            case (
                AgentsChanged()
                | UsageTotals()
                | BatchChanged()
                | BatchDeleted()
                | BatchFinished()
                | DirectoryListing()
                | ReportsListed()
                | ReportShown()
                | ApprovalRequested()
                | ApprovalDecided()
                | ToolCallHeld()
                | ToolCallDecided()
                | HabitatChanged()
                | HabitatProgress()
                | PairChanged()
                | ContractChanged()
                | PeerMessageSent()
            ):
                self._follow_stream(event)
            case _:
                self._show_progress(event)

    def _follow_approval(self, event: ApprovalEvent) -> None:
        """Ask about a consultation, or an agent's call, held for approval, or stop asking once
        it's settled."""
        if isinstance(event, ApprovalRequested | ToolCallHeld):
            self._handlers.approvals.show(event)
        else:
            self._handlers.approvals.settle(event)

    def _follow_settings(self, event: SettingsChanged | PlannerDepthChanged) -> None:
        """Note the planner's depth ``event`` reports, or offer the model choices it reports,
        with the id each resolves to, and note its role's settings; each shows under the prompt
        while it talks to that role."""
        if isinstance(event, PlannerDepthChanged):
            self.seats.follow_depth(ReportedDepth(event.depth, event.in_effect, event.default))
            return
        self._handlers.pickers.show_choices(event.model_choices, event.model_ids)
        self.seats.follow_settings(event.role, event.settings)

    def _follow_stream(
        self,
        event: StreamEvent
        | ReportEvent
        | ApprovalEvent
        | HabitatChanged
        | HabitatProgress
        | PairEvent,
    ) -> None:
        """Show the agents running across workspaces and the batches the server keeps in the
        workspace picker, the server's directories in its explorer, the reports asked for in
        their list, and the consultations and the agents' calls held for approval in their
        modal, and tell the user a batch finished, with a toast and the bell, whatever session
        is viewed; nothing shows what turns cost across them, nor the workspace's habitat
        and its build's progress, nor its pairs of tasks yet."""
        if isinstance(event, AgentsChanged | DirectoryListing | BatchChange):
            self._follow_control_plane(event)
        elif isinstance(event, ReportsListed | ReportShown):
            self._handlers.reports.follow(event)
        elif isinstance(event, ApprovalEvent):
            self._follow_approval(event)
        elif isinstance(event, BatchFinished):
            self._announce(word_batch_finished(event))

    def _follow_control_plane(self, event: AgentsChanged | DirectoryListing | BatchChange) -> None:
        """Show the agents running or the batches kept in the workspace picker, or the server's
        directories in its explorer."""
        navigation = self._handlers.navigation
        if isinstance(event, AgentsChanged):
            navigation.follow_agents(event)
        elif isinstance(event, DirectoryListing):
            navigation.follow_listing(event)
        else:
            navigation.follow_batches(event)

    def _follow_agents(self, event: Event) -> None:
        panes = self._panes
        panes.agents.track(event)
        panes.tabs.track(event)
        # A snapshot's roles are known only once it replaces the conversation.
        if not isinstance(event, Snapshot):
            panes.transcript.track(event, panes.tabs.roles)

    def _show_merge_holds(self, holds: Sequence[MergeHold], waiting: Sequence[str]) -> None:
        """Show the ``holds`` on merges and the tasks whose work is ``waiting`` for them on the
        task list, refreshing the keys shown once the holds change, as ctrl+f shows only while
        merges are held."""
        task_list = self._panes.task_list
        changed = tuple(holds) != task_list.merge_holds
        task_list.show_merge_holds(holds, waiting)
        if changed:
            self._hooks.refresh_keys()

    def _follow_session_state(self, changed: SessionStateChanged) -> None:
        """Note ``changed``'s session's state wherever it's shown, the holds on merges among it
        if it's the session viewed."""
        if changed.session == self._handlers.navigation.place.attached:
            self._show_merge_holds(changed.merge_holds, changed.waiting_to_merge)
        self._handlers.navigation.follow_state(changed)
        self.show_viewing()

    def _show_tasks(self, tasks: tuple[TaskState, ...]) -> None:
        self._panes.task_list.show(tasks)

    def _show_board(self, event: TasksChanged | TaskChanged) -> None:
        """Show the tasks ``event`` publishes: the whole list, or one task in place of the task
        with its id, the rest of the list as it is."""
        if isinstance(event, TasksChanged):
            self._show_tasks(event.tasks)
            return
        self._panes.task_list.show_task(event.task)

    def _show_progress(self, event: ProgressEvent) -> None:
        """Show the verification steps' progress, whether review is paused, usage limits, a
        clone's progress or a session's state, which the pickers show."""
        if isinstance(event, VerificationChanged):
            self._panes.verification.show(event.steps, event.title, event.output)
        elif isinstance(event, ReviewStatus):
            self._panes.agents.show_review(event)
        elif isinstance(event, UsageChanged):
            self._panes.usage.show(event)
        elif isinstance(event, WorkspaceCloning):
            self._handlers.navigation.follow_cloning(event)
        else:
            self._follow_session_state(event)
