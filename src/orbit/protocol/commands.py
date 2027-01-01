from typing import Annotated, Literal, Self

from pydantic import Field, TypeAdapter, model_validator

from orbit.protocol.batches import BatchSpec
from orbit.protocol.models import (
    Attachment,
    ContractService,
    ContractStep,
    HabitatStep,
    PlannerDepth,
    Settings,
    TaskSpec,
    _Message,
)
from orbit.protocol.names import PLANNER, WORK_LANE, BusyLane


class Hello(_Message):
    """Open the stream as ``client``, speaking ``protocol_version`` of the protocol; it must
    come before any other command. Answered with ``Welcome``, then a ``Catalog``, or refused;
    it attaches the connection to no session, which ``Attach`` does. ``since`` is the last
    ``seq`` the client saw, if any; once the connection attaches to a workspace's open session,
    that session's events after it are sent again in place of a ``Snapshot`` when they're all
    it missed. With ``brief_tasks``, each task that ended for good comes ``brief``, its prompt's
    title alone, but for those a ``Snapshot``'s transcript starts; ``ShowTask`` asks for one
    whole."""

    type: Literal["hello"] = "hello"
    client: str
    protocol_version: int
    since: int | None = None
    brief_tasks: bool = False


class SendMessage(_Message):
    """Send ``text`` and the files ``attachments`` to the conversational agent ``agent``, which
    answers in its own lane; ``text`` may be empty only when the message carries files."""

    type: Literal["send_message"] = "send_message"
    agent: str = Field(min_length=1)
    text: str
    attachments: tuple[Attachment, ...] = Field(default=(), exclude_if=lambda files: not files)

    @model_validator(mode="after")
    def _say_something(self) -> Self:
        if not self.attachments and not self.text.strip():
            raise ValueError("A message needs text or attachments.")
        return self


class CancelTurn(_Message):
    """Stop the work in ``lane``: the planner's turn, the task run, or the task running in a lane
    that starts by itself."""

    type: Literal["cancel_turn"] = "cancel_turn"
    lane: BusyLane = WORK_LANE


class UpdateSettings(_Message):
    """Replace the session's settings for the conversational role ``role``, the planner unless
    given; they apply from its next turn."""

    type: Literal["update_settings"] = "update_settings"
    settings: Settings
    role: str = Field(default=PLANNER, min_length=1)


class SetPlannerDepth(_Message):
    """Pick the depth the planner asks at for the session, ``depth``, or none for its role's,
    the config's; it applies from the planner's next prompt."""

    type: Literal["set_planner_depth"] = "set_planner_depth"
    depth: PlannerDepth | None


class AddTask(_Message):
    """Append ``task`` to the backend's task list."""

    type: Literal["add_task"] = "add_task"
    task: TaskSpec


class EditTask(_Message):
    """Replace task ``task_id`` with ``task`` and make it pending again.

    Rejected while that task runs.
    """

    type: Literal["edit_task"] = "edit_task"
    task_id: str
    task: TaskSpec


class RunTasks(_Message):
    """Run the task list: every task that hasn't finished, in order, each in a new context.

    Tasks added while it runs join in. Rejected while a run is in progress (the planner's
    turns don't count); ``CancelTurn`` stops the task in progress and the run.
    """

    type: Literal["run_tasks"] = "run_tasks"


class ReleaseHold(_Message):
    """Release every hold on merges into the user's branch by hand, though the sets holding them
    haven't passed: the work waiting lands, in order, as when the last hold lifts. Refused while
    no hold is on."""

    type: Literal["release_hold"] = "release_hold"


class AcceptTask(_Message):
    """Make draft task ``task_id`` (one the planner proposed) a real task, to be run."""

    type: Literal["accept_task"] = "accept_task"
    task_id: str


class ApproveScenarios(_Message):
    """Approve the one-line titles of the open session's hidden scenarios ``scenario_ids``, so
    they count; ``standing`` says they're approved under the owner's standing permission rather
    than by the owner. One already approved is left as it is. Refused, changing nothing, when
    any id isn't one of the session's scenarios or is retired."""

    type: Literal["approve_scenarios"] = "approve_scenarios"
    scenario_ids: tuple[Annotated[int, Field(ge=1)], ...] = Field(min_length=1)
    standing: bool = Field(default=False, exclude_if=lambda standing: not standing)


class RetireScenarios(_Message):
    """Retire the open session's hidden scenarios ``scenario_ids``, so they no longer count or
    run. Refused, changing nothing, when any id isn't one of the session's scenarios or is
    already retired."""

    type: Literal["retire_scenarios"] = "retire_scenarios"
    scenario_ids: tuple[Annotated[int, Field(ge=1)], ...] = Field(min_length=1)


MAX_SCENARIO_ANSWER_CHARACTERS = 2000


class AnswerScenario(_Message):
    """Answer the arbiter's question on the open session's hidden scenario ``scenario_id``, so
    an arbiter judges it again with the ``answer``. Refused, changing nothing, when it isn't one
    of the session's scenarios, is retired or has no question waiting."""

    type: Literal["answer_scenario"] = "answer_scenario"
    scenario_id: int = Field(ge=1)
    answer: str = Field(min_length=1, max_length=MAX_SCENARIO_ANSWER_CHARACTERS)


class ShowScenario(_Message):
    """Ask for the hidden scenario ``scenario_id`` of the session this connection views, answered
    to this connection alone with ``ScenarioShown``: its interface and history, and with
    ``test`` its hidden test's files, command and last output too. A read-only view of a saved
    session asks for that session's. Refused with ``invalid`` when it isn't one of the session's
    scenarios, and with ``internal`` when the store can't read it."""

    type: Literal["show_scenario"] = "show_scenario"
    scenario_id: int = Field(ge=1)
    test: bool = False


class ShowFinding(_Message):
    """Ask for finding ``finding`` of lens review task ``task_id`` of the session this connection
    views, answered to this connection alone with ``FindingShown``: its body, its proof's note and
    the proof of it, never its hidden variant's files. A read-only view of a saved session asks
    for that session's. Refused with ``invalid`` when the store keeps no such finding, and with
    ``internal`` when it can't read it."""

    type: Literal["show_finding"] = "show_finding"
    task_id: str
    finding: str


class RemoveTask(_Message):
    """Take task ``task_id`` off the list; rejected while it runs."""

    type: Literal["remove_task"] = "remove_task"
    task_id: str


class CancelAgent(_Message):
    """Stop agent ``agent_id``'s work: a review on its own, or the run (or planner turn) it's in."""

    type: Literal["cancel_agent"] = "cancel_agent"
    agent_id: str


class FireTrigger(_Message):
    """Fire the manual trigger named ``trigger`` with ``input`` as its template values."""

    type: Literal["fire_trigger"] = "fire_trigger"
    trigger: str = Field(min_length=1)
    input: dict[str, str] = Field(default={})


ApprovalDecision = Literal["allow", "allow_hour", "deny"]


class DecideApproval(_Message):
    """The user's ``decision`` on consultation ``consultation``, held for approval as
    ``ApprovalRequested`` said. The first decision applies; refused with ``unknown`` once it's
    decided, or for a consultation that isn't held."""

    type: Literal["decide_approval"] = "decide_approval"
    consultation: int = Field(ge=1)
    decision: ApprovalDecision


ToolCallAnswer = Literal["allow", "deny"]


class DecideToolCall(_Message):
    """The user's ``decision`` on the agent's call ``call`` to an MCP tool, held for approval as
    ``ToolCallHeld`` said. The first decision applies; refused with ``unknown`` once it's decided,
    or for a call that isn't held."""

    type: Literal["decide_tool_call"] = "decide_tool_call"
    call: int = Field(ge=1)
    decision: ToolCallAnswer


class Attach(_Message):
    """View the session ``session`` of the workspace ``workspace``: the connection gets its
    ``Snapshot``, then its events from then on, in place of those of the session it viewed. A
    session other than the workspace's open one is a read-only view. A connection's first
    ``Attach`` after ``Hello`` is answered, for a ``Hello`` whose ``since`` it can catch up from
    on the workspace's open session, by that session's events after it in place of the
    ``Snapshot``. Refused with ``unknown`` for a workspace not served or a session there's none
    of."""

    type: Literal["attach"] = "attach"
    workspace: str
    session: str


class ActivateSession(_Message):
    """Make the saved session ``session`` the workspace's open one: its tasks, review state,
    planner conversation and settings replace the open session's, and nothing runs until asked.
    The connection views it, live; the others keep viewing what they viewed, the session left a
    read-only view. Refused with ``busy`` unless the open session is idle."""

    type: Literal["activate_session"] = "activate_session"
    session: str


class NewSession(_Message):
    """Make a new, empty session ``name``d so, or by the time it started if ``name`` is none, the
    open one, as ``ActivateSession`` does a saved one, and refused as it is."""

    type: Literal["new_session"] = "new_session"
    name: str | None = None


class RenameSession(_Message):
    """Name the session ``session_id`` ``name``; refused for an empty name, or a session that's
    unreadable or open in another orbit. A ``Catalog`` follows."""

    type: Literal["rename_session"] = "rename_session"
    session_id: str
    name: str


class DeleteSession(_Message):
    """Delete the saved session ``session_id``; refused for the open session, or one open in
    another orbit. A ``Catalog`` follows."""

    type: Literal["delete_session"] = "delete_session"
    session_id: str


class ResetConversation(_Message):
    """End the conversation of the agent ``agent``, so its next message starts a fresh one, and
    re-read its role from the project's config. Refused while the agent answers."""

    type: Literal["reset_conversation"] = "reset_conversation"
    agent: str = Field(min_length=1)


class History(_Message):
    """Ask for the events of the session ``session`` logged before ``before_seq``: the latest
    ``limit`` of them, at most 500, answered with ``HistoryPage``; with a ``role``, only that
    role's events, ``limit`` counting only those. Refused for a session that isn't this
    workspace's."""

    type: Literal["history"] = "history"
    session: str
    before_seq: int = Field(ge=1)
    limit: int = Field(default=200, ge=1, le=500)
    role: str | None = None


class ShowTask(_Message):
    """Ask for the task ``task`` of the session ``session`` whole, answered to this connection
    alone with ``TaskShown``. Refused with ``unknown`` for a session or task there's none of."""

    type: Literal["show_task"] = "show_task"
    session: str
    task: str


class ResumeStorage(_Message):
    """Retry the writes to the store that halted the session, and lift the halt once they work,
    logging what was parked in the fallback file; refused with ``storage_failed`` while they
    still fail. Does nothing while the session isn't halted."""

    type: Literal["resume_storage"] = "resume_storage"


class TakeOwnership(_Message):
    """Answer ``OwnershipOffered``: with ``take``, this read-only orbit owns the repository from
    now on and runs the work it queued; else it lets the repository go again, stays read-only
    and offers it once more when it's next free. Refused with ``invalid`` when no offer is
    open."""

    type: Literal["take_ownership"] = "take_ownership"
    take: bool


class AddWorkspace(_Message):
    """Serve the workspace at ``path``, or a clone of the repository at ``url``; exactly one is
    given, else it's refused with ``invalid``. A control-plane command: its envelope's
    ``workspace`` is ``null``; a local orbit, which serves its own repository alone, refuses it
    with ``invalid``.

    ``path`` is an absolute path on the server's host to a directory in a git repository, whose
    top level it stands for. It's registered, or found by its
    path, opens its most recently active session and takes its lock, and
    a ``Catalog`` listing it follows. Accepted, changing nothing, for a workspace already served;
    refused with ``invalid`` for a relative path, a file or a directory outside a git
    repository, which nothing is left in, and ``unknown`` for a path there's nothing at.

    ``url`` is an ``https://``, ``ssh://`` or ``file://`` URL, a scp-style ``user@host:path`` or
    an absolute path on the server's host; anything else is refused with ``invalid``, and a URL
    already being cloned with ``busy``. It's accepted at once and cloned in the background into
    the server's clone directory, with ``WorkspaceCloning`` events reporting git's progress; the
    clone is then served as one added by its path is, and a ``Catalog`` listing it follows, or
    a control-plane ``ErrorOccurred`` coded ``git_failed`` gives git's message."""

    type: Literal["add_workspace"] = "add_workspace"
    path: str | None = Field(default=None, min_length=1)
    url: str | None = Field(default=None, min_length=1)


class RemoveWorkspace(_Message):
    """Stop serving the workspace ``workspace``, by its id: its lock is let go, its sessions are
    kept for when it's added again, and a ``Catalog`` without it follows; the connection sending
    it, if attached there, is attached to no workspace again. A control-plane command: its
    envelope's ``workspace`` is ``null``. Refused with ``unknown`` for a workspace not served,
    ``busy`` while it runs work or another connection views one of its sessions, ``invalid`` by
    a local orbit, and the code the store gives, still served, if it can't stop flagging it
    served. With ``purge``, under the same refusals, its records are deleted too: its sessions,
    events, logs, review count, record moves, session locks, fallback files, uploads (its
    ``.orbit/uploads/``, and nothing else of its ``.orbit/``) and registry entry, and, for a
    clone orbit made, its directory; refused too, removing nothing, with ``busy`` while another
    orbit owns its repository, with ``invalid``, listing what would be lost, while that clone
    holds work its remote doesn't, and with the code the failure gives if what it would lose
    can't be found out. If deleting fails once it's removed, it's refused with the
    code the failure gives (``Removed …, but couldn't purge it: …; run orbit db forget … to
    finish.``): it stays removed, so purging it again can't finish, but ``orbit db forget`` on
    the server's machine can."""

    type: Literal["remove_workspace"] = "remove_workspace"
    workspace: str
    purge: bool = False


class Watch(_Message):
    """Receive the optional ``streams`` named from now on, in place of those watched before:
    ``("control_plane",)`` turns the control-plane stream on, ``()`` turns every stream off. A
    control-plane command: its envelope's ``workspace`` is ``null``, and it may come before
    ``Attach``. Refused with ``unknown``, changing nothing, for a stream there's none of."""

    type: Literal["watch"] = "watch"
    streams: tuple[str, ...] = ()


class ListDirectory(_Message):
    """List the directories in the directory at ``path``, an absolute path on the server's host,
    or, if it's ``None``, the server's starting directory: the one holding the served workspace
    added last, if it's there and inside its ``browse_root``, else its ``browse_root`` if set,
    else its account's home. Answered to this connection alone with ``DirectoryListing``, then
    ``CommandAccepted``. A control-plane command: its envelope's ``workspace`` is ``null``, and
    it may come before ``Attach``. Refused with ``unknown`` for a path there's nothing at, and
    ``invalid`` for a relative path, a file, a directory the server can't read, one outside its
    ``browse_root`` (symlinks followed), and by a local orbit."""

    type: Literal["list_directory"] = "list_directory"
    path: str | None = Field(default=None, min_length=1)


class StartBatch(_Message):
    """Start the batch ``spec`` describes, its repository list's entries paths on the server's
    host or URLs. A control-plane command: its envelope's ``workspace`` is ``null``, and it may
    come before ``Attach``; a local orbit refuses it with ``invalid``.

    Refused with ``invalid``, giving the first error's message, for a spec that breaks a batch
    file's rules. Accepted, the batch is kept in state ``running``, each repository ``queued``
    at its first stage but for one in another batch not finished, ``failed`` ``in batch
    <name>``, and ``BatchChanged`` follows; when every repository fails so, the batch is kept
    ``finished`` at once, and ``BatchFinished`` follows that. For a name a batch has already,
    that batch is updated instead: entries it lacks are appended, those the spec lacks dropped
    while still queued, and it takes the spec's ``parallel``, ``hub`` and stages; once a
    repository has passed a stage, stages may only be added at the end, else it's refused with
    ``invalid``. Its ``CommandAccepted`` then counts, in ``batch_update``, the entries
    appended, those dropped, and those kept though the spec lacks them, as they had started."""

    type: Literal["start_batch"] = "start_batch"
    spec: BatchSpec


BatchStopMode = Literal["finish", "now"]


class StopBatch(_Message):
    """Stop the batch ``name``: it's kept in state ``stopped``, no queued repository starts and
    no next stage is sent, and each running repository's auto wake-up is disarmed, so its
    current phase finishes and its planner isn't woken again; with ``mode`` ``now``, the task
    run and any planner turn in those sessions are cancelled too, as ``CancelTurn`` does. A
    control-plane command, as ``StartBatch`` is; a local orbit refuses it with ``invalid``.

    Refused with ``unknown`` for a name no batch has; a batch stopped already is accepted, its
    record unchanged, its running repositories' wake-ups disarmed and, ``now``, their work
    cancelled again. ``BatchChanged`` follows a change."""

    type: Literal["stop_batch"] = "stop_batch"
    name: str = Field(min_length=1)
    mode: BatchStopMode = "finish"


class ResumeBatch(_Message):
    """Resume the batch ``name``: it's ``running`` again, its ``failed`` repositories are
    queued again at their stages, those stuck as their workspace was removed are added again,
    and those stuck as another session was activated reopen their batch session once the open
    session is idle; each running repository's planner is told to carry on, and the line fills
    up to ``parallel``. A control-plane command, as ``StartBatch`` is; a local orbit refuses it
    with ``invalid``.

    Refused with ``unknown`` for a name no batch has; a running batch is accepted, changing
    nothing. ``BatchChanged`` follows a change."""

    type: Literal["resume_batch"] = "resume_batch"
    name: str = Field(min_length=1)


class DeleteBatch(_Message):
    """Delete the batch ``name``: its record goes, every session it ran in is kept, and each
    workspace the batch added stops being served, but for those busy or viewed. A control-plane
    command, as ``StartBatch`` is; a local orbit refuses it with ``invalid``.

    Refused with ``unknown`` for a name no batch has, and with ``busy`` for a running batch:
    ``Stop the batch first.`` ``BatchDeleted`` follows."""

    type: Literal["delete_batch"] = "delete_batch"
    name: str = Field(min_length=1)


class BuildHabitat(_Message):
    """Build and prove the habitat of the workspace ``workspace_id``, as the owner asks: accepted
    once the build starts, its progress then told as ``HabitatProgress`` and ``HabitatChanged``
    to the connections attached to that workspace. A control-plane command: its envelope's
    ``workspace`` is ``null``, and it may come before ``Attach``.

    Refused with ``unknown`` for a workspace not served; with ``not_configured`` when habitats
    aren't enabled on the orbit, or the workspace has no habitat Dockerfile; and with ``busy``
    while a build of it runs, each with the reason ``orbit.protocol.habitats`` words."""

    type: Literal["build_habitat"] = "build_habitat"
    workspace_id: str = Field(min_length=1)


class ConfirmHabitat(_Message):
    """Confirm the habitat proposal that awaits the owner in the workspace ``workspace_id``,
    naming exactly the ``verify`` steps and new ``allowed_hosts`` its ``HabitatChanged.awaiting``
    shows, none for none: accepted once they're the habitat's, its hosts joining the
    habitat's and its steps becoming those that prove it while the repository configures no task
    checks, and the proposal's build started, told as ``BuildHabitat``'s is. A control-plane
    command: its envelope's ``workspace`` is ``null``, and it may come before ``Attach``.

    Refused with ``unknown`` for a workspace not served; and with ``invalid`` when no proposal
    awaits, as when habitats aren't enabled on the orbit, or what it names differs from what
    awaits, each with the reason ``orbit.protocol.habitats`` words."""

    type: Literal["confirm_habitat"] = "confirm_habitat"
    workspace_id: str = Field(min_length=1)
    verify: tuple[HabitatStep, ...] | None = None
    allowed_hosts: tuple[str, ...] | None = None


class ReadMemoryUse(_Message):
    """Ask for the memory each role's turns in the workspace ``workspace_id`` used, answered to
    this connection alone with ``MemoryUse``. A control-plane command: its envelope's
    ``workspace`` is ``null``, and it may come before ``Attach``; it only reads, so a read-only
    orbit answers it too.

    Refused with ``unknown`` for a workspace not served, and with ``invalid`` once its host is
    closing."""

    type: Literal["read_memory_use"] = "read_memory_use"
    workspace_id: str = Field(min_length=1)


class EditContract(_Message):
    """Change the contract of the pair of tasks ``pair_id`` while it's a draft, to its prose,
    ``text``, its ``files`` (relative path to text), the ``services`` its integration check
    starts and the ``steps`` it then runs: accepted once that's a new version of it, told to the
    connections of both of the pair's workspaces as ``ContractChanged`` and ``PairChanged``. A
    control-plane command: its envelope's ``workspace`` is ``null``, and it may come before
    ``Attach``.

    Refused with ``unknown`` for a pair there's none of; and with ``invalid`` once the pair is no
    longer a draft, or for a contract that isn't valid, each with the reason
    ``orbit.protocol.pairs`` words."""

    type: Literal["edit_contract"] = "edit_contract"
    pair_id: str = Field(min_length=1)
    text: str
    files: dict[str, str] = Field(default_factory=dict)
    services: tuple[ContractService, ...] = ()
    steps: tuple[ContractStep, ...] = ()


class ListReports(_Message):
    """Ask for the workspace's saved reports, answered to this connection alone with
    ``ReportsListed``."""

    type: Literal["list_reports"] = "list_reports"


LARGEST_REPORT_ID = 2**63 - 1


class ShowReport(_Message):
    """Ask for the workspace's report ``id``, answered to this connection alone with
    ``ReportShown``. Refused with ``unknown`` for a report there's none of."""

    type: Literal["show_report"] = "show_report"
    id: int = Field(ge=1, le=LARGEST_REPORT_ID)


class DeleteReport(_Message):
    """Delete the workspace's report ``id``; reports are deleted only so, by the user. Refused
    with ``unknown`` for a report there's none of."""

    type: Literal["delete_report"] = "delete_report"
    id: int = Field(ge=1, le=LARGEST_REPORT_ID)


Command = Annotated[
    Hello
    | SendMessage
    | CancelTurn
    | UpdateSettings
    | SetPlannerDepth
    | AddTask
    | EditTask
    | RunTasks
    | ReleaseHold
    | FireTrigger
    | AcceptTask
    | ApproveScenarios
    | RetireScenarios
    | AnswerScenario
    | ShowScenario
    | ShowFinding
    | RemoveTask
    | CancelAgent
    | DecideApproval
    | DecideToolCall
    | Attach
    | ActivateSession
    | NewSession
    | RenameSession
    | DeleteSession
    | ResetConversation
    | History
    | ShowTask
    | ResumeStorage
    | TakeOwnership
    | AddWorkspace
    | RemoveWorkspace
    | Watch
    | ListDirectory
    | StartBatch
    | StopBatch
    | ResumeBatch
    | DeleteBatch
    | BuildHabitat
    | ConfirmHabitat
    | ReadMemoryUse
    | EditContract
    | ListReports
    | ShowReport
    | DeleteReport,
    Field(discriminator="type"),
]


command_adapter: TypeAdapter[Command] = TypeAdapter(Command)
