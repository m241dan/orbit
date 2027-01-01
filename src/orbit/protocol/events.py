from collections.abc import Sequence
from typing import TYPE_CHECKING, Annotated, Any, Literal, Self

from pydantic import (
    AwareDatetime,
    Field,
    ModelWrapValidatorHandler,
    PrivateAttr,
    TypeAdapter,
    ValidationInfo,
    field_serializer,
    field_validator,
    model_validator,
)

from orbit.protocol.batches import BatchSummary, BatchUpdate
from orbit.protocol.commands import ApprovalDecision
from orbit.protocol.models import (
    DEFAULT_PLANNER_DEPTH,
    TOOL_ACCESS_OF_LEVEL,
    Activity,
    AttachedFile,
    Effort,
    HabitatAwaiting,
    HabitatPhase,
    HabitatSource,
    HabitatState,
    MergeHold,
    MergeResult,
    PairState,
    PeerMessageKind,
    PlannerDepth,
    SessionRef,
    SessionState,
    SessionSummary,
    Settings,
    StepState,
    TaskState,
    ToolAccess,
    Usage,
    UsageLimit,
    WorkspaceLevel,
    _Message,
    agreeing_tool_access,
    drop_unknown_types_on_wire,
    message_types,
    oldest_seq_if_dropped,
)
from orbit.protocol.names import (
    DEFAULT_RUNTIME,
    HANDLED,
    PLANNER,
    WORK_LANE,
    AutoOutcome,
    BackgroundSetState,
    BusyLane,
    Disposition,
    PauseReason,
    ProofKindName,
    ScenarioApprovalName,
    ScenarioApprover,
    ScenarioAuthor,
    ScenarioStatusName,
    ScenarioVerdictName,
    UnrecordedReasonName,
)
from orbit.protocol.scenarios import ScenarioRunResultName, ScenarioStepKind

if TYPE_CHECKING:
    from orbit.protocol.envelope import EventEnvelope

TurnEndReason = Literal["completed", "cancelled", "max_steps", "error"]


class SettingsChanged(_Message):
    """The current settings of the conversational role ``role``, the planner unless given, sent
    after every change to them, with the ``model_choices`` they may choose from, its runtime's
    aliases, and the id each resolves to, ``model_ids``, by alias."""

    type: Literal["settings_changed"] = "settings_changed"
    settings: Settings
    model_choices: tuple[str, ...] = ()
    role: str = PLANNER
    model_ids: dict[str, str] = Field(default_factory=dict)


class PlannerDepthChanged(_Message):
    """The depth the session picks for the planner, ``depth``, none for its role's, sent after
    every change to it and after the planner's conversation is reset, with the depth it asks at,
    ``in_effect``: the one picked, else its role's, else ``behaviour``; and the depth it would ask
    at with none picked, ``default``: its role's, else ``behaviour``, as an older peer's reads."""

    type: Literal["planner_depth_changed"] = "planner_depth_changed"
    depth: PlannerDepth | None = None
    in_effect: PlannerDepth
    default: PlannerDepth = DEFAULT_PLANNER_DEPTH


class AgentContainer(_Message):
    """The container an agent's turn runs in while habitats are on: ``container_id``, started
    from the image ``digest``."""

    container_id: str
    digest: str


class TurnStarted(_Message):
    """Turn ``turn_id`` started, of agent ``agent_id``, if it's an agent's, in the
    ``container`` it runs in, if it runs in one."""

    type: Literal["turn_started"] = "turn_started"
    turn_id: str
    agent_id: str | None = None
    container: AgentContainer | None = None


class AssistantMessage(_Message):
    type: Literal["assistant_message"] = "assistant_message"
    turn_id: str
    agent_id: str | None = None
    text: str


class ReasoningMessage(_Message):
    """The agent's reasoning during the turn ``turn_id``, ``text``: kept in the session log and
    sent to telemetry, but not shown."""

    type: Literal["reasoning_message"] = "reasoning_message"
    turn_id: str
    agent_id: str | None = None
    text: str


class ToolCallStarted(_Message):
    """The agent started its call ``call_id`` to the tool ``name``, as its runtime names it, with
    ``arguments``; ``orbit_tool`` is Orbit's own name for the tool, such as ``complete_task``,
    when it's one of Orbit's, and ``None`` for any other."""

    type: Literal["tool_call_started"] = "tool_call_started"
    turn_id: str
    agent_id: str | None = None
    call_id: str
    name: str
    arguments: dict[str, Any]
    orbit_tool: str | None = None


class ToolCallFinished(_Message):
    type: Literal["tool_call_finished"] = "tool_call_finished"
    turn_id: str
    agent_id: str | None = None
    call_id: str
    output: str
    is_error: bool = False


class TurnFinished(_Message):
    """The turn ended for ``reason``; ``usage`` says what it cost, when the runner knows."""

    type: Literal["turn_finished"] = "turn_finished"
    turn_id: str
    agent_id: str | None = None
    reason: TurnEndReason
    usage: Usage | None = None


class BusyChanged(_Message):
    """Whether ``lane`` has work in progress; new work for that lane is rejected while busy."""

    type: Literal["busy_changed"] = "busy_changed"
    busy: bool
    lane: BusyLane = WORK_LANE


class TasksChanged(_Message):
    """Deprecated in version 7: nothing sends it now, as :class:`TaskListChanged` carries only
    what changed, and it stays through version 8 and goes in version 9, so a log holding one still
    reads and a version 7 app can still be sent one.

    The whole task list, sent after every change to which tasks it holds or their order, and
    after a change to several of its tasks at once."""

    type: Literal["tasks_changed"] = "tasks_changed"
    tasks: tuple[TaskState, ...]


class TaskListChanged(_Message):
    """What changed in the task list, sent after every change to which tasks it holds or their
    order, and after a change to several of its tasks at once: ``changed`` the tasks added or
    changed, as they are now, ``removed`` the ids of those taken off, and ``order`` every task's
    id in run order. The list it applies to becomes ``order``'s tasks, each the one in
    ``changed`` with its id or else the one it held."""

    type: Literal["task_list_changed"] = "task_list_changed"
    changed: tuple[TaskState, ...] = ()
    removed: tuple[str, ...] = ()
    order: tuple[str, ...]


class TaskChanged(_Message):
    """One ``task`` of the task list as it is now, sent after a change to it alone, such as to its
    status, prompt, attempt or usage; it takes the place of the task with its id, and the rest of
    the list stays as it is."""

    type: Literal["task_changed"] = "task_changed"
    task: TaskState


class TaskStarted(_Message):
    """Task ``task_id`` begins; its turn's events follow."""

    type: Literal["task_started"] = "task_started"
    task_id: str


class VerificationChanged(_Message):
    """The verification steps and their progress, sent on connect and after every change.

    Not sent when no steps are configured. ``title`` names what the steps are checking when
    it isn't the current task, such as a named set; the panel shows it as a heading.
    ``output`` is the failing step's output, trimmed, when they're a named set's and its run
    failed; empty otherwise.
    """

    type: Literal["verification_changed"] = "verification_changed"
    steps: tuple[StepState, ...]
    title: str = ""
    output: str = ""


class VerificationStarted(_Message):
    """Step ``step`` (an index into the steps) begins checking task ``task_id``."""

    type: Literal["verification_started"] = "verification_started"
    task_id: str
    step: int


SkipReason = Literal["tools_off", "no_changes", "unchanged", "no_steps", "no_matching_steps"]


class VerificationSkipped(_Message):
    """Task ``task_id`` completed but has nothing to verify, so no step runs."""

    type: Literal["verification_skipped"] = "verification_skipped"
    task_id: str
    reason: SkipReason


VerificationResult = Literal["passed", "failed", "reused"]


class VerificationFinished(_Message):
    """Step ``step`` (an index into the steps) finished checking task ``task_id`` with
    ``result``. An older peer's finish, or one a session logged before ``result``, says
    ``passed`` instead, with a ``run`` of ``reused`` for a reused step, and reads as the result
    those meant."""

    type: Literal["verification_finished"] = "verification_finished"
    task_id: str
    step: int
    result: VerificationResult

    @model_validator(mode="before")
    @classmethod
    def _read_older_finish(cls, data: Any) -> Any:
        return _translate_older_finish(data)


def _translate_older_finish(data: Any) -> Any:
    if not isinstance(data, dict) or "result" in data or not isinstance(data.get("passed"), bool):
        return data
    rest = {name: value for name, value in data.items() if name not in ("passed", "run")}
    return rest | {"result": _choose_older_result(data["passed"], data.get("run"))}


def _choose_older_result(passed: bool, run: object) -> VerificationResult:
    if run == "reused":
        return "reused"
    return "passed" if passed else "failed"


class ErrorOccurred(_Message):
    """An error with no command behind it, of the kind ``code`` names (one of the error codes,
    such as :data:`AGENT_FAILED`, or a refusal code where it fits), and ``message`` says what;
    ``url`` names the repository whose clone failed, if that's the error."""

    type: Literal["error_occurred"] = "error_occurred"
    turn_id: str | None = None
    agent_id: str | None = None
    code: str
    message: str
    url: str | None = None


class CommandAccepted(_Message):
    """Command ``command_id`` was accepted, with the ``disposition`` that says what came of it:
    handled, the events its handling published coming before, or queued to run once this orbit
    owns the repository; an older peer says nothing of it, handled. For a ``StartBatch`` that
    updated the batch of its name, ``batch_update`` counts what the update did; none for one
    that started a new batch, any other command, and an older peer."""

    type: Literal["command_accepted"] = "command_accepted"
    command_id: str
    disposition: Disposition = HANDLED
    batch_update: BatchUpdate | None = None


class Welcome(_Message):
    """``Hello`` ``command_id`` was received, in place of its ``CommandAccepted``: the backend,
    orbit ``server_version``, publishes its events from here on."""

    type: Literal["welcome"] = "welcome"
    command_id: str
    server_version: str


class CommandRefused(_Message):
    """Command ``command_id`` was refused, for the reason ``code`` names (one of the refusal
    codes, such as :data:`UNKNOWN`), and ``message`` says why; it changed nothing, unless the
    code is :data:`INTERNAL`, which means orbit failed partway through handling it, so it may
    have changed something."""

    type: Literal["command_refused"] = "command_refused"
    command_id: str
    code: str
    message: str


class TaskMerged(_Message):
    """Task ``task_id``'s work was committed as ``commit``, and this came of merging it;
    ``detail`` says why when it wasn't merged."""

    type: Literal["task_merged"] = "task_merged"
    task_id: str
    result: MergeResult
    detail: str = ""
    commit: str = ""


class ReviewStatus(_Message):
    """Whether review is paused, and how many review batches are still open; sent on changes."""

    type: Literal["review_status"] = "review_status"
    paused: bool
    open_batches: int


class Notice(_Message):
    """Something worth the user's attention that isn't an error."""

    type: Literal["notice"] = "notice"
    message: str


AgentExitReason = Literal["finished", "crashed", "killed"]


class AgentStarted(_Message):
    """Agent ``agent_id`` was started in the ``role`` to work on task ``task_id``, showing under
    the ``tab`` of the trigger that queued its task, if it has one."""

    type: Literal["agent_started"] = "agent_started"
    agent_id: str
    role: str
    task_id: str
    tab: str | None = None


class AgentRequest(_Message):
    """Agent ``agent_id`` called one of orbit's tools; an ``AgentReply`` with the same
    ``request_id`` follows."""

    type: Literal["agent_request"] = "agent_request"
    agent_id: str
    request_id: str
    tool: str
    arguments: dict[str, Any]


class AgentReply(_Message):
    """Orbit's answer to request ``request_id``."""

    type: Literal["agent_reply"] = "agent_reply"
    agent_id: str
    request_id: str
    text: str
    is_error: bool = False


class ProgressNoted(_Message):
    """A short status note an agent reported while working on task ``task_id``."""

    type: Literal["progress_noted"] = "progress_noted"
    agent_id: str
    task_id: str
    note: str


class TaskGaveUp(_Message):
    """The agent working on task ``task_id`` reported it can't do it, and why."""

    type: Literal["task_gave_up"] = "task_gave_up"
    agent_id: str
    task_id: str
    reason: str


class AgentExited(_Message):
    """Agent ``agent_id``'s process ended."""

    type: Literal["agent_exited"] = "agent_exited"
    agent_id: str
    reason: AgentExitReason


UsageStatus = Literal["ok", "rate_limited", "unavailable"]


class UsageChanged(_Message):
    """The usage limits of the subscription to the runtime ``runtime``, such as ``claude``,
    sent after every fetch.

    Unless the ``status`` is ``ok``, ``limits`` are the last good ones; ``detail`` says why
    usage is unavailable, and ``retry_at`` when a rate-limited fetch is tried again.
    """

    type: Literal["usage_changed"] = "usage_changed"
    limits: tuple[UsageLimit, ...] = ()
    status: UsageStatus = "ok"
    detail: str = ""
    retry_at: AwareDatetime | None = None
    runtime: str = DEFAULT_RUNTIME


class MessageSent(_Message):
    """The user's message ``text`` to the agent ``agent``, with the files ``attachments`` as
    stored, sent as command ``command_id``, was accepted; the agent's turn on it follows."""

    type: Literal["message_sent"] = "message_sent"
    command_id: str
    agent: str
    text: str
    attachments: tuple[AttachedFile, ...] = Field(default=(), exclude_if=lambda files: not files)


class ConversationReset(_Message):
    """The conversation of the agent ``agent`` ended at the user's ``ResetConversation``; its
    next message starts a fresh one."""

    type: Literal["conversation_reset"] = "conversation_reset"
    agent: str


class AutoEnded(_Message):
    """The planner's auto depth ended its goal with ``outcome``, after ``phases`` phases, as the
    planner's ``summary`` says, empty when auto stopped, and why it stopped, ``reason``, when the
    outcome carries one; sent to the connections viewing the session."""

    type: Literal["auto_ended"] = "auto_ended"
    outcome: AutoOutcome
    phases: int = Field(ge=0)
    summary: str
    reason: str | None = Field(default=None, exclude_if=lambda reason: reason is None)


class ConsultationAsked(_Message):
    """The conversational role ``asker`` asked the role ``consultant`` consultation
    ``consultation``, whose message's first line is ``title``; it's ``position`` in the
    consultant's line, 1 once it runs next or runs. Published again as its position changes."""

    type: Literal["consultation_asked"] = "consultation_asked"
    consultation: int
    asker: str
    consultant: str
    title: str
    position: int = Field(ge=1)


class ConsultationAnswered(_Message):
    """The role ``consultant`` answered consultation ``consultation`` from the role ``asker``,
    titled ``title``, with ``reply``, its turn's last message, which goes to the asker as a
    message; ``interrupted`` says why, for one that didn't run to its end."""

    type: Literal["consultation_answered"] = "consultation_answered"
    consultation: int
    asker: str
    consultant: str
    title: str
    reply: str
    interrupted: str | None = None


class ApprovalRequested(_Message):
    """The conversational role ``asker`` asked the role ``consultant`` consultation
    ``consultation``, whose message's first line is ``title``, past its hourly limit, having
    asked ``asked`` in the past hour: it's held until the user answers with ``DecideApproval``,
    or expires, denied, after an hour with no frontend connected."""

    type: Literal["approval_requested"] = "approval_requested"
    consultation: int
    asker: str
    consultant: str
    title: str
    asked: int = Field(ge=0)


class ApprovalDecided(_Message):
    """Consultation ``consultation``, held for approval, was settled with ``decision``: by a
    ``DecideApproval``, or ``deny`` as it expired or the session holding it was left (it's
    answered as interrupted as that session opens again); a frontend still asking about it
    stops."""

    type: Literal["approval_decided"] = "approval_decided"
    consultation: int
    decision: ApprovalDecision


ToolCallDecision = Literal["allowed", "declined", "expired", "withdrawn"]


class ToolCallHeld(_Message):
    """Agent ``agent_id``, in the role ``role``, called the tool ``tool``, by orbit's name for it,
    of the MCP server ``server``, with ``arguments``: the server's ``approve`` holds the call
    until the user answers with ``DecideToolCall``, or it expires, declined, after an hour with no
    frontend connected. ``call`` numbers it in the session, from 1."""

    type: Literal["tool_call_held"] = "tool_call_held"
    call: int = Field(ge=1)
    agent_id: str
    role: str
    server: str
    tool: str
    arguments: dict[str, Any]


class ToolCallDecided(_Message):
    """The agent's call ``call``, held for approval, was settled with ``decision``; a frontend
    still asking about it stops."""

    type: Literal["tool_call_decided"] = "tool_call_decided"
    call: int = Field(ge=1)
    decision: ToolCallDecision


class OpenRequest(_Message):
    """A call ``request_id`` to orbit's ``tool`` that an agent made and orbit hasn't answered."""

    request_id: str
    tool: str


class RunningAgent(_Message):
    """Agent ``agent_id``, running in the ``role`` on task ``task_id``, with its
    ``open_requests``, oldest first, what its finished turns cost so far (``spent``), the
    ``tab`` it shows under, as its ``AgentStarted`` has it, the ``container`` its turn runs
    in, while one does, the ``note`` of its last ``ProgressNoted``, if it sent one, and when its
    ``AgentStarted`` was published (``started_at``)."""

    agent_id: str
    role: str
    task_id: str
    open_requests: tuple[OpenRequest, ...] = ()
    spent: Usage = Field(default_factory=Usage)
    tab: str | None = None
    container: AgentContainer | None = None
    note: str | None = None
    started_at: AwareDatetime | None = None


class HabitatChanged(_Message):
    """The habitat of the workspace ``workspace_id``, the container image its agents' work is to
    run in, as its record now stands: its ``state``, where its Dockerfile came from
    (``source``), the Dockerfile, ``dockerfile_path``, if one was found, its build stage,
    ``target``, by default the last, the ``digest`` of the slice runs use, once built, when it
    was last proven (``proven_at``), why it last failed (``failure``), and the proposal that
    ``awaiting`` the owner's ``ConfirmHabitat``, if one does; sent to the connections attached
    to that workspace whenever its record changes, or a proposal starts or stops waiting."""

    type: Literal["habitat_changed"] = "habitat_changed"
    workspace_id: str
    state: HabitatState
    source: HabitatSource
    dockerfile_path: str | None = None
    target: str | None = None
    digest: str | None = None
    proven_at: AwareDatetime | None = None
    failure: str | None = None
    awaiting: HabitatAwaiting | None = None


class HabitatProgress(_Message):
    """A ``line`` of output from the ``phase`` of the build of the workspace ``workspace_id``'s
    habitat under way, at most one each 500 ms, a phase's last line always sent; sent to the
    connections attached to that workspace."""

    type: Literal["habitat_progress"] = "habitat_progress"
    workspace_id: str
    phase: HabitatPhase
    line: str


class RoleMemoryUse(_Message):
    """The memory the turns of ``role`` used, as ``MemoryUse`` lists it: how many ``turns``, the
    median of their highest ``anon``, ``typical_mb``, the highest of all, ``highest_mb``, the
    memory its latest turn held, ``held_mb``, ``null`` for no limit, and how many were killed for
    memory, ``kills``, in whole megabytes."""

    role: str
    turns: int = Field(ge=1)
    typical_mb: int = Field(ge=0)
    highest_mb: int = Field(ge=0)
    held_mb: int | None = Field(default=None, ge=0)
    kills: int = Field(ge=0)


class MemoryUse(_Message):
    """The memory each role's turns in the workspace ``workspace_id`` used, of its newest turns
    the store keeps, one ``roles`` row per role sorted by role, none when no turn is kept; which
    ``ReadMemoryUse`` asked for. A control-plane event, sent to the connection that asked alone
    and never logged."""

    type: Literal["memory_use"] = "memory_use"
    workspace_id: str
    roles: tuple[RoleMemoryUse, ...] = ()


class PairChanged(_Message):
    """The pair ``pair_id``, two tasks in two workspaces that land together, as it now stands:
    its ``state``, the task ``provider_task`` in the workspace ``provider_workspace``, which
    lands first, and the task ``consumer_task`` in ``consumer_workspace``, the version of its
    contract, ``contract_version``, and the peer messages and contract changes it has used;
    sent to the connections of both workspaces, and logged in both sessions."""

    type: Literal["pair_changed"] = "pair_changed"
    pair_id: str
    state: PairState
    provider_task: str
    provider_workspace: str
    consumer_task: str
    consumer_workspace: str
    contract_version: int = Field(default=1, ge=1)
    messages_used: int = Field(default=0, ge=0)
    revisions_used: int = Field(default=0, ge=0)


class ContractChanged(_Message):
    """The contract of the pair ``pair_id`` reached its ``version``, the ``diff`` from the one
    before as a unified diff of its text and each file it changed; sent to the connections of
    both of the pair's workspaces, and logged in both sessions."""

    type: Literal["contract_changed"] = "contract_changed"
    pair_id: str
    version: int = Field(ge=1)
    diff: str = ""


class PeerMessageSent(_Message):
    """The message ``id`` of the pair ``pair_id``, from the task ``from_task`` in the workspace
    ``from_workspace`` to ``to_task`` in ``to_workspace``: ``mail`` to the other side, or a
    ``contract_request`` to the planner that owns the pair, saying ``text``; sent to the
    connections of both workspaces, and logged in both sessions."""

    type: Literal["peer_message_sent"] = "peer_message_sent"
    id: str
    pair_id: str
    from_task: str
    from_workspace: str
    to_task: str
    to_workspace: str
    kind: PeerMessageKind
    text: str


class UnrecordedRunsState(_Message):
    """How many of a scenario's runs in a row gave no result, ``count``, the time the first of
    them was heard, ``since``, and the last one's ``reason``: ``unconfirmed``, ``changed``,
    ``unsaved``, ``killed``, ``unprepared``, ``unstarted`` or ``unsent``."""

    count: int = Field(ge=1)
    since: AwareDatetime
    reason: UnrecordedReasonName


class ScenarioVerdictState(_Message):
    """The arbiter's latest verdict acted on for a scenario, ``kind``: ``code``, ``scenario`` or
    ``unclear``, in its ``words``, which were checked not to repeat the scenario's files or
    output."""

    kind: ScenarioVerdictName
    words: str


class ScenarioChanged(_Message):
    """The hidden scenario ``scenario_id`` of the session as it now stands: its one-line
    ``title``, its Given/When/Then ``sentence``, its ``author``, its ``approval``, its
    ``status``, the tasks it ``needs`` and the arbiter's ``question`` waiting for the owner's
    answer, if one is; ``written`` says whether its test is saved, ``unrecorded`` how many of
    its runs in a row gave no result, none since its last result, and ``blocked_by`` names a
    task it needs that ended without landing, if one did; ``without`` says in one line what
    goes wrong if its behaviour doesn't hold, and ``adds`` names in one line the rule it adds to
    the owner's design, if it adds one; none of these five from an older orbit, nor ``without``
    for a scenario proposed before it was kept. ``verdict`` is the arbiter's latest verdict
    acted on and ``stopped`` why Orbit stopped working on it, each none since it last passed or
    was edited, ``stopped`` also once a new task for it is queued; ``fix_attempts`` counts the
    fixes it has taken of the ``fix_limit`` it may, and ``write_attempts`` the writes of its
    ``write_limit``; none of these six from an older orbit. ``approved_by`` says who approved
    it, the owner or standing permission, none while it's a draft, for one approved before this
    was kept or from an older orbit. Its files and command are never sent. Sent to the
    connections of its workspace, and logged in its session."""

    type: Literal["scenario_changed"] = "scenario_changed"
    scenario_id: int = Field(ge=1)
    title: str
    sentence: str
    author: ScenarioAuthor
    approval: ScenarioApprovalName
    status: ScenarioStatusName
    needs: tuple[str, ...]
    question: str | None = None
    written: bool | None = None
    unrecorded: UnrecordedRunsState | None = None
    blocked_by: str | None = None
    without: str | None = None
    adds: str | None = None
    verdict: ScenarioVerdictState | None = None
    stopped: str | None = None
    fix_attempts: int | None = Field(default=None, ge=0)
    fix_limit: int | None = Field(default=None, ge=0)
    write_attempts: int | None = Field(default=None, ge=0)
    write_limit: int | None = Field(default=None, ge=0)
    approved_by: ScenarioApprover | None = None


class ScenarioStepState(_Message):
    """A step of a hidden scenario's history, as ``ScenarioShown`` has it: when it was taken,
    ``at``, its ``kind``, the task behind it, ``task_id``, if any, its ``words``, never the
    test's files, seed or output, how many runs in a row it stands for, ``count``, and, for a
    run, its ``result``: ``passed``, ``failed`` or ``unrecorded``."""

    at: AwareDatetime
    kind: ScenarioStepKind
    task_id: str | None = None
    words: str | None = None
    count: int = Field(default=1, ge=1)
    result: ScenarioRunResultName | None = None


class HiddenTest(_Message):
    """A hidden scenario's test as the store keeps it: its ``files``, by their paths inside the
    hidden folder, the ``command`` that runs them, and the trimmed output of its last step that
    failed or couldn't start, ``last_output``, none once it passes; never the seed that step was
    given."""

    files: dict[str, str] = Field(default_factory=dict)
    command: tuple[str, ...] = ()
    last_output: str | None = None


class ScenarioShown(_Message):
    """The hidden scenario ``scenario_id`` that ``ShowScenario`` asked for: the ``interface``
    its test drives, its ``history``, newest first, and, when the test was asked for, its
    ``test``, none otherwise; sent to the connection that asked alone and never logged."""

    type: Literal["scenario_shown"] = "scenario_shown"
    scenario_id: int = Field(ge=1)
    interface: str
    history: tuple[ScenarioStepState, ...] = ()
    test: HiddenTest | None = None


class FindingProofState(_Message):
    """The newest proof of a finding as the store keeps it: its ``kind``, ``test`` or ``rule``,
    its ``files``, by their paths from the project's top level, the ``command`` that runs it, the
    ``output`` it failed with, its ``state`` (``confirmed``, ``landed`` or ``retired``) and its
    ``path``, its place in the spec folder: the folder its files share, or its one file; never its
    hidden variant's files."""

    kind: ProofKindName
    files: dict[str, str] = Field(default_factory=dict)
    command: tuple[str, ...] = ()
    output: str = ""
    state: str
    path: str


class FindingShown(_Message):
    """Finding ``finding`` of lens review task ``task_id`` that ``ShowFinding`` asked for: its
    ``body``, its proof's ``note``, none before proving decided it, the newest ``proof`` of it, none
    when it has none, and whether that proof has a hidden variant, ``hidden_variant``, whose files
    are never sent; sent to the connection that asked alone and never logged."""

    type: Literal["finding_shown"] = "finding_shown"
    task_id: str
    finding: str
    body: str = ""
    note: str | None = None
    proof: FindingProofState | None = None
    hidden_variant: bool = False


class Snapshot(_Message):
    """The session a connection views as it stands, sent in answer to ``Attach`` and after every
    switch; its envelope's ``seq`` is the point it's current to.

    It holds the ``session``'s summary, its ``settings`` (the planner's), each conversational role's
    settings by role (``role_settings``, the planner's among them) and the planner's
    ``model_choices``, with the id each resolves to (``model_ids``, by alias), whether each lane
    is ``busy``, its ``tasks``, the verification ``steps``, the ``steps_title`` they show
    under and the ``steps_output`` of a named set's failed run, as ``VerificationChanged`` has
    them, the ``review`` status (none when reviews are off), the ``agents`` running, the
    consultations held for ``approvals``, the agents' calls to MCP tools held for approval
    (``tool_calls``), the ``transcript``: the session's last logged events, at most 500, oldest
    first, in the envelopes they were sent in, with ``transcript_unread`` saying why it holds
    none when they couldn't be read (empty when they were), and, while the session is halted
    because storage failed, ``storage_halt``: why, and how to resume; ``read_only`` says another
    orbit owns the repository, so the work this one is asked to run waits, and
    ``ownership_offered`` that the repository is offered, as ``OwnershipOffered`` said, until the
    offer is settled. ``active`` says whether the session is the workspace's open one, which runs
    work; one that isn't is a read-only view, from its saved record and its last logged events.
    ``open_session`` names the workspace's open session, and ``viewers`` counts the connections
    viewing this one. ``role_spent`` is what the session spent by role, and ``caused_spent`` what
    each role caused its consultants to spend, by asker then consultant. ``merge_holds`` are the
    named sets holding merges into the user's branch, and ``waiting_to_merge`` the ids of the
    tasks whose verified work waits in the coder's tree for them to lift, in the order it lands.
    ``planner_depth`` is the depth the session picks for the planner, none for its role's, and
    ``planner_depth_in_effect`` the depth it asks at, as ``PlannerDepthChanged`` has them.
    ``habitat`` is the attached workspace's habitat, as ``HabitatChanged`` has it, none while it
    has no record. ``pairs`` are the pairs of tasks with a side in the attached workspace, each
    as ``PairChanged`` has it, and ``scenarios`` the session's hidden scenarios, oldest first,
    each as ``ScenarioChanged`` has it.
    """

    type: Literal["snapshot"] = "snapshot"
    session: SessionSummary
    settings: Settings
    model_choices: tuple[str, ...]
    model_ids: dict[str, str] = Field(default_factory=dict)
    busy: dict[BusyLane, bool]
    role_settings: dict[str, Settings] = Field(default_factory=dict)
    tasks: tuple[TaskState, ...]
    steps: tuple[StepState, ...]
    steps_title: str = ""
    steps_output: str = ""
    review: ReviewStatus | None
    agents: tuple[RunningAgent, ...]
    approvals: tuple[ApprovalRequested, ...] = ()
    tool_calls: tuple[ToolCallHeld, ...] = ()
    transcript: tuple[EventEnvelope, ...] = ()
    storage_halt: str | None = None
    read_only: bool = False
    ownership_offered: bool = False
    active: bool = True
    open_session: SessionRef | None = None
    viewers: int = Field(default=0, ge=0)
    role_spent: dict[str, Usage] = Field(default_factory=dict)
    caused_spent: dict[str, dict[str, Usage]] = Field(default_factory=dict)
    merge_holds: tuple[MergeHold, ...] = ()
    waiting_to_merge: tuple[str, ...] = ()
    planner_depth: PlannerDepth | None = None
    planner_depth_in_effect: PlannerDepth = DEFAULT_PLANNER_DEPTH
    planner_depth_default: PlannerDepth = DEFAULT_PLANNER_DEPTH
    transcript_unread: str = ""
    habitat: HabitatChanged | None = None
    pairs: tuple[PairChanged, ...] = ()
    scenarios: tuple[ScenarioChanged, ...] = ()
    _dropped_oldest: int | None = PrivateAttr(default=None)

    @field_validator("transcript", mode="before")
    @classmethod
    def _drop_unknown_events_on_wire(cls, transcript: Any, info: ValidationInfo) -> Any:
        return drop_unknown_types_on_wire(transcript, EVENT_TYPES, info)

    @model_validator(mode="wrap")
    @classmethod
    def _remember_dropped_on_wire(
        cls, data: Any, handler: ModelWrapValidatorHandler[Self], info: ValidationInfo
    ) -> Self:
        snapshot = handler(data)
        if isinstance(data, dict):
            snapshot._dropped_oldest = oldest_seq_if_dropped(
                data.get("transcript"), EVENT_TYPES, info
            )
        return snapshot

    @property
    def oldest_seq(self) -> int | None:
        """The ``seq`` of the oldest event held as sent, counting those dropped in decoding as of
        types this orbit doesn't know; none when it held none."""
        return _oldest_seq(self._dropped_oldest, self.transcript)


class TaskShown(_Message):
    """The ``task`` of the session ``session`` that ``ShowTask`` asked for, whole; sent to the
    connection that asked alone and never logged."""

    type: Literal["task_shown"] = "task_shown"
    session: str
    task: TaskState


class HistoryPage(_Message):
    """The events of the session ``session`` that ``History`` asked for, oldest first, in the
    envelopes they were sent in, only the ``role``'s when it asked for one's; ``more`` says
    whether older ones remain, and ``trimmed`` whether older ones were removed from the log.
    ``tasks`` are those the events start, whole, as the session's list has them now."""

    type: Literal["history_page"] = "history_page"
    session: str
    events: tuple[EventEnvelope, ...]
    more: bool
    trimmed: bool = False
    tasks: tuple[TaskState, ...] = ()
    role: str | None = None
    _dropped_oldest: int | None = PrivateAttr(default=None)

    @field_validator("events", mode="before")
    @classmethod
    def _drop_unknown_events_on_wire(cls, events: Any, info: ValidationInfo) -> Any:
        return drop_unknown_types_on_wire(events, EVENT_TYPES, info)

    @model_validator(mode="wrap")
    @classmethod
    def _remember_dropped_on_wire(
        cls, data: Any, handler: ModelWrapValidatorHandler[Self], info: ValidationInfo
    ) -> Self:
        page = handler(data)
        if isinstance(data, dict):
            page._dropped_oldest = oldest_seq_if_dropped(data.get("events"), EVENT_TYPES, info)
        return page

    @property
    def oldest_seq(self) -> int | None:
        """The ``seq`` of the oldest event held as sent, counting those dropped in decoding as of
        types this orbit doesn't know; none when it held none."""
        return _oldest_seq(self._dropped_oldest, self.events)


def _oldest_seq(dropped_oldest: int | None, envelopes: tuple[EventEnvelope, ...]) -> int | None:
    if dropped_oldest is not None:
        return dropped_oldest
    return envelopes[0].seq if envelopes else None


class LogGap(_Message):
    """The session's events ``first_seq`` to ``last_seq`` were lost: a write to the store failed
    and they reached neither the log nor a fallback file."""

    type: Literal["log_gap"] = "log_gap"
    first_seq: int
    last_seq: int


class OwnershipOffered(_Message):
    """The repository this read-only orbit waits on is free, and this orbit holds it until the
    user answers with ``TakeOwnership``; sent once for each time it's found free."""

    type: Literal["ownership_offered"] = "ownership_offered"


class OwnershipTaken(_Message):
    """This orbit owns the repository now, so it's no longer read-only and runs its work; the
    offer is settled."""

    type: Literal["ownership_taken"] = "ownership_taken"


class OwnershipDeclined(_Message):
    """The offer of the repository was declined, so this orbit stays read-only and lets the
    repository go; the offer is settled."""

    type: Literal["ownership_declined"] = "ownership_declined"


class SessionStateChanged(_Message):
    """Session ``session`` is now ``active`` (the workspace's open session) or not, in
    ``state``, with ``viewers`` connections viewing it, ``activity`` in progress in it, and,
    while its run waits to start again by itself, starting again at ``paused_until``, stopped
    for ``paused_for`` on the runtime ``paused_runtime``, or waiting for the habitat to gain
    ``paused_needs``, and what it spent by role
    (``role_spent``) and what each role caused its consultants to spend, by asker then consultant
    (``caused_spent``), as its turns end, or none for a session that isn't open, and the named
    sets holding merges (``merge_holds``) with the ids of the tasks whose work waits for them to
    lift (``waiting_to_merge``), empty for a session that isn't open; sent to every connection
    whenever one of them changes, and never logged."""

    type: Literal["session_state_changed"] = "session_state_changed"
    session: str
    active: bool
    state: SessionState
    viewers: int = Field(ge=0)
    activity: tuple[Activity, ...] = ()
    paused_until: AwareDatetime | None = None
    paused_for: PauseReason | None = None
    paused_runtime: str | None = None
    paused_needs: tuple[str, ...] = ()
    role_spent: dict[str, Usage] | None = None
    caused_spent: dict[str, dict[str, Usage]] | None = None
    merge_holds: tuple[MergeHold, ...] = ()
    waiting_to_merge: tuple[str, ...] = ()


def with_state(summary: SessionSummary, changed: SessionStateChanged) -> SessionSummary:
    if changed.session != summary.id:
        return summary
    update = {
        "active": changed.active,
        "state": changed.state,
        "viewers": changed.viewers,
        "activity": changed.activity,
        "paused_until": changed.paused_until,
        "paused_for": changed.paused_for,
        "paused_runtime": changed.paused_runtime,
        "paused_needs": changed.paused_needs,
    }
    return summary.model_copy(update=update)


class WorkspaceCloning(_Message):
    """The repository at ``url``, which ``AddWorkspace`` asked to serve, is being cloned, as
    ``name``, the name its directory is given: git is at ``phase``, such as ``Receiving
    objects``, ``percent`` of the way through it if git says. The last, once the clone is
    served, gives the ``workspace`` it's served as. A control-plane event, sent to every
    connection and never logged."""

    type: Literal["workspace_cloning"] = "workspace_cloning"
    url: str
    name: str | None = None
    phase: str
    percent: int | None = None
    workspace: str | None = None


class AgentEntry(_Message):
    """An agent role ``name``, shown as ``label``; ``conversational`` if the user can message
    it. It runs in ``lane``, and its ``model``, ``workspace_level``, ``web`` and ``effort`` are
    the defaults of a task in it, as ``Settings`` hold them, with the ``tool_access`` older
    peers know them by. It's ``personal`` if the user's own config defines it, rather than orbit
    or the project. Its agents run on ``runtime``, such as ``claude``; ``usage_known`` is false
    when that runtime doesn't report what their turns cost, so their usage is unknown. Its
    ``skills`` are those the role gives its agents, by name, in order."""

    name: str
    label: str
    conversational: bool
    lane: str = WORK_LANE
    model: str | None = None
    tool_access: ToolAccess = "restricted"
    effort: Effort | None = None
    personal: bool = False
    runtime: str = DEFAULT_RUNTIME
    usage_known: bool = True
    workspace_level: WorkspaceLevel = "read"
    web: bool = True
    skills: tuple[str, ...] = ()

    @model_validator(mode="before")
    @classmethod
    def _agree_on_tool_access(cls, data: Any) -> Any:
        return agreeing_tool_access(data)

    @field_serializer("tool_access")
    def _tool_access_of_level(self, _: ToolAccess) -> ToolAccess:
        return TOOL_ACCESS_OF_LEVEL[self.workspace_level]


class BackgroundSetEntry(_Message):
    """A background set ``name`` of a workspace, switched ``on`` or ``off`` in its config, in
    ``state`` now, one of the ``BACKGROUND_*`` states, and running until ``asked_until`` when a
    run was asked for it."""

    name: str
    switch: Literal["on", "off"]
    state: BackgroundSetState
    asked_until: AwareDatetime | None = None


class WorkspaceEntry(_Message):
    """Workspace ``id``, shown as ``label``, at ``path`` on the backend's host, if it has one,
    whether it's ``read_only``, as another orbit owns its repository, whether it's ``managed``,
    a clone orbit made at ``path``, which purging it deletes, its ``sessions`` as the list of
    sessions shows them, the ``agents`` of its enabled roles, with their lanes and defaults,
    and its ``mapped_skills``, those its project's ``[[skills]]`` entries use, in order, each
    once, and its ``background_sets``, in the order its config lists them."""

    id: str
    label: str
    path: str | None = None
    read_only: bool = False
    managed: bool = False
    sessions: tuple[SessionSummary, ...]
    agents: tuple[AgentEntry, ...] = ()
    mapped_skills: tuple[str, ...] = ()
    background_sets: tuple[BackgroundSetEntry, ...] = ()


def find_workspace(
    workspaces: Sequence[WorkspaceEntry], workspace_id: str | None
) -> WorkspaceEntry | None:
    return next((entry for entry in workspaces if entry.id == workspace_id), None)


def find_session_named(entry: WorkspaceEntry, name: str) -> SessionSummary | None:
    return next((session for session in entry.sessions if session.name == name), None)


class TriggerEntry(_Message):
    """A trigger ``name``, shown as ``label``; ``manual`` if the user fires it, the ``tab`` its
    agents share, if any, and the ``roles`` of the tasks it queues."""

    name: str
    label: str
    manual: bool
    tab: str | None = None
    roles: tuple[str, ...] = ()


class BackgroundSettings(_Message):
    """The server's background tests: whether they're ``enabled``, and how many run at once,
    ``max_at_once``, 0 for any number."""

    enabled: bool
    max_at_once: int = Field(ge=0)


class Catalog(_Message):
    """What exists: the ``workspaces`` served and their sessions, the ``agents``' roles, the
    ``triggers``, the ``lanes``, the ``batches`` the server keeps and its ``background`` tests'
    settings, none from a server that runs none; sent after ``Welcome`` and, to the connections
    attached, whenever the sessions change or a workspace's background sets do."""

    type: Literal["catalog"] = "catalog"
    workspaces: tuple[WorkspaceEntry, ...]
    agents: tuple[AgentEntry, ...]
    triggers: tuple[TriggerEntry, ...]
    lanes: tuple[str, ...]
    batches: tuple[BatchSummary, ...] = ()
    background: BackgroundSettings | None = None


class BatchChanged(_Message):
    """The batch ``batch``, as the server now keeps it, started anew or changed; one in place
    of the batch of its name, where that one is listed, or after them all if there's none. A
    control-plane event, sent to every connection welcomed and never logged."""

    type: Literal["batch_changed"] = "batch_changed"
    batch: BatchSummary


class BatchDeleted(_Message):
    """The batch ``name`` is no longer kept; the others stay in their order. A control-plane
    event, sent to every connection welcomed and never logged."""

    type: Literal["batch_deleted"] = "batch_deleted"
    name: str


class BatchFinished(_Message):
    """The batch ``name`` became ``finished``, with ``done``, ``stuck`` and ``failed``
    repositories; sent once each time it does, so a batch that runs again and finishes again
    is told again. A control-plane event, sent to every connection welcomed and never logged."""

    type: Literal["batch_finished"] = "batch_finished"
    name: str
    done: int = Field(ge=0)
    stuck: int = Field(ge=0)
    failed: int = Field(ge=0)


class AgentRef(_Message):
    """Agent ``agent_id``, running in the ``role`` on task ``task_id``, in the session
    ``session`` of the workspace ``workspace``."""

    workspace: str
    session: str
    agent_id: str
    role: str
    task_id: str


class AgentsChanged(_Message):
    """Every agent running in any workspace served, oldest first; sent whole to the connections
    watching the control-plane stream as they start watching and whenever an agent starts or
    exits. A control-plane event, never logged."""

    type: Literal["agents_changed"] = "agents_changed"
    agents: tuple[AgentRef, ...]


class UsageTotal(_Message):
    """What turns cost ``today``, since midnight in the server's local time, and over the
    ``lifetime``; only their tokens of each kind and cost are counted."""

    today: Usage
    lifetime: Usage


class WorkspaceUsage(UsageTotal):
    """What the turns of the workspace ``workspace`` cost, today and over its lifetime."""

    workspace: str


class UsageTotals(_Message):
    """What turns cost in each workspace that recorded any, by its id, and in ``total``; sent to
    the connections watching the control-plane stream as they start watching and after each
    turn finishes. A control-plane event, never logged."""

    type: Literal["usage_totals"] = "usage_totals"
    workspaces: tuple[WorkspaceUsage, ...]
    total: UsageTotal


class DirectoryEntry(_Message):
    """A directory ``name``d in a ``DirectoryListing``: whether it ``is_repository``, holding
    ``.git``, the id of the ``workspace`` served there, if any, whether it's ``hidden``, its name
    starting with ``.``, and, for a symlink, its ``target`` as the link gives it."""

    name: str
    is_repository: bool
    workspace: str | None = None
    hidden: bool
    target: str | None = None


class DirectoryListing(_Message):
    """The directories in the directory at ``path`` on the server's host, which ``ListDirectory``
    asked for, repositories first, then by name, at most 2,000 of them: ``truncated`` if there
    are more, ``total`` counting them all. ``parent`` is the directory above it, ``None`` at the
    filesystem's root or the server's ``browse_root``. A control-plane event, sent to the
    connection that asked alone and never logged."""

    type: Literal["directory_listing"] = "directory_listing"
    path: str
    parent: str | None = None
    entries: tuple[DirectoryEntry, ...]
    truncated: bool = False
    total: int = Field(ge=0)


class ReportSummary(_Message):
    """A report saved in the workspace, as ``ReportsListed`` lists it: its ``id``, numbered in
    the workspace from 1, its ``title``, the role it's by (``author``) and when it was saved
    (``time``)."""

    id: int = Field(ge=1)
    title: str
    author: str
    time: AwareDatetime


class ReportsListed(_Message):
    """The workspace's saved reports, newest first, which ``ListReports`` asked for; sent to the
    connection that asked alone and never logged."""

    type: Literal["reports_listed"] = "reports_listed"
    reports: tuple[ReportSummary, ...]


class ReportShown(_Message):
    """The report ``id`` that ``ShowReport`` asked for: its ``title``, its Markdown ``body``,
    the role it's by (``author``) and when it was saved (``time``); sent to the connection that
    asked alone and never logged."""

    type: Literal["report_shown"] = "report_shown"
    id: int = Field(ge=1)
    title: str
    body: str
    author: str
    time: AwareDatetime


Event = Annotated[
    SettingsChanged
    | PlannerDepthChanged
    | TurnStarted
    | AssistantMessage
    | ReasoningMessage
    | ToolCallStarted
    | ToolCallFinished
    | TurnFinished
    | BusyChanged
    | TasksChanged
    | TaskListChanged
    | TaskChanged
    | TaskStarted
    | VerificationChanged
    | VerificationStarted
    | VerificationSkipped
    | VerificationFinished
    | ErrorOccurred
    | AgentStarted
    | AgentRequest
    | AgentReply
    | ProgressNoted
    | TaskGaveUp
    | AgentExited
    | TaskMerged
    | Notice
    | ReviewStatus
    | UsageChanged
    | MessageSent
    | ConversationReset
    | AutoEnded
    | ConsultationAsked
    | ConsultationAnswered
    | ApprovalRequested
    | ApprovalDecided
    | ToolCallHeld
    | ToolCallDecided
    | LogGap
    | OwnershipOffered
    | OwnershipTaken
    | OwnershipDeclined
    | SessionStateChanged
    | HabitatChanged
    | HabitatProgress
    | PairChanged
    | ContractChanged
    | PeerMessageSent
    | ScenarioChanged
    | ScenarioShown
    | FindingShown
    | Snapshot
    | HistoryPage
    | TaskShown
    | Catalog
    | WorkspaceCloning
    | BatchChanged
    | BatchDeleted
    | BatchFinished
    | AgentsChanged
    | UsageTotals
    | DirectoryListing
    | ReportsListed
    | ReportShown
    | MemoryUse
    | Welcome
    | CommandAccepted
    | CommandRefused,
    Field(discriminator="type"),
]


event_adapter: TypeAdapter[Event] = TypeAdapter(Event)

EVENT_TYPES = message_types(Event)

HiddenEvent = ReasoningMessage

HIDDEN_EVENTS: tuple[type[HiddenEvent], ...] = (ReasoningMessage,)

HIDDEN_EVENT_TYPES: frozenset[str] = frozenset(
    kind.model_fields["type"].default for kind in HIDDEN_EVENTS
)

UNREPLAYED_EVENT_TYPES: frozenset[str] = HIDDEN_EVENT_TYPES | {
    kind.model_fields["type"].default
    for kind in (TasksChanged, TaskListChanged, TaskChanged, VerificationChanged, BusyChanged)
}
"""The types a transcript and a page of history leave out: the hidden ones, and the changes of
state a Snapshot already holds the outcome of."""
