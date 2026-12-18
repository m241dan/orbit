"""Which events are worth rendering."""

from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import TypeIs, get_args

from orbit.protocol import (
    AgentExited,
    AgentRequest,
    AgentsChanged,
    ApprovalDecided,
    ApprovalRequested,
    AssistantMessage,
    AutoEnded,
    BatchChanged,
    BatchDeleted,
    BatchFinished,
    BusyChanged,
    Catalog,
    CommandAccepted,
    CommandRefused,
    ConsultationAnswered,
    ConsultationAsked,
    ContractChanged,
    ConversationReset,
    DirectoryListing,
    ErrorOccurred,
    Event,
    HabitatChanged,
    HabitatProgress,
    HistoryPage,
    MessageSent,
    OwnershipDeclined,
    OwnershipOffered,
    OwnershipTaken,
    PairChanged,
    PeerMessageSent,
    PlannerDepthChanged,
    ReportShown,
    ReportsListed,
    ReviewStatus,
    SessionStateChanged,
    SettingsChanged,
    Snapshot,
    TaskChanged,
    TaskMerged,
    TasksChanged,
    TaskStarted,
    ToolCallDecided,
    ToolCallFinished,
    ToolCallHeld,
    ToolCallStarted,
    TurnFinished,
    TurnStarted,
    UsageChanged,
    UsageTotals,
    VerificationChanged,
    VerificationFinished,
    VerificationSkipped,
    VerificationStarted,
    Welcome,
    WorkspaceCloning,
)
from orbit.tui.view.progress import TaskProgress
from orbit.tui.view.transcript import AgentNote

ProgressEvent = (
    VerificationChanged | ReviewStatus | UsageChanged | SessionStateChanged | WorkspaceCloning
)
"""Snapshots of progress: the verification steps', whether review is paused, usage limits, a
session's state and a clone's progress."""

BatchChange = BatchChanged | BatchDeleted
"""A change to the batches the server keeps: one batch kept anew or changed, or one deleted."""

StreamEvent = AgentsChanged | UsageTotals | DirectoryListing | BatchChange | BatchFinished
"""The control plane's own events: snapshots of the control-plane stream, the agents running
and the usage totals across the workspaces, which the TUI doesn't watch; a listing of the
server's directories, which the workspace picker's explorer asks for; the batches the server
keeps, which the workspace picker and the batch view show; and the news that a batch finished,
which every TUI tells, whatever session it views."""

ConsultationEvent = ConsultationAsked | ConsultationAnswered
"""A consultation asked, or its place in line, and its reply, which the asker hears as a
message."""

ReportEvent = ReportsListed | ReportShown
"""The workspace's reports, or one of them, which the reports list asked for."""

ApprovalEvent = ApprovalRequested | ApprovalDecided | ToolCallHeld | ToolCallDecided
"""A consultation, or an agent's call to an MCP tool, held for the user's approval, and its
settling."""

PairEvent = PairChanged | ContractChanged | PeerMessageSent
"""A pair of tasks in two workspaces, its contract's changes, and the messages its sides send,
which the TUI doesn't show yet."""

StateEvent = (
    SettingsChanged
    | PlannerDepthChanged
    | BusyChanged
    | TasksChanged
    | TaskChanged
    | ProgressEvent
    | StreamEvent
    | ReportEvent
    | ApprovalEvent
    | HabitatChanged
    | HabitatProgress
    | PairEvent
)
"""Snapshots of backend state, or a decision it waits for, the reports asked for, and the
workspace's habitat and its build's progress and its pairs of tasks, which the TUI doesn't show
yet."""

TurnEvent = (
    TurnStarted
    | TurnFinished
    | ErrorOccurred
    | AssistantMessage
    | ToolCallStarted
    | ToolCallFinished
)
"""Events of an agent's turns: their start and end, errors, messages and tool calls."""

ActivityEvent = AgentNote | AgentRequest | AgentExited
"""Agents' activity, notices, the startup check's result and events lost when storage failed."""

FeedEvent = TurnEvent | TaskProgress | ActivityEvent | ConsultationEvent
"""Events the conversation shows as they come."""

OwnershipEvent = OwnershipOffered | OwnershipTaken | OwnershipDeclined
"""The session's hold on the repository: offered, taken or declined."""

SessionEvent = ConversationReset | Snapshot | Catalog | HistoryPage | OwnershipEvent | AutoEnded
"""Events about the session viewed: a reset conversation, a snapshot, a catalog, a page of
history, its hold on the repository, or the auto depth's goal ended."""

AnswerEvent = CommandAccepted | CommandRefused | Welcome | MessageSent
"""What the backend makes of a command: its outcome, or the message it accepted."""

STATE_EVENTS: tuple[type[StateEvent], ...] = get_args(StateEvent)
TASK_PROGRESS_EVENTS: tuple[type[TaskProgress], ...] = get_args(TaskProgress)
ACTIVITY_EVENTS: tuple[type[ActivityEvent], ...] = get_args(ActivityEvent)
CONSULTATION_EVENTS: tuple[type[ConsultationEvent], ...] = get_args(ConsultationEvent)
FEED_EVENTS: tuple[type[FeedEvent], ...] = get_args(FeedEvent)
OWNERSHIP_EVENTS: tuple[type[OwnershipEvent], ...] = get_args(OwnershipEvent)
SESSION_EVENTS: tuple[type[SessionEvent], ...] = get_args(SessionEvent)
ANSWER_EVENTS: tuple[type[AnswerEvent], ...] = get_args(AnswerEvent)
"""The classes in each grouping, for ``isinstance``."""


def in_group[T](event: object, group: tuple[type[T], ...]) -> TypeIs[T]:
    """Whether ``event`` is one of the classes in ``group``."""
    return isinstance(event, group)


# Snapshot events a later one of the same type replaces, unless one of these events, which
# read the state the snapshot sets, lies between them.
SUPERSEDED_UNLESS: Mapping[type[Event], tuple[type[Event], ...]] = MappingProxyType(
    {
        TasksChanged: (
            TaskStarted,
            VerificationStarted,
            VerificationSkipped,
            VerificationFinished,
            TaskMerged,
        ),
        VerificationChanged: (VerificationStarted, VerificationFinished),
        ReviewStatus: (),
        SettingsChanged: (),
    }
)


def coalesce(events: Sequence[Event]) -> list[Event]:
    """The ``events`` to render, in order: without the snapshots a later one replaces before
    anything reads them."""
    kept: list[Event] = []
    superseded: dict[object, type[Event]] = {}  # The snapshots replaced later, by what replaces.
    for event in reversed(events):
        kind, replaced = type(event), _replaced_by(event)
        if replaced not in superseded:
            kept.append(event)
        if kind in SUPERSEDED_UNLESS:
            superseded[replaced] = kind
        superseded = {k: s for k, s in superseded.items() if kind not in SUPERSEDED_UNLESS[s]}
    kept.reverse()
    return kept


def _replaced_by(event: Event) -> object:
    """What a later snapshot shares with ``event`` to replace it: its type, and for settings,
    their role too."""
    if isinstance(event, SettingsChanged):
        return SettingsChanged, event.role
    return type(event)
