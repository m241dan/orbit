/**
 * Generated from schema/protocol.schema.json by web/scripts/protocol.mjs; do not edit.
 * Regenerate with `npm --prefix web run protocol`.
 */

/** The protocol version these types describe. */
export const PROTOCOL_VERSION = 7;

export interface ProtocolMessages {
  AcceptTask?: AcceptTask;
  ActivateSession?: ActivateSession;
  Activity?: Activity;
  AddTask?: AddTask;
  AddWorkspace?: AddWorkspace;
  AgentContainer?: AgentContainer;
  AgentEntry?: AgentEntry;
  AgentExited?: AgentExited;
  AgentRef?: AgentRef;
  AgentReply?: AgentReply;
  AgentRequest?: AgentRequest;
  AgentStarted?: AgentStarted;
  AgentsChanged?: AgentsChanged;
  AnswerScenario?: AnswerScenario;
  ApprovalDecided?: ApprovalDecided;
  ApprovalRequested?: ApprovalRequested;
  ApproveScenarios?: ApproveScenarios;
  AssistantMessage?: AssistantMessage;
  Attach?: Attach;
  AttachedFile?: AttachedFile;
  Attachment?: Attachment;
  AutoEnded?: AutoEnded;
  BackgroundSetEntry?: BackgroundSetEntry;
  BackgroundSettings?: BackgroundSettings;
  BatchChanged?: BatchChanged;
  BatchDeleted?: BatchDeleted;
  BatchFinished?: BatchFinished;
  BatchSpec?: BatchSpec;
  BatchSummary?: BatchSummary;
  BatchUpdate?: BatchUpdate;
  BuildHabitat?: BuildHabitat;
  BusyChanged?: BusyChanged;
  CancelAgent?: CancelAgent;
  CancelTurn?: CancelTurn;
  Catalog?: Catalog;
  CommandAccepted?: CommandAccepted;
  CommandEnvelope?: CommandEnvelope;
  CommandRefused?: CommandRefused;
  ConfirmHabitat?: ConfirmHabitat;
  ConsultationAnswered?: ConsultationAnswered;
  ConsultationAsked?: ConsultationAsked;
  ContractChanged?: ContractChanged;
  ContractService?: ContractService;
  ContractStep?: ContractStep;
  ConversationReset?: ConversationReset;
  DecideApproval?: DecideApproval;
  DecideToolCall?: DecideToolCall;
  DeleteBatch?: DeleteBatch;
  DeleteReport?: DeleteReport;
  DeleteSession?: DeleteSession;
  DirectoryEntry?: DirectoryEntry;
  DirectoryListing?: DirectoryListing;
  EditContract?: EditContract;
  EditTask?: EditTask;
  ErrorOccurred?: ErrorOccurred;
  EventEnvelope?: EventEnvelope;
  FindingProofState?: FindingProofState;
  FindingShown?: FindingShown;
  FindingState?: FindingState;
  FireTrigger?: FireTrigger;
  HabitatAwaiting?: HabitatAwaiting;
  HabitatChanged?: HabitatChanged;
  HabitatProgress?: HabitatProgress;
  HabitatStep?: HabitatStep;
  HandoffCounts?: HandoffCounts;
  Hello?: Hello;
  HiddenTest?: HiddenTest;
  History?: History;
  HistoryPage?: HistoryPage;
  ListDirectory?: ListDirectory;
  ListReports?: ListReports;
  LogGap?: LogGap;
  MemoryUse?: MemoryUse;
  MergeHold?: MergeHold;
  MessageSent?: MessageSent;
  NewSession?: NewSession;
  Notice?: Notice;
  OpenRequest?: OpenRequest;
  OwnershipDeclined?: OwnershipDeclined;
  OwnershipOffered?: OwnershipOffered;
  OwnershipTaken?: OwnershipTaken;
  PairChanged?: PairChanged;
  PeerMessageSent?: PeerMessageSent;
  PlannerDepthChanged?: PlannerDepthChanged;
  ProgressNoted?: ProgressNoted;
  ProvedFinding?: ProvedFinding;
  ReadMemoryUse?: ReadMemoryUse;
  ReasoningMessage?: ReasoningMessage;
  ReleaseHold?: ReleaseHold;
  RemoveTask?: RemoveTask;
  RemoveWorkspace?: RemoveWorkspace;
  RenameSession?: RenameSession;
  RepoProgress?: RepoProgress;
  ReportShown?: ReportShown;
  ReportSummary?: ReportSummary;
  ReportsListed?: ReportsListed;
  ResetConversation?: ResetConversation;
  ResumeBatch?: ResumeBatch;
  ResumeStorage?: ResumeStorage;
  RetireScenarios?: RetireScenarios;
  ReviewStatus?: ReviewStatus;
  RoleMemoryUse?: RoleMemoryUse;
  RunTasks?: RunTasks;
  RunningAgent?: RunningAgent;
  ScenarioChanged?: ScenarioChanged;
  ScenarioShown?: ScenarioShown;
  ScenarioStepState?: ScenarioStepState;
  ScenarioVerdictState?: ScenarioVerdictState;
  SendMessage?: SendMessage;
  SessionRef?: SessionRef;
  SessionStateChanged?: SessionStateChanged;
  SessionSummary?: SessionSummary;
  SetPlannerDepth?: SetPlannerDepth;
  Settings?: Settings;
  SettingsChanged?: SettingsChanged;
  ShowFinding?: ShowFinding;
  ShowReport?: ShowReport;
  ShowScenario?: ShowScenario;
  ShowTask?: ShowTask;
  Snapshot?: Snapshot;
  StageSpec?: StageSpec;
  StartBatch?: StartBatch;
  StepState?: StepState;
  StopBatch?: StopBatch;
  TakeOwnership?: TakeOwnership;
  TaskChanged?: TaskChanged;
  TaskGaveUp?: TaskGaveUp;
  TaskListChanged?: TaskListChanged;
  TaskMerged?: TaskMerged;
  TaskShown?: TaskShown;
  TaskSpec?: TaskSpec;
  TaskStarted?: TaskStarted;
  TaskState?: TaskState;
  TasksChanged?: TasksChanged;
  ToolCallDecided?: ToolCallDecided;
  ToolCallFinished?: ToolCallFinished;
  ToolCallHeld?: ToolCallHeld;
  ToolCallStarted?: ToolCallStarted;
  TriggerEntry?: TriggerEntry;
  TurnFinished?: TurnFinished;
  TurnStarted?: TurnStarted;
  UnrecordedRunsState?: UnrecordedRunsState;
  UpdateSettings?: UpdateSettings;
  Usage?: Usage;
  UsageChanged?: UsageChanged;
  UsageLimit?: UsageLimit;
  UsageTotal?: UsageTotal;
  UsageTotals?: UsageTotals;
  VerificationChanged?: VerificationChanged;
  VerificationFinished?: VerificationFinished;
  VerificationSkipped?: VerificationSkipped;
  VerificationStarted?: VerificationStarted;
  Watch?: Watch;
  Welcome?: Welcome;
  WorkspaceCloning?: WorkspaceCloning;
  WorkspaceEntry?: WorkspaceEntry;
  WorkspaceUsage?: WorkspaceUsage;
}
/**
 * Make draft task ``task_id`` (one the planner proposed) a real task, to be run.
 */
export interface AcceptTask {
  task_id: string;
  type: "accept_task";
}
/**
 * Make the saved session ``session`` the workspace's open one: its tasks, review state,
 * planner conversation and settings replace the open session's, and nothing runs until asked.
 * The connection views it, live; the others keep viewing what they viewed, the session left a
 * read-only view. Refused with ``busy`` unless the open session is idle.
 */
export interface ActivateSession {
  session: string;
  type: "activate_session";
}
/**
 * Something in progress in a session, of ``kind``; ``task_id`` is the task a task run runs,
 * the task whose checks are ``waiting_for_checks`` (the task verified, or the task of the agent
 * whose ``run_check`` waits), told once per waiting task, or the task whose work a review
 * reviews, and none otherwise, such as for a super review;
 * ``position`` is where a task run ``waiting_for_coder`` or ``waiting_for_checks`` waits in
 * line, 1 next, and ``busy`` how many coders, or check runs, run meanwhile, taking the slots it
 * waits for; both are none otherwise. A run ``waiting_for_memory``, the task's agent or its
 * checks, or a check run no task asked for without a ``task_id``, waits while ``free_bytes``
 * bytes of memory are free and it needs ``needed_bytes``; both are none otherwise. ``work``
 * names what waits for memory when it's neither an agent's turn nor checks, such as
 * ``command`` for an agent's ``run_command``, an open set a newer peer may extend, and is none
 * otherwise. ``pod_places``, ``[habitats] local_pods``, says the run waits for one of those
 * places for a Forge pod rather than for memory, and is none for a wait for memory.
 */
export interface Activity {
  busy?: number | null;
  free_bytes?: number | null;
  kind:
    | "task_run"
    | "waiting_for_coder"
    | "waiting_for_checks"
    | "waiting_for_memory"
    | "review"
    | "planner";
  needed_bytes?: number | null;
  pod_places?: number | null;
  position?: number | null;
  task_id?: string | null;
  work?: string | null;
}
/**
 * Append ``task`` to the backend's task list.
 */
export interface AddTask {
  task: TaskSpec;
  type: "add_task";
}
/**
 * One queued prompt, run in its own fresh context with its own settings.
 *
 * ``role`` names the kind of agent that takes it, such as ``coder`` or ``reviewer``.
 * ``skills`` are the skills its agent gets after its role's and before the project's mapped
 * ones, by name; each skill is given once, where first named.
 */
export interface TaskSpec {
  prompt: string;
  role?: string;
  settings?: Settings;
  skills?: string[];
}
/**
 * Per-session agent configuration. ``model=None`` means the backend's default, and
 * ``effort=None`` the CLI's. The agent works in its workspace at ``workspace_level``, with
 * web access if ``web``; ``tool_access`` says as much to older peers, and agrees with them
 * (see :func:`agreeing_tool_access`).
 */
export interface Settings {
  effort?: ("low" | "medium" | "high" | "xhigh" | "max") | null;
  model?: string | null;
  tool_access?: "off" | "restricted" | "full";
  web?: boolean;
  workspace_level?: "none" | "read" | "write" | "shell";
}
/**
 * Serve the workspace at ``path``, or a clone of the repository at ``url``; exactly one is
 * given, else it's refused with ``invalid``. A control-plane command: its envelope's
 * ``workspace`` is ``null``; a local orbit, which serves its own repository alone, refuses it
 * with ``invalid``.
 *
 * ``path`` is an absolute path on the server's host to a directory in a git repository, whose
 * top level it stands for. It's registered, or found by its
 * path, opens its most recently active session and takes its lock, and
 * a ``Catalog`` listing it follows. Accepted, changing nothing, for a workspace already served;
 * refused with ``invalid`` for a relative path, a file or a directory outside a git
 * repository, which nothing is left in, and ``unknown`` for a path there's nothing at.
 *
 * ``url`` is an ``https://``, ``ssh://`` or ``file://`` URL, a scp-style ``user@host:path`` or
 * an absolute path on the server's host; anything else is refused with ``invalid``, and a URL
 * already being cloned with ``busy``. It's accepted at once and cloned in the background into
 * the server's clone directory, with ``WorkspaceCloning`` events reporting git's progress; the
 * clone is then served as one added by its path is, and a ``Catalog`` listing it follows, or
 * a control-plane ``ErrorOccurred`` coded ``git_failed`` gives git's message.
 */
export interface AddWorkspace {
  path?: string | null;
  type: "add_workspace";
  url?: string | null;
}
/**
 * The container an agent's turn runs in while habitats are on: ``container_id``, started
 * from the image ``digest``.
 */
export interface AgentContainer {
  container_id: string;
  digest: string;
}
/**
 * An agent role ``name``, shown as ``label``; ``conversational`` if the user can message
 * it. It runs in ``lane``, and its ``model``, ``workspace_level``, ``web`` and ``effort`` are
 * the defaults of a task in it, as ``Settings`` hold them, with the ``tool_access`` older
 * peers know them by. It's ``personal`` if the user's own config defines it, rather than orbit
 * or the project. Its agents run on ``runtime``, such as ``claude``; ``usage_known`` is false
 * when that runtime doesn't report what their turns cost, so their usage is unknown. Its
 * ``skills`` are those the role gives its agents, by name, in order.
 */
export interface AgentEntry {
  conversational: boolean;
  effort?: ("low" | "medium" | "high" | "xhigh" | "max") | null;
  label: string;
  lane?: string;
  model?: string | null;
  name: string;
  personal?: boolean;
  runtime?: string;
  skills?: string[];
  tool_access?: "off" | "restricted" | "full";
  usage_known?: boolean;
  web?: boolean;
  workspace_level?: "none" | "read" | "write" | "shell";
}
/**
 * Agent ``agent_id``'s process ended.
 */
export interface AgentExited {
  agent_id: string;
  reason: "finished" | "crashed" | "killed";
  type: "agent_exited";
}
/**
 * Agent ``agent_id``, running in the ``role`` on task ``task_id``, in the session
 * ``session`` of the workspace ``workspace``.
 */
export interface AgentRef {
  agent_id: string;
  role: string;
  session: string;
  task_id: string;
  workspace: string;
}
/**
 * Orbit's answer to request ``request_id``.
 */
export interface AgentReply {
  agent_id: string;
  is_error?: boolean;
  request_id: string;
  text: string;
  type: "agent_reply";
}
/**
 * Agent ``agent_id`` called one of orbit's tools; an ``AgentReply`` with the same
 * ``request_id`` follows.
 */
export interface AgentRequest {
  agent_id: string;
  arguments: {
    [k: string]: unknown;
  };
  request_id: string;
  tool: string;
  type: "agent_request";
}
/**
 * Agent ``agent_id`` was started in the ``role`` to work on task ``task_id``, showing under
 * the ``tab`` of the trigger that queued its task, if it has one.
 */
export interface AgentStarted {
  agent_id: string;
  role: string;
  tab?: string | null;
  task_id: string;
  type: "agent_started";
}
/**
 * Every agent running in any workspace served, oldest first; sent whole to the connections
 * watching the control-plane stream as they start watching and whenever an agent starts or
 * exits. A control-plane event, never logged.
 */
export interface AgentsChanged {
  agents: AgentRef[];
  type: "agents_changed";
}
/**
 * Answer the arbiter's question on the open session's hidden scenario ``scenario_id``, so
 * an arbiter judges it again with the ``answer``. Refused, changing nothing, when it isn't one
 * of the session's scenarios, is retired or has no question waiting.
 */
export interface AnswerScenario {
  answer: string;
  scenario_id: number;
  type: "answer_scenario";
}
/**
 * Consultation ``consultation``, held for approval, was settled with ``decision``: by a
 * ``DecideApproval``, or ``deny`` as it expired or the session holding it was left (it's
 * answered as interrupted as that session opens again); a frontend still asking about it
 * stops.
 */
export interface ApprovalDecided {
  consultation: number;
  decision: "allow" | "allow_hour" | "deny";
  type: "approval_decided";
}
/**
 * The conversational role ``asker`` asked the role ``consultant`` consultation
 * ``consultation``, whose message's first line is ``title``, past its hourly limit, having
 * asked ``asked`` in the past hour: it's held until the user answers with ``DecideApproval``,
 * or expires, denied, after an hour with no frontend connected.
 */
export interface ApprovalRequested {
  asked: number;
  asker: string;
  consultant: string;
  consultation: number;
  title: string;
  type: "approval_requested";
}
/**
 * Approve the one-line titles of the open session's hidden scenarios ``scenario_ids``, so
 * they count; ``standing`` says they're approved under the owner's standing permission rather
 * than by the owner. One already approved is left as it is. Refused, changing nothing, when
 * any id isn't one of the session's scenarios or is retired.
 */
export interface ApproveScenarios {
  /**
   * @minItems 1
   */
  scenario_ids: [number, ...number[]];
  standing?: boolean;
  type: "approve_scenarios";
}
export interface AssistantMessage {
  agent_id?: string | null;
  text: string;
  turn_id: string;
  type: "assistant_message";
}
/**
 * View the session ``session`` of the workspace ``workspace``: the connection gets its
 * ``Snapshot``, then its events from then on, in place of those of the session it viewed. A
 * session other than the workspace's open one is a read-only view. A connection's first
 * ``Attach`` after ``Hello`` is answered, for a ``Hello`` whose ``since`` it can catch up from
 * on the workspace's open session, by that session's events after it in place of the
 * ``Snapshot``. Refused with ``unknown`` for a workspace not served or a session there's none
 * of.
 */
export interface Attach {
  session: string;
  type: "attach";
  workspace: string;
}
/**
 * A file a message carried, as stored: its ``name``, its ``media_type`` and its ``size`` in
 * bytes, never its content.
 */
export interface AttachedFile {
  media_type: string;
  name: string;
  size: number;
}
/**
 * A file sent with a message: its ``name``, its ``media_type`` as the frontend reports it,
 * and its ``content`` in base64. ``orbit.protocol.attachments`` says which files may be sent.
 */
export interface Attachment {
  content: string;
  media_type: string;
  name: string;
}
/**
 * The planner's auto depth ended its goal with ``outcome``, after ``phases`` phases, as the
 * planner's ``summary`` says, empty when auto stopped, and why it stopped, ``reason``, when the
 * outcome carries one; sent to the connections viewing the session.
 */
export interface AutoEnded {
  outcome: string;
  phases: number;
  reason?: string | null;
  summary: string;
  type: "auto_ended";
}
/**
 * A background set ``name`` of a workspace, switched ``on`` or ``off`` in its config, in
 * ``state`` now, one of the ``BACKGROUND_*`` states, and running until ``asked_until`` when a
 * run was asked for it.
 */
export interface BackgroundSetEntry {
  asked_until?: string | null;
  name: string;
  state: string;
  switch: "on" | "off";
}
/**
 * The server's background tests: whether they're ``enabled``, and how many run at once,
 * ``max_at_once``, 0 for any number.
 */
export interface BackgroundSettings {
  enabled: boolean;
  max_at_once: number;
}
/**
 * The batch ``batch``, as the server now keeps it, started anew or changed; one in place
 * of the batch of its name, where that one is listed, or after them all if there's none. A
 * control-plane event, sent to every connection welcomed and never logged.
 */
export interface BatchChanged {
  batch: BatchSummary;
  type: "batch_changed";
}
/**
 * A batch the server keeps: its ``name``, the ``spec`` it was started with, its ``state``,
 * how far it has got in each of its ``repos``, in the order the spec lists them, how its
 * ``handoffs`` to its hub stand, the ``handoff_queue`` of those still to be added to the hub's
 * batch session, each its prompt, in order, and the ``handoff_tasks``, by id, added there and
 * not yet landed or failed.
 */
export interface BatchSummary {
  handoff_queue?: string[];
  handoff_tasks?: string[];
  handoffs?: HandoffCounts;
  name: string;
  repos: RepoProgress[];
  spec: BatchSpec;
  state: "running" | "stopped" | "finished";
}
/**
 * The counts of a batch's handoffs to its hub: ``queued``, waiting to be added to the hub's
 * batch session, and of those added, ``landed`` and ``failed``, which gave up, failed
 * verification, failed or didn't land.
 */
export interface HandoffCounts {
  failed?: number;
  landed?: number;
  queued?: number;
}
/**
 * The progress of a batch in one repository: its ``repo`` entry, the ``workspace_id`` it's
 * served as once it is, the index of the ``stage`` it's at, from 0, its ``state`` and the
 * ``reason`` for it, if any, the ``phase`` of the stage's run, and whether the batch's own
 * ``AddWorkspace`` served the workspace (``added``), so deleting the batch stops serving it.
 */
export interface RepoProgress {
  added?: boolean;
  phase: number;
  reason: string;
  repo: string;
  stage: number;
  state: "queued" | "waiting" | "cloning" | "running" | "stuck" | "done" | "failed";
  workspace_id: string | null;
}
/**
 * A batch as its file says it: its ``name``, the entries of its repository list (absolute
 * paths on the server's host or URLs), how many repositories run at once (``parallel``), the
 * hub's absolute path if any, and its ordered ``stages``.
 */
export interface BatchSpec {
  hub?: string | null;
  name: string;
  parallel?: number;
  repos?: string[];
  stages?: StageSpec[];
}
/**
 * One stage of a batch: its ``title``, the ``goal`` each repository's planner is given, the
 * ``done`` that says when it's met, and the optional ``handoff`` text for the hub, which may
 * use ``{repo}``, ``{path}`` and ``{summary}``.
 */
export interface StageSpec {
  done?: string;
  goal: string;
  handoff?: string | null;
  title: string;
}
/**
 * The batch ``name`` is no longer kept; the others stay in their order. A control-plane
 * event, sent to every connection welcomed and never logged.
 */
export interface BatchDeleted {
  name: string;
  type: "batch_deleted";
}
/**
 * The batch ``name`` became ``finished``, with ``done``, ``stuck`` and ``failed``
 * repositories; sent once each time it does, so a batch that runs again and finishes again
 * is told again. A control-plane event, sent to every connection welcomed and never logged.
 */
export interface BatchFinished {
  done: number;
  failed: number;
  name: string;
  stuck: number;
  type: "batch_finished";
}
/**
 * The changes starting a batch kept already made to it: ``added`` repositories appended,
 * ``dropped`` ones dropped, and ``kept`` ones kept though the new list no longer names them,
 * as they had started.
 */
export interface BatchUpdate {
  added: number;
  dropped: number;
  kept: number;
}
/**
 * Build and prove the habitat of the workspace ``workspace_id``, as the owner asks: accepted
 * once the build starts, its progress then told as ``HabitatProgress`` and ``HabitatChanged``
 * to the connections attached to that workspace. A control-plane command: its envelope's
 * ``workspace`` is ``null``, and it may come before ``Attach``.
 *
 * Refused with ``unknown`` for a workspace not served; with ``not_configured`` when habitats
 * aren't enabled on the orbit, or the workspace has no habitat Dockerfile; and with ``busy``
 * while a build of it runs, each with the reason ``orbit.protocol.habitats`` words.
 */
export interface BuildHabitat {
  type: "build_habitat";
  workspace_id: string;
}
/**
 * Whether ``lane`` has work in progress; new work for that lane is rejected while busy.
 */
export interface BusyChanged {
  busy: boolean;
  lane?: string;
  type: "busy_changed";
}
/**
 * Stop agent ``agent_id``'s work: a review on its own, or the run (or planner turn) it's in.
 */
export interface CancelAgent {
  agent_id: string;
  type: "cancel_agent";
}
/**
 * Stop the work in ``lane``: the planner's turn, the task run, or the task running in a lane
 * that starts by itself.
 */
export interface CancelTurn {
  lane?: string;
  type: "cancel_turn";
}
/**
 * What exists: the ``workspaces`` served and their sessions, the ``agents``' roles, the
 * ``triggers``, the ``lanes``, the ``batches`` the server keeps and its ``background`` tests'
 * settings, none from a server that runs none; sent after ``Welcome`` and, to the connections
 * attached, whenever the sessions change or a workspace's background sets do.
 */
export interface Catalog {
  agents: AgentEntry[];
  background?: BackgroundSettings | null;
  batches?: BatchSummary[];
  lanes: string[];
  triggers: TriggerEntry[];
  type: "catalog";
  workspaces: WorkspaceEntry[];
}
/**
 * A trigger ``name``, shown as ``label``; ``manual`` if the user fires it, the ``tab`` its
 * agents share, if any, and the ``roles`` of the tasks it queues.
 */
export interface TriggerEntry {
  label: string;
  manual: boolean;
  name: string;
  roles?: string[];
  tab?: string | null;
}
/**
 * Workspace ``id``, shown as ``label``, at ``path`` on the backend's host, if it has one,
 * whether it's ``read_only``, as another orbit owns its repository, whether it's ``managed``,
 * a clone orbit made at ``path``, which purging it deletes, its ``sessions`` as the list of
 * sessions shows them, the ``agents`` of its enabled roles, with their lanes and defaults,
 * and its ``mapped_skills``, those its project's ``[[skills]]`` entries use, in order, each
 * once, and its ``background_sets``, in the order its config lists them.
 */
export interface WorkspaceEntry {
  agents?: AgentEntry[];
  background_sets?: BackgroundSetEntry[];
  id: string;
  label: string;
  managed?: boolean;
  mapped_skills?: string[];
  path?: string | null;
  read_only?: boolean;
  sessions: SessionSummary[];
}
/**
 * A saved session as the list of sessions shows it: how many of its tasks stand at each
 * status in ``counts``, and what they cost together in ``usage``. ``current`` marks the
 * session open here, ``locked`` one open in another orbit, and ``unreadable`` says why a
 * session can't be opened, if it can't. In a ``Catalog``, ``active`` marks the workspace's
 * open session, ``state`` says whether it's running, ``viewers`` counts the connections
 * viewing it, ``activity`` says what's in progress in it, and, while its run waits to start
 * again by itself, ``paused_until`` says when it does, ``paused_for`` why and
 * ``paused_runtime`` on which runtime; while it waits for the habitat, ``paused_needs`` says
 * what the habitat is to gain, with no time to start again.
 */
export interface SessionSummary {
  active?: boolean;
  activity?: Activity[];
  counts?: {
    [k: string]: number;
  };
  current?: boolean;
  id: string;
  last_active?: string | null;
  locked?: boolean;
  name: string;
  paused_for?: string | null;
  paused_needs?: string[];
  paused_runtime?: string | null;
  paused_until?: string | null;
  state?: "running" | "idle";
  unreadable?: string | null;
  usage?: Usage;
  viewers?: number;
}
/**
 * What turns cost: tokens of each kind, dollars, credits, model round trips and time taken.
 *
 * A runtime that charges in credits, as Kiro does, reports them apart from dollars, rather than
 * at a rate. Usages add up, so a task's total is the sum of its turns'.
 */
export interface Usage {
  cache_creation_input_tokens?: number;
  cache_read_input_tokens?: number;
  cost_usd?: number;
  credits?: number;
  duration_ms?: number;
  input_tokens?: number;
  output_tokens?: number;
  turns?: number;
}
/**
 * Command ``command_id`` was accepted, with the ``disposition`` that says what came of it:
 * handled, the events its handling published coming before, or queued to run once this orbit
 * owns the repository; an older peer says nothing of it, handled. For a ``StartBatch`` that
 * updated the batch of its name, ``batch_update`` counts what the update did; none for one
 * that started a new batch, any other command, and an older peer.
 */
export interface CommandAccepted {
  batch_update?: BatchUpdate | null;
  command_id: string;
  disposition?: string;
  type: "command_accepted";
}
/**
 * A command, ``payload``, with the ``command_id`` its sender chose for it, and the
 * ``workspace`` and ``session`` it's for: ``None`` means the one the connection is attached
 * to and the session it views.
 */
export interface CommandEnvelope {
  command_id: string;
  payload:
    | Hello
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
    | DeleteReport;
  session?: string | null;
  traceparent?: string | null;
  tracestate?: string | null;
  workspace?: string | null;
}
/**
 * Open the stream as ``client``, speaking ``protocol_version`` of the protocol; it must
 * come before any other command. Answered with ``Welcome``, then a ``Catalog``, or refused;
 * it attaches the connection to no session, which ``Attach`` does. ``since`` is the last
 * ``seq`` the client saw, if any; once the connection attaches to a workspace's open session,
 * that session's events after it are sent again in place of a ``Snapshot`` when they're all
 * it missed. With ``brief_tasks``, each task that ended for good comes ``brief``, its prompt's
 * title alone, but for those a ``Snapshot``'s transcript starts; ``ShowTask`` asks for one
 * whole.
 */
export interface Hello {
  brief_tasks?: boolean;
  client: string;
  protocol_version: number;
  since?: number | null;
  type: "hello";
}
/**
 * Send ``text`` and the files ``attachments`` to the conversational agent ``agent``, which
 * answers in its own lane; ``text`` may be empty only when the message carries files.
 */
export interface SendMessage {
  agent: string;
  attachments?: Attachment[];
  text: string;
  type: "send_message";
}
/**
 * Replace the session's settings for the conversational role ``role``, the planner unless
 * given; they apply from its next turn.
 */
export interface UpdateSettings {
  role?: string;
  settings: Settings;
  type: "update_settings";
}
/**
 * Pick the depth the planner asks at for the session, ``depth``, or none for its role's,
 * the config's; it applies from the planner's next prompt.
 */
export interface SetPlannerDepth {
  depth: ("technical" | "behaviour" | "product" | "auto" | "autonomous") | null;
  type: "set_planner_depth";
}
/**
 * Replace task ``task_id`` with ``task`` and make it pending again.
 *
 * Rejected while that task runs.
 */
export interface EditTask {
  task: TaskSpec;
  task_id: string;
  type: "edit_task";
}
/**
 * Run the task list: every task that hasn't finished, in order, each in a new context.
 *
 * Tasks added while it runs join in. Rejected while a run is in progress (the planner's
 * turns don't count); ``CancelTurn`` stops the task in progress and the run.
 */
export interface RunTasks {
  type: "run_tasks";
}
/**
 * Release every hold on merges into the user's branch by hand, though the sets holding them
 * haven't passed: the work waiting lands, in order, as when the last hold lifts. Refused while
 * no hold is on.
 */
export interface ReleaseHold {
  type: "release_hold";
}
/**
 * Fire the manual trigger named ``trigger`` with ``input`` as its template values.
 */
export interface FireTrigger {
  input?: {
    [k: string]: string;
  };
  trigger: string;
  type: "fire_trigger";
}
/**
 * Retire the open session's hidden scenarios ``scenario_ids``, so they no longer count or
 * run. Refused, changing nothing, when any id isn't one of the session's scenarios or is
 * already retired.
 */
export interface RetireScenarios {
  /**
   * @minItems 1
   */
  scenario_ids: [number, ...number[]];
  type: "retire_scenarios";
}
/**
 * Ask for the hidden scenario ``scenario_id`` of the session this connection views, answered
 * to this connection alone with ``ScenarioShown``: its interface and history, and with
 * ``test`` its hidden test's files, command and last output too. A read-only view of a saved
 * session asks for that session's. Refused with ``invalid`` when it isn't one of the session's
 * scenarios, and with ``internal`` when the store can't read it.
 */
export interface ShowScenario {
  scenario_id: number;
  test?: boolean;
  type: "show_scenario";
}
/**
 * Ask for finding ``finding`` of lens review task ``task_id`` of the session this connection
 * views, answered to this connection alone with ``FindingShown``: its body, its proof's note and
 * the proof of it, never its hidden variant's files. A read-only view of a saved session asks
 * for that session's. Refused with ``invalid`` when the store keeps no such finding, and with
 * ``internal`` when it can't read it.
 */
export interface ShowFinding {
  finding: string;
  task_id: string;
  type: "show_finding";
}
/**
 * Take task ``task_id`` off the list; rejected while it runs.
 */
export interface RemoveTask {
  task_id: string;
  type: "remove_task";
}
/**
 * The user's ``decision`` on consultation ``consultation``, held for approval as
 * ``ApprovalRequested`` said. The first decision applies; refused with ``unknown`` once it's
 * decided, or for a consultation that isn't held.
 */
export interface DecideApproval {
  consultation: number;
  decision: "allow" | "allow_hour" | "deny";
  type: "decide_approval";
}
/**
 * The user's ``decision`` on the agent's call ``call`` to an MCP tool, held for approval as
 * ``ToolCallHeld`` said. The first decision applies; refused with ``unknown`` once it's decided,
 * or for a call that isn't held.
 */
export interface DecideToolCall {
  call: number;
  decision: "allow" | "deny";
  type: "decide_tool_call";
}
/**
 * Make a new, empty session ``name``d so, or by the time it started if ``name`` is none, the
 * open one, as ``ActivateSession`` does a saved one, and refused as it is.
 */
export interface NewSession {
  name?: string | null;
  type: "new_session";
}
/**
 * Name the session ``session_id`` ``name``; refused for an empty name, or a session that's
 * unreadable or open in another orbit. A ``Catalog`` follows.
 */
export interface RenameSession {
  name: string;
  session_id: string;
  type: "rename_session";
}
/**
 * Delete the saved session ``session_id``; refused for the open session, or one open in
 * another orbit. A ``Catalog`` follows.
 */
export interface DeleteSession {
  session_id: string;
  type: "delete_session";
}
/**
 * End the conversation of the agent ``agent``, so its next message starts a fresh one, and
 * re-read its role from the project's config. Refused while the agent answers.
 */
export interface ResetConversation {
  agent: string;
  type: "reset_conversation";
}
/**
 * Ask for the events of the session ``session`` logged before ``before_seq``: the latest
 * ``limit`` of them, at most 500, answered with ``HistoryPage``; with a ``role``, only that
 * role's events, ``limit`` counting only those. Refused for a session that isn't this
 * workspace's.
 */
export interface History {
  before_seq: number;
  limit?: number;
  role?: string | null;
  session: string;
  type: "history";
}
/**
 * Ask for the task ``task`` of the session ``session`` whole, answered to this connection
 * alone with ``TaskShown``. Refused with ``unknown`` for a session or task there's none of.
 */
export interface ShowTask {
  session: string;
  task: string;
  type: "show_task";
}
/**
 * Retry the writes to the store that halted the session, and lift the halt once they work,
 * logging what was parked in the fallback file; refused with ``storage_failed`` while they
 * still fail. Does nothing while the session isn't halted.
 */
export interface ResumeStorage {
  type: "resume_storage";
}
/**
 * Answer ``OwnershipOffered``: with ``take``, this read-only orbit owns the repository from
 * now on and runs the work it queued; else it lets the repository go again, stays read-only
 * and offers it once more when it's next free. Refused with ``invalid`` when no offer is
 * open.
 */
export interface TakeOwnership {
  take: boolean;
  type: "take_ownership";
}
/**
 * Stop serving the workspace ``workspace``, by its id: its lock is let go, its sessions are
 * kept for when it's added again, and a ``Catalog`` without it follows; the connection sending
 * it, if attached there, is attached to no workspace again. A control-plane command: its
 * envelope's ``workspace`` is ``null``. Refused with ``unknown`` for a workspace not served,
 * ``busy`` while it runs work or another connection views one of its sessions, ``invalid`` by
 * a local orbit, and the code the store gives, still served, if it can't stop flagging it
 * served. With ``purge``, under the same refusals, its records are deleted too: its sessions,
 * events, logs, review count, record moves, session locks, fallback files, uploads (its
 * ``.orbit/uploads/``, and nothing else of its ``.orbit/``) and registry entry, and, for a
 * clone orbit made, its directory; refused too, removing nothing, with ``busy`` while another
 * orbit owns its repository, with ``invalid``, listing what would be lost, while that clone
 * holds work its remote doesn't, and with the code the failure gives if what it would lose
 * can't be found out. If deleting fails once it's removed, it's refused with the
 * code the failure gives (``Removed …, but couldn't purge it: …; run orbit db forget … to
 * finish.``): it stays removed, so purging it again can't finish, but ``orbit db forget`` on
 * the server's machine can.
 */
export interface RemoveWorkspace {
  purge?: boolean;
  type: "remove_workspace";
  workspace: string;
}
/**
 * Receive the optional ``streams`` named from now on, in place of those watched before:
 * ``("control_plane",)`` turns the control-plane stream on, ``()`` turns every stream off. A
 * control-plane command: its envelope's ``workspace`` is ``null``, and it may come before
 * ``Attach``. Refused with ``unknown``, changing nothing, for a stream there's none of.
 */
export interface Watch {
  streams?: string[];
  type: "watch";
}
/**
 * List the directories in the directory at ``path``, an absolute path on the server's host,
 * or, if it's ``None``, the server's starting directory: the one holding the served workspace
 * added last, if it's there and inside its ``browse_root``, else its ``browse_root`` if set,
 * else its account's home. Answered to this connection alone with ``DirectoryListing``, then
 * ``CommandAccepted``. A control-plane command: its envelope's ``workspace`` is ``null``, and
 * it may come before ``Attach``. Refused with ``unknown`` for a path there's nothing at, and
 * ``invalid`` for a relative path, a file, a directory the server can't read, one outside its
 * ``browse_root`` (symlinks followed), and by a local orbit.
 */
export interface ListDirectory {
  path?: string | null;
  type: "list_directory";
}
/**
 * Start the batch ``spec`` describes, its repository list's entries paths on the server's
 * host or URLs. A control-plane command: its envelope's ``workspace`` is ``null``, and it may
 * come before ``Attach``; a local orbit refuses it with ``invalid``.
 *
 * Refused with ``invalid``, giving the first error's message, for a spec that breaks a batch
 * file's rules. Accepted, the batch is kept in state ``running``, each repository ``queued``
 * at its first stage but for one in another batch not finished, ``failed`` ``in batch
 * <name>``, and ``BatchChanged`` follows; when every repository fails so, the batch is kept
 * ``finished`` at once, and ``BatchFinished`` follows that. For a name a batch has already,
 * that batch is updated instead: entries it lacks are appended, those the spec lacks dropped
 * while still queued, and it takes the spec's ``parallel``, ``hub`` and stages; once a
 * repository has passed a stage, stages may only be added at the end, else it's refused with
 * ``invalid``. Its ``CommandAccepted`` then counts, in ``batch_update``, the entries
 * appended, those dropped, and those kept though the spec lacks them, as they had started.
 */
export interface StartBatch {
  spec: BatchSpec;
  type: "start_batch";
}
/**
 * Stop the batch ``name``: it's kept in state ``stopped``, no queued repository starts and
 * no next stage is sent, and each running repository's auto wake-up is disarmed, so its
 * current phase finishes and its planner isn't woken again; with ``mode`` ``now``, the task
 * run and any planner turn in those sessions are cancelled too, as ``CancelTurn`` does. A
 * control-plane command, as ``StartBatch`` is; a local orbit refuses it with ``invalid``.
 *
 * Refused with ``unknown`` for a name no batch has; a batch stopped already is accepted, its
 * record unchanged, its running repositories' wake-ups disarmed and, ``now``, their work
 * cancelled again. ``BatchChanged`` follows a change.
 */
export interface StopBatch {
  mode?: "finish" | "now";
  name: string;
  type: "stop_batch";
}
/**
 * Resume the batch ``name``: it's ``running`` again, its ``failed`` repositories are
 * queued again at their stages, those stuck as their workspace was removed are added again,
 * and those stuck as another session was activated reopen their batch session once the open
 * session is idle; each running repository's planner is told to carry on, and the line fills
 * up to ``parallel``. A control-plane command, as ``StartBatch`` is; a local orbit refuses it
 * with ``invalid``.
 *
 * Refused with ``unknown`` for a name no batch has; a running batch is accepted, changing
 * nothing. ``BatchChanged`` follows a change.
 */
export interface ResumeBatch {
  name: string;
  type: "resume_batch";
}
/**
 * Delete the batch ``name``: its record goes, every session it ran in is kept, and each
 * workspace the batch added stops being served, but for those busy or viewed. A control-plane
 * command, as ``StartBatch`` is; a local orbit refuses it with ``invalid``.
 *
 * Refused with ``unknown`` for a name no batch has, and with ``busy`` for a running batch:
 * ``Stop the batch first.`` ``BatchDeleted`` follows.
 */
export interface DeleteBatch {
  name: string;
  type: "delete_batch";
}
/**
 * Confirm the habitat proposal that awaits the owner in the workspace ``workspace_id``,
 * naming exactly the ``verify`` steps and new ``allowed_hosts`` its ``HabitatChanged.awaiting``
 * shows, none for none: accepted once they're the habitat's, its hosts joining the
 * habitat's and its steps becoming those that prove it while the repository configures no task
 * checks, and the proposal's build started, told as ``BuildHabitat``'s is. A control-plane
 * command: its envelope's ``workspace`` is ``null``, and it may come before ``Attach``.
 *
 * Refused with ``unknown`` for a workspace not served; and with ``invalid`` when no proposal
 * awaits, as when habitats aren't enabled on the orbit, or what it names differs from what
 * awaits, each with the reason ``orbit.protocol.habitats`` words.
 */
export interface ConfirmHabitat {
  allowed_hosts?: string[] | null;
  type: "confirm_habitat";
  verify?: HabitatStep[] | null;
  workspace_id: string;
}
/**
 * A verification step a habitat's proposal names: its ``name``, and the ``command`` it
 * runs, its program first.
 */
export interface HabitatStep {
  /**
   * @minItems 1
   */
  command: [string, ...string[]];
  name: string;
}
/**
 * Ask for the memory each role's turns in the workspace ``workspace_id`` used, answered to
 * this connection alone with ``MemoryUse``. A control-plane command: its envelope's
 * ``workspace`` is ``null``, and it may come before ``Attach``; it only reads, so a read-only
 * orbit answers it too.
 *
 * Refused with ``unknown`` for a workspace not served, and with ``invalid`` once its host is
 * closing.
 */
export interface ReadMemoryUse {
  type: "read_memory_use";
  workspace_id: string;
}
/**
 * Change the contract of the pair of tasks ``pair_id`` while it's a draft, to its prose,
 * ``text``, its ``files`` (relative path to text), the ``services`` its integration check
 * starts and the ``steps`` it then runs: accepted once that's a new version of it, told to the
 * connections of both of the pair's workspaces as ``ContractChanged`` and ``PairChanged``. A
 * control-plane command: its envelope's ``workspace`` is ``null``, and it may come before
 * ``Attach``.
 *
 * Refused with ``unknown`` for a pair there's none of; and with ``invalid`` once the pair is no
 * longer a draft, or for a contract that isn't valid, each with the reason
 * ``orbit.protocol.pairs`` words.
 */
export interface EditContract {
  files?: {
    [k: string]: string;
  };
  pair_id: string;
  services?: ContractService[];
  steps?: ContractStep[];
  text: string;
  type: "edit_contract";
}
/**
 * A service a pair's contract has its integration check start before its steps: in the
 * ``workspace`` named, ``command``, its program first, listening on ``port`` and ready once its
 * ``ready`` URL answers.
 */
export interface ContractService {
  command: string[];
  port: number;
  ready: string;
  workspace: string;
}
/**
 * A step of a pair's contract's integration check: ``command``, its program first, run in
 * the ``workspace`` named with the variables ``env``.
 */
export interface ContractStep {
  command: string[];
  env?: {
    [k: string]: string;
  };
  workspace: string;
}
/**
 * Ask for the workspace's saved reports, answered to this connection alone with
 * ``ReportsListed``.
 */
export interface ListReports {
  type: "list_reports";
}
/**
 * Ask for the workspace's report ``id``, answered to this connection alone with
 * ``ReportShown``. Refused with ``unknown`` for a report there's none of.
 */
export interface ShowReport {
  id: number;
  type: "show_report";
}
/**
 * Delete the workspace's report ``id``; reports are deleted only so, by the user. Refused
 * with ``unknown`` for a report there's none of.
 */
export interface DeleteReport {
  id: number;
  type: "delete_report";
}
/**
 * Command ``command_id`` was refused, for the reason ``code`` names (one of the refusal
 * codes, such as :data:`UNKNOWN`), and ``message`` says why; it changed nothing, unless the
 * code is :data:`INTERNAL`, which means orbit failed partway through handling it, so it may
 * have changed something.
 */
export interface CommandRefused {
  code: string;
  command_id: string;
  message: string;
  type: "command_refused";
}
/**
 * The role ``consultant`` answered consultation ``consultation`` from the role ``asker``,
 * titled ``title``, with ``reply``, its turn's last message, which goes to the asker as a
 * message; ``interrupted`` says why, for one that didn't run to its end.
 */
export interface ConsultationAnswered {
  asker: string;
  consultant: string;
  consultation: number;
  interrupted?: string | null;
  reply: string;
  title: string;
  type: "consultation_answered";
}
/**
 * The conversational role ``asker`` asked the role ``consultant`` consultation
 * ``consultation``, whose message's first line is ``title``; it's ``position`` in the
 * consultant's line, 1 once it runs next or runs. Published again as its position changes.
 */
export interface ConsultationAsked {
  asker: string;
  consultant: string;
  consultation: number;
  position: number;
  title: string;
  type: "consultation_asked";
}
/**
 * The contract of the pair ``pair_id`` reached its ``version``, the ``diff`` from the one
 * before as a unified diff of its text and each file it changed; sent to the connections of
 * both of the pair's workspaces, and logged in both sessions.
 */
export interface ContractChanged {
  diff?: string;
  pair_id: string;
  type: "contract_changed";
  version: number;
}
/**
 * The conversation of the agent ``agent`` ended at the user's ``ResetConversation``; its
 * next message starts a fresh one.
 */
export interface ConversationReset {
  agent: string;
  type: "conversation_reset";
}
/**
 * A directory ``name``d in a ``DirectoryListing``: whether it ``is_repository``, holding
 * ``.git``, the id of the ``workspace`` served there, if any, whether it's ``hidden``, its name
 * starting with ``.``, and, for a symlink, its ``target`` as the link gives it.
 */
export interface DirectoryEntry {
  hidden: boolean;
  is_repository: boolean;
  name: string;
  target?: string | null;
  workspace?: string | null;
}
/**
 * The directories in the directory at ``path`` on the server's host, which ``ListDirectory``
 * asked for, repositories first, then by name, at most 2,000 of them: ``truncated`` if there
 * are more, ``total`` counting them all. ``parent`` is the directory above it, ``None`` at the
 * filesystem's root or the server's ``browse_root``. A control-plane event, sent to the
 * connection that asked alone and never logged.
 */
export interface DirectoryListing {
  entries: DirectoryEntry[];
  parent?: string | null;
  path: string;
  total: number;
  truncated?: boolean;
  type: "directory_listing";
}
/**
 * An error with no command behind it, of the kind ``code`` names (one of the error codes,
 * such as :data:`AGENT_FAILED`, or a refusal code where it fits), and ``message`` says what;
 * ``url`` names the repository whose clone failed, if that's the error.
 */
export interface ErrorOccurred {
  agent_id?: string | null;
  code: string;
  message: string;
  turn_id?: string | null;
  type: "error_occurred";
  url?: string | null;
}
/**
 * An event, ``payload``, with its place ``seq`` in the backend's stream, counted from 1,
 * and the ``session`` it belongs to, if any.
 */
export interface EventEnvelope {
  payload:
    | SettingsChanged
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
    | CommandRefused;
  seq: number;
  session?: string | null;
  traceparent?: string | null;
  tracestate?: string | null;
  workspace?: string | null;
}
/**
 * The current settings of the conversational role ``role``, the planner unless given, sent
 * after every change to them, with the ``model_choices`` they may choose from, its runtime's
 * aliases, and the id each resolves to, ``model_ids``, by alias.
 */
export interface SettingsChanged {
  model_choices?: string[];
  model_ids?: {
    [k: string]: string;
  };
  role?: string;
  settings: Settings;
  type: "settings_changed";
}
/**
 * The depth the session picks for the planner, ``depth``, none for its role's, sent after
 * every change to it and after the planner's conversation is reset, with the depth it asks at,
 * ``in_effect``: the one picked, else its role's, else ``behaviour``; and the depth it would ask
 * at with none picked, ``default``: its role's, else ``behaviour``, as an older peer's reads.
 */
export interface PlannerDepthChanged {
  default?: "technical" | "behaviour" | "product" | "auto" | "autonomous";
  depth?: ("technical" | "behaviour" | "product" | "auto" | "autonomous") | null;
  in_effect: "technical" | "behaviour" | "product" | "auto" | "autonomous";
  type: "planner_depth_changed";
}
/**
 * Turn ``turn_id`` started, of agent ``agent_id``, if it's an agent's, in the
 * ``container`` it runs in, if it runs in one.
 */
export interface TurnStarted {
  agent_id?: string | null;
  container?: AgentContainer | null;
  turn_id: string;
  type: "turn_started";
}
/**
 * The agent's reasoning during the turn ``turn_id``, ``text``: kept in the session log and
 * sent to telemetry, but not shown.
 */
export interface ReasoningMessage {
  agent_id?: string | null;
  text: string;
  turn_id: string;
  type: "reasoning_message";
}
/**
 * The agent started its call ``call_id`` to the tool ``name``, as its runtime names it, with
 * ``arguments``; ``orbit_tool`` is Orbit's own name for the tool, such as ``complete_task``,
 * when it's one of Orbit's, and ``None`` for any other.
 */
export interface ToolCallStarted {
  agent_id?: string | null;
  arguments: {
    [k: string]: unknown;
  };
  call_id: string;
  name: string;
  orbit_tool?: string | null;
  turn_id: string;
  type: "tool_call_started";
}
export interface ToolCallFinished {
  agent_id?: string | null;
  call_id: string;
  is_error?: boolean;
  output: string;
  turn_id: string;
  type: "tool_call_finished";
}
/**
 * The turn ended for ``reason``; ``usage`` says what it cost, when the runner knows.
 */
export interface TurnFinished {
  agent_id?: string | null;
  reason: "completed" | "cancelled" | "max_steps" | "error";
  turn_id: string;
  type: "turn_finished";
  usage?: Usage | null;
}
/**
 * Deprecated in version 7: nothing sends it now, as :class:`TaskListChanged` carries only
 * what changed, and it stays through version 8 and goes in version 9, so a log holding one still
 * reads and a version 7 app can still be sent one.
 *
 * The whole task list, sent after every change to which tasks it holds or their order, and
 * after a change to several of its tasks at once.
 */
export interface TasksChanged {
  tasks: TaskState[];
  type: "tasks_changed";
}
/**
 * One entry of the task list. ``id`` stays the same while the list changes around it.
 *
 * ``fixes`` is the id of the task this one was added to fix, if any; it comes right
 * after that task. ``fixes_removed`` holds the ids of the tasks removed from the board that
 * this one's chain of fixes ran through below its next task up, nearest first, as a removed
 * task's fixes fix what it fixed. ``attempt`` counts the fixes asked of the agent working on
 * it, out of ``max_attempts``; both are 0 until verification first fails. A task a review
 * suggested belongs to that review's ``batch``, at review ``round`` (0 otherwise).
 * ``usage`` adds up what every turn run for the task cost. A task that ended badly says why
 * in ``reason``, one line such as ``Unit tests failed``, with the full text in
 * ``reason_detail``; both are empty otherwise. ``proposed_by`` is the conversational role
 * that proposed a draft, such as ``planner``; none for every other task. ``edited`` says
 * that role edited the draft since proposing it. ``queued_as`` says whether orbit queued it as
 * a ``review`` of its own, booked into its review lane, which can't be edited (see
 * :data:`QueuedAs`). ``merge`` is what came of merging its work last it was merged, as its
 * latest ``TaskMerged`` says; none before it ever was.
 *
 * ``reviewed`` holds the ids of the tasks a review task reviews: empty for other tasks and for
 * super and set reviews, while a merge pass carries its review's. ``findings`` are those the
 * lens review task reported (see :class:`FindingState`). ``commit`` is the commit the task
 * landed as, none before it did; it names only the task's own merge. ``landed_fix`` is the id
 * of the fix whose landed work completed this task, none for a task that didn't complete so;
 * it stays when that fix leaves the board. ``started_at`` and ``ended_at`` say when the task
 * started and ended, and ``verify_started_at`` and ``verify_ended_at`` when its verification
 * did; a review's times are its review tasks' own. Each is none until known, as for a task
 * from before they were kept. ``brief`` says its prompt is the title alone, for a frontend that
 * asked for ``brief_tasks``.
 *
 * ``scenarios`` holds the ids of the hidden scenarios the task works on: the lines a scenario
 * writer's task lists, with each it proposes, or the one scenario a repair, an arbiter or a
 * scenario's fix works on; empty for every other task, and for one saved before they were
 * kept. ``proves`` is the finding a prover's task proves (see :class:`ProvedFinding`), none for
 * every other task.
 */
export interface TaskState {
  attempt?: number;
  batch?: string | null;
  brief?: boolean;
  commit?: string | null;
  edited?: boolean;
  ended_at?: string | null;
  findings?: FindingState[];
  fixes?: string | null;
  fixes_removed?: string[];
  id: string;
  landed_fix?: string | null;
  max_attempts?: number;
  merge?: ("merged" | "rebased" | "conflict" | "blocked" | "detached") | null;
  origin?: string;
  proposed_by?: string | null;
  proves?: ProvedFinding | null;
  queued_as?: "task" | "review";
  reason?: string;
  reason_detail?: string;
  reviewed?: string[];
  round?: number;
  scenarios?: number[];
  started_at?: string | null;
  status?:
    | "draft"
    | "pending"
    | "running"
    | "verifying"
    | "completed"
    | "unverified"
    | "gave_up"
    | "cancelled"
    | "error";
  task: TaskSpec;
  usage?: Usage;
  verify_ended_at?: string | null;
  verify_started_at?: string | null;
}
/**
 * A finding a lens review task reported: its ``id``, its ``title``, the ``lens``, the role
 * that reported it, whether it's ``blocking``, its ``outcome`` (see :data:`FindingOutcome`),
 * the ``task`` filed for it, if any, the ``reason`` it was dismissed, if it was, and its
 * ``kind``, the kind of mistake behind it (see :data:`FindingKind`): none for a finding reported
 * before kinds were kept, and its ``proof``, the state of the proof of it (see
 * :data:`ProofState`): none when proving didn't run for it. A proven finding's ``proof_kind``
 * says what proved it, ``test`` or ``rule`` (see :data:`ProofKindName`), and an unproven one's
 * ``proof_reason`` why it's unproven, cut to 200 characters; each is none otherwise, as for a
 * finding saved before they were kept.
 */
export interface FindingState {
  blocking?: boolean;
  id: string;
  kind?: string | null;
  lens: string;
  outcome?: string;
  proof?: string | null;
  proof_kind?: string | null;
  proof_reason?: string | null;
  reason?: string | null;
  task?: string | null;
  title: string;
}
/**
 * The finding a prover's task proves: the lens review ``task`` that reported it, and the
 * ``finding``'s id among that task's findings.
 */
export interface ProvedFinding {
  finding: string;
  task: string;
}
/**
 * What changed in the task list, sent after every change to which tasks it holds or their
 * order, and after a change to several of its tasks at once: ``changed`` the tasks added or
 * changed, as they are now, ``removed`` the ids of those taken off, and ``order`` every task's
 * id in run order. The list it applies to becomes ``order``'s tasks, each the one in
 * ``changed`` with its id or else the one it held.
 */
export interface TaskListChanged {
  changed?: TaskState[];
  order: string[];
  removed?: string[];
  type: "task_list_changed";
}
/**
 * One ``task`` of the task list as it is now, sent after a change to it alone, such as to its
 * status, prompt, attempt or usage; it takes the place of the task with its id, and the rest of
 * the list stays as it is.
 */
export interface TaskChanged {
  task: TaskState;
  type: "task_changed";
}
/**
 * Task ``task_id`` begins; its turn's events follow.
 */
export interface TaskStarted {
  task_id: string;
  type: "task_started";
}
/**
 * The verification steps and their progress, sent on connect and after every change.
 *
 * Not sent when no steps are configured. ``title`` names what the steps are checking when
 * it isn't the current task, such as a named set; the panel shows it as a heading.
 * ``output`` is the failing step's output, trimmed, when they're a named set's and its run
 * failed; empty otherwise.
 */
export interface VerificationChanged {
  output?: string;
  steps: StepState[];
  title?: string;
  type: "verification_changed";
}
/**
 * One verification step and how it fared after the current task.
 */
export interface StepState {
  name: string;
  status?: "pending" | "running" | "passed" | "failed" | "cancelled" | "skipped" | "reused";
}
/**
 * Step ``step`` (an index into the steps) begins checking task ``task_id``.
 */
export interface VerificationStarted {
  step: number;
  task_id: string;
  type: "verification_started";
}
/**
 * Task ``task_id`` completed but has nothing to verify, so no step runs.
 */
export interface VerificationSkipped {
  reason: "tools_off" | "no_changes" | "unchanged" | "no_steps" | "no_matching_steps";
  task_id: string;
  type: "verification_skipped";
}
/**
 * Step ``step`` (an index into the steps) finished checking task ``task_id`` with
 * ``result``. An older peer's finish, or one a session logged before ``result``, says
 * ``passed`` instead, with a ``run`` of ``reused`` for a reused step, and reads as the result
 * those meant.
 */
export interface VerificationFinished {
  result: "passed" | "failed" | "reused";
  step: number;
  task_id: string;
  type: "verification_finished";
}
/**
 * A short status note an agent reported while working on task ``task_id``.
 */
export interface ProgressNoted {
  agent_id: string;
  note: string;
  task_id: string;
  type: "progress_noted";
}
/**
 * The agent working on task ``task_id`` reported it can't do it, and why.
 */
export interface TaskGaveUp {
  agent_id: string;
  reason: string;
  task_id: string;
  type: "task_gave_up";
}
/**
 * Task ``task_id``'s work was committed as ``commit``, and this came of merging it;
 * ``detail`` says why when it wasn't merged.
 */
export interface TaskMerged {
  commit?: string;
  detail?: string;
  result: "merged" | "rebased" | "conflict" | "blocked" | "detached";
  task_id: string;
  type: "task_merged";
}
/**
 * Something worth the user's attention that isn't an error.
 */
export interface Notice {
  message: string;
  type: "notice";
}
/**
 * Whether review is paused, and how many review batches are still open; sent on changes.
 */
export interface ReviewStatus {
  open_batches: number;
  paused: boolean;
  type: "review_status";
}
/**
 * The usage limits of the subscription to the runtime ``runtime``, such as ``claude``,
 * sent after every fetch.
 *
 * Unless the ``status`` is ``ok``, ``limits`` are the last good ones; ``detail`` says why
 * usage is unavailable, and ``retry_at`` when a rate-limited fetch is tried again.
 */
export interface UsageChanged {
  detail?: string;
  limits?: UsageLimit[];
  retry_at?: string | null;
  runtime?: string;
  status?: "ok" | "rate_limited" | "unavailable";
  type: "usage_changed";
}
/**
 * How much of a subscription usage window, such as ``Session`` or ``Week``, is used, and
 * when it resets (timezone-aware), if known.
 */
export interface UsageLimit {
  label: string;
  percent: number;
  resets_at?: string | null;
}
/**
 * The user's message ``text`` to the agent ``agent``, with the files ``attachments`` as
 * stored, sent as command ``command_id``, was accepted; the agent's turn on it follows.
 */
export interface MessageSent {
  agent: string;
  attachments?: AttachedFile[];
  command_id: string;
  text: string;
  type: "message_sent";
}
/**
 * Agent ``agent_id``, in the role ``role``, called the tool ``tool``, by orbit's name for it,
 * of the MCP server ``server``, with ``arguments``: the server's ``approve`` holds the call
 * until the user answers with ``DecideToolCall``, or it expires, declined, after an hour with no
 * frontend connected. ``call`` numbers it in the session, from 1.
 */
export interface ToolCallHeld {
  agent_id: string;
  arguments: {
    [k: string]: unknown;
  };
  call: number;
  role: string;
  server: string;
  tool: string;
  type: "tool_call_held";
}
/**
 * The agent's call ``call``, held for approval, was settled with ``decision``; a frontend
 * still asking about it stops.
 */
export interface ToolCallDecided {
  call: number;
  decision: "allowed" | "declined" | "expired" | "withdrawn";
  type: "tool_call_decided";
}
/**
 * The session's events ``first_seq`` to ``last_seq`` were lost: a write to the store failed
 * and they reached neither the log nor a fallback file.
 */
export interface LogGap {
  first_seq: number;
  last_seq: number;
  type: "log_gap";
}
/**
 * The repository this read-only orbit waits on is free, and this orbit holds it until the
 * user answers with ``TakeOwnership``; sent once for each time it's found free.
 */
export interface OwnershipOffered {
  type: "ownership_offered";
}
/**
 * This orbit owns the repository now, so it's no longer read-only and runs its work; the
 * offer is settled.
 */
export interface OwnershipTaken {
  type: "ownership_taken";
}
/**
 * The offer of the repository was declined, so this orbit stays read-only and lets the
 * repository go; the offer is settled.
 */
export interface OwnershipDeclined {
  type: "ownership_declined";
}
/**
 * Session ``session`` is now ``active`` (the workspace's open session) or not, in
 * ``state``, with ``viewers`` connections viewing it, ``activity`` in progress in it, and,
 * while its run waits to start again by itself, starting again at ``paused_until``, stopped
 * for ``paused_for`` on the runtime ``paused_runtime``, or waiting for the habitat to gain
 * ``paused_needs``, and what it spent by role
 * (``role_spent``) and what each role caused its consultants to spend, by asker then consultant
 * (``caused_spent``), as its turns end, or none for a session that isn't open, and the named
 * sets holding merges (``merge_holds``) with the ids of the tasks whose work waits for them to
 * lift (``waiting_to_merge``), empty for a session that isn't open; sent to every connection
 * whenever one of them changes, and never logged.
 */
export interface SessionStateChanged {
  active: boolean;
  activity?: Activity[];
  caused_spent?: {
    [k: string]: {
      [k: string]: Usage;
    };
  } | null;
  merge_holds?: MergeHold[];
  paused_for?: string | null;
  paused_needs?: string[];
  paused_runtime?: string | null;
  paused_until?: string | null;
  role_spent?: {
    [k: string]: Usage;
  } | null;
  session: string;
  state: "running" | "idle";
  type: "session_state_changed";
  viewers: number;
  waiting_to_merge?: string[];
}
/**
 * A hold on merges into the user's branch: a named set's, the ``set`` that failed, the
 * ``commit`` it failed on and why (``reason``), such as ``Stress tests failed``; or a blocking
 * finding's, the lens role that raised it as ``set``, the ``commit`` reviewed, ``reason``
 * ``blocking finding``, and the title of the task it was filed as, ``finding``, which a set's
 * hold has none of.
 */
export interface MergeHold {
  commit: string;
  finding?: string | null;
  reason: string;
  set: string;
}
/**
 * The habitat of the workspace ``workspace_id``, the container image its agents' work is to
 * run in, as its record now stands: its ``state``, where its Dockerfile came from
 * (``source``), the Dockerfile, ``dockerfile_path``, if one was found, its build stage,
 * ``target``, by default the last, the ``digest`` of the slice runs use, once built, when it
 * was last proven (``proven_at``), why it last failed (``failure``), and the proposal that
 * ``awaiting`` the owner's ``ConfirmHabitat``, if one does; sent to the connections attached
 * to that workspace whenever its record changes, or a proposal starts or stops waiting.
 */
export interface HabitatChanged {
  awaiting?: HabitatAwaiting | null;
  digest?: string | null;
  dockerfile_path?: string | null;
  failure?: string | null;
  proven_at?: string | null;
  source: "configured" | "repository" | "builder";
  state: "none" | "building" | "proving" | "proven" | "broken" | "stale";
  target?: string | null;
  type: "habitat_changed";
  workspace_id: string;
}
/**
 * A habitat the builder proposed that waits for the owner's ``ConfirmHabitat`` before it's
 * built: its Dockerfile, ``dockerfile_path``, its build stage, ``target``, by default the last,
 * the ``verify`` steps that would prove it while the repository configures no task checks,
 * the ``allowed_hosts`` it needs beyond the habitat's, and the builder's ``notes``.
 */
export interface HabitatAwaiting {
  allowed_hosts?: string[];
  dockerfile_path: string;
  notes?: string;
  target?: string | null;
  verify?: HabitatStep[];
}
/**
 * A ``line`` of output from the ``phase`` of the build of the workspace ``workspace_id``'s
 * habitat under way, at most one each 500 ms, a phase's last line always sent; sent to the
 * connections attached to that workspace.
 */
export interface HabitatProgress {
  line: string;
  phase: "build" | "slice" | "prove";
  type: "habitat_progress";
  workspace_id: string;
}
/**
 * The pair ``pair_id``, two tasks in two workspaces that land together, as it now stands:
 * its ``state``, the task ``provider_task`` in the workspace ``provider_workspace``, which
 * lands first, and the task ``consumer_task`` in ``consumer_workspace``, the version of its
 * contract, ``contract_version``, and the peer messages and contract changes it has used;
 * sent to the connections of both workspaces, and logged in both sessions.
 */
export interface PairChanged {
  consumer_task: string;
  consumer_workspace: string;
  contract_version?: number;
  messages_used?: number;
  pair_id: string;
  provider_task: string;
  provider_workspace: string;
  revisions_used?: number;
  state:
    "draft" | "working" | "integrating" | "ready" | "landing" | "landed" | "escalated" | "given_up";
  type: "pair_changed";
}
/**
 * The message ``id`` of the pair ``pair_id``, from the task ``from_task`` in the workspace
 * ``from_workspace`` to ``to_task`` in ``to_workspace``: ``mail`` to the other side, or a
 * ``contract_request`` to the planner that owns the pair, saying ``text``; sent to the
 * connections of both workspaces, and logged in both sessions.
 */
export interface PeerMessageSent {
  from_task: string;
  from_workspace: string;
  id: string;
  kind: "mail" | "contract_request";
  pair_id: string;
  text: string;
  to_task: string;
  to_workspace: string;
  type: "peer_message_sent";
}
/**
 * The hidden scenario ``scenario_id`` of the session as it now stands: its one-line
 * ``title``, its Given/When/Then ``sentence``, its ``author``, its ``approval``, its
 * ``status``, the tasks it ``needs`` and the arbiter's ``question`` waiting for the owner's
 * answer, if one is; ``written`` says whether its test is saved, ``unrecorded`` how many of
 * its runs in a row gave no result, none since its last result, and ``blocked_by`` names a
 * task it needs that ended without landing, if one did; ``without`` says in one line what
 * goes wrong if its behaviour doesn't hold, and ``adds`` names in one line the rule it adds to
 * the owner's design, if it adds one; none of these five from an older orbit, nor ``without``
 * for a scenario proposed before it was kept. ``verdict`` is the arbiter's latest verdict
 * acted on and ``stopped`` why Orbit stopped working on it, each none since it last passed or
 * was edited, ``stopped`` also once a new task for it is queued; ``fix_attempts`` counts the
 * fixes it has taken of the ``fix_limit`` it may, and ``write_attempts`` the writes of its
 * ``write_limit``; none of these six from an older orbit. ``approved_by`` says who approved
 * it, the owner or standing permission, none while it's a draft, for one approved before this
 * was kept or from an older orbit. Its files and command are never sent. Sent to the
 * connections of its workspace, and logged in its session.
 */
export interface ScenarioChanged {
  adds?: string | null;
  approval: string;
  approved_by?: string | null;
  author: string;
  blocked_by?: string | null;
  fix_attempts?: number | null;
  fix_limit?: number | null;
  needs: string[];
  question?: string | null;
  scenario_id: number;
  sentence: string;
  status: string;
  stopped?: string | null;
  title: string;
  type: "scenario_changed";
  unrecorded?: UnrecordedRunsState | null;
  verdict?: ScenarioVerdictState | null;
  without?: string | null;
  write_attempts?: number | null;
  write_limit?: number | null;
  written?: boolean | null;
}
/**
 * How many of a scenario's runs in a row gave no result, ``count``, the time the first of
 * them was heard, ``since``, and the last one's ``reason``: ``unconfirmed``, ``changed``,
 * ``unsaved``, ``killed``, ``unprepared``, ``unstarted`` or ``unsent``.
 */
export interface UnrecordedRunsState {
  count: number;
  reason: string;
  since: string;
}
/**
 * The arbiter's latest verdict acted on for a scenario, ``kind``: ``code``, ``scenario`` or
 * ``unclear``, in its ``words``, which were checked not to repeat the scenario's files or
 * output.
 */
export interface ScenarioVerdictState {
  kind: string;
  words: string;
}
/**
 * The hidden scenario ``scenario_id`` that ``ShowScenario`` asked for: the ``interface``
 * its test drives, its ``history``, newest first, and, when the test was asked for, its
 * ``test``, none otherwise; sent to the connection that asked alone and never logged.
 */
export interface ScenarioShown {
  history?: ScenarioStepState[];
  interface: string;
  scenario_id: number;
  test?: HiddenTest | null;
  type: "scenario_shown";
}
/**
 * A step of a hidden scenario's history, as ``ScenarioShown`` has it: when it was taken,
 * ``at``, its ``kind``, the task behind it, ``task_id``, if any, its ``words``, never the
 * test's files, seed or output, how many runs in a row it stands for, ``count``, and, for a
 * run, its ``result``: ``passed``, ``failed`` or ``unrecorded``.
 */
export interface ScenarioStepState {
  at: string;
  count?: number;
  kind: string;
  result?: string | null;
  task_id?: string | null;
  words?: string | null;
}
/**
 * A hidden scenario's test as the store keeps it: its ``files``, by their paths inside the
 * hidden folder, the ``command`` that runs them, and the trimmed output of its last step that
 * failed or couldn't start, ``last_output``, none once it passes; never the seed that step was
 * given.
 */
export interface HiddenTest {
  command?: string[];
  files?: {
    [k: string]: string;
  };
  last_output?: string | null;
}
/**
 * Finding ``finding`` of lens review task ``task_id`` that ``ShowFinding`` asked for: its
 * ``body``, its proof's ``note``, none before proving decided it, the newest ``proof`` of it, none
 * when it has none, and whether that proof has a hidden variant, ``hidden_variant``, whose files
 * are never sent; sent to the connection that asked alone and never logged.
 */
export interface FindingShown {
  body?: string;
  finding: string;
  hidden_variant?: boolean;
  note?: string | null;
  proof?: FindingProofState | null;
  task_id: string;
  type: "finding_shown";
}
/**
 * The newest proof of a finding as the store keeps it: its ``kind``, ``test`` or ``rule``,
 * its ``files``, by their paths from the project's top level, the ``command`` that runs it, the
 * ``output`` it failed with, its ``state`` (``confirmed``, ``landed`` or ``retired``) and its
 * ``path``, its place in the spec folder: the folder its files share, or its one file; never its
 * hidden variant's files.
 */
export interface FindingProofState {
  command?: string[];
  files?: {
    [k: string]: string;
  };
  kind: string;
  output?: string;
  path: string;
  state: string;
}
/**
 * The session a connection views as it stands, sent in answer to ``Attach`` and after every
 * switch; its envelope's ``seq`` is the point it's current to.
 *
 * It holds the ``session``'s summary, its ``settings`` (the planner's), each conversational role's
 * settings by role (``role_settings``, the planner's among them) and the planner's
 * ``model_choices``, with the id each resolves to (``model_ids``, by alias), whether each lane
 * is ``busy``, its ``tasks``, the verification ``steps``, the ``steps_title`` they show
 * under and the ``steps_output`` of a named set's failed run, as ``VerificationChanged`` has
 * them, the ``review`` status (none when reviews are off), the ``agents`` running, the
 * consultations held for ``approvals``, the agents' calls to MCP tools held for approval
 * (``tool_calls``), the ``transcript``: the session's last logged events, at most 500, oldest
 * first, in the envelopes they were sent in, with ``transcript_unread`` saying why it holds
 * none when they couldn't be read (empty when they were), and, while the session is halted
 * because storage failed, ``storage_halt``: why, and how to resume; ``read_only`` says another
 * orbit owns the repository, so the work this one is asked to run waits, and
 * ``ownership_offered`` that the repository is offered, as ``OwnershipOffered`` said, until the
 * offer is settled. ``active`` says whether the session is the workspace's open one, which runs
 * work; one that isn't is a read-only view, from its saved record and its last logged events.
 * ``open_session`` names the workspace's open session, and ``viewers`` counts the connections
 * viewing this one. ``role_spent`` is what the session spent by role, and ``caused_spent`` what
 * each role caused its consultants to spend, by asker then consultant. ``merge_holds`` are the
 * named sets holding merges into the user's branch, and ``waiting_to_merge`` the ids of the
 * tasks whose verified work waits in the coder's tree for them to lift, in the order it lands.
 * ``planner_depth`` is the depth the session picks for the planner, none for its role's, and
 * ``planner_depth_in_effect`` the depth it asks at, as ``PlannerDepthChanged`` has them.
 * ``habitat`` is the attached workspace's habitat, as ``HabitatChanged`` has it, none while it
 * has no record. ``pairs`` are the pairs of tasks with a side in the attached workspace, each
 * as ``PairChanged`` has it, and ``scenarios`` the session's hidden scenarios, oldest first,
 * each as ``ScenarioChanged`` has it.
 */
export interface Snapshot {
  active?: boolean;
  agents: RunningAgent[];
  approvals?: ApprovalRequested[];
  busy: {
    [k: string]: boolean;
  };
  caused_spent?: {
    [k: string]: {
      [k: string]: Usage;
    };
  };
  habitat?: HabitatChanged | null;
  merge_holds?: MergeHold[];
  model_choices: string[];
  model_ids?: {
    [k: string]: string;
  };
  open_session?: SessionRef | null;
  ownership_offered?: boolean;
  pairs?: PairChanged[];
  planner_depth?: ("technical" | "behaviour" | "product" | "auto" | "autonomous") | null;
  planner_depth_default?: "technical" | "behaviour" | "product" | "auto" | "autonomous";
  planner_depth_in_effect?: "technical" | "behaviour" | "product" | "auto" | "autonomous";
  read_only?: boolean;
  review: ReviewStatus | null;
  role_settings?: {
    [k: string]: Settings;
  };
  role_spent?: {
    [k: string]: Usage;
  };
  scenarios?: ScenarioChanged[];
  session: SessionSummary;
  settings: Settings;
  steps: StepState[];
  steps_output?: string;
  steps_title?: string;
  storage_halt?: string | null;
  tasks: TaskState[];
  tool_calls?: ToolCallHeld[];
  transcript?: EventEnvelope[];
  transcript_unread?: string;
  type: "snapshot";
  viewers?: number;
  waiting_to_merge?: string[];
}
/**
 * Agent ``agent_id``, running in the ``role`` on task ``task_id``, with its
 * ``open_requests``, oldest first, what its finished turns cost so far (``spent``), the
 * ``tab`` it shows under, as its ``AgentStarted`` has it, the ``container`` its turn runs
 * in, while one does, the ``note`` of its last ``ProgressNoted``, if it sent one, and when its
 * ``AgentStarted`` was published (``started_at``).
 */
export interface RunningAgent {
  agent_id: string;
  container?: AgentContainer | null;
  note?: string | null;
  open_requests?: OpenRequest[];
  role: string;
  spent?: Usage;
  started_at?: string | null;
  tab?: string | null;
  task_id: string;
}
/**
 * A call ``request_id`` to orbit's ``tool`` that an agent made and orbit hasn't answered.
 */
export interface OpenRequest {
  request_id: string;
  tool: string;
}
/**
 * A session, by its ``id`` and its ``name``.
 */
export interface SessionRef {
  id: string;
  name: string;
}
/**
 * The events of the session ``session`` that ``History`` asked for, oldest first, in the
 * envelopes they were sent in, only the ``role``'s when it asked for one's; ``more`` says
 * whether older ones remain, and ``trimmed`` whether older ones were removed from the log.
 * ``tasks`` are those the events start, whole, as the session's list has them now.
 */
export interface HistoryPage {
  events: EventEnvelope[];
  more: boolean;
  role?: string | null;
  session: string;
  tasks?: TaskState[];
  trimmed?: boolean;
  type: "history_page";
}
/**
 * The ``task`` of the session ``session`` that ``ShowTask`` asked for, whole; sent to the
 * connection that asked alone and never logged.
 */
export interface TaskShown {
  session: string;
  task: TaskState;
  type: "task_shown";
}
/**
 * The repository at ``url``, which ``AddWorkspace`` asked to serve, is being cloned, as
 * ``name``, the name its directory is given: git is at ``phase``, such as ``Receiving
 * objects``, ``percent`` of the way through it if git says. The last, once the clone is
 * served, gives the ``workspace`` it's served as. A control-plane event, sent to every
 * connection and never logged.
 */
export interface WorkspaceCloning {
  name?: string | null;
  percent?: number | null;
  phase: string;
  type: "workspace_cloning";
  url: string;
  workspace?: string | null;
}
/**
 * What turns cost in each workspace that recorded any, by its id, and in ``total``; sent to
 * the connections watching the control-plane stream as they start watching and after each
 * turn finishes. A control-plane event, never logged.
 */
export interface UsageTotals {
  total: UsageTotal;
  type: "usage_totals";
  workspaces: WorkspaceUsage[];
}
/**
 * What turns cost ``today``, since midnight in the server's local time, and over the
 * ``lifetime``; only their tokens of each kind and cost are counted.
 */
export interface UsageTotal {
  lifetime: Usage;
  today: Usage;
}
/**
 * What the turns of the workspace ``workspace`` cost, today and over its lifetime.
 */
export interface WorkspaceUsage {
  lifetime: Usage;
  today: Usage;
  workspace: string;
}
/**
 * The workspace's saved reports, newest first, which ``ListReports`` asked for; sent to the
 * connection that asked alone and never logged.
 */
export interface ReportsListed {
  reports: ReportSummary[];
  type: "reports_listed";
}
/**
 * A report saved in the workspace, as ``ReportsListed`` lists it: its ``id``, numbered in
 * the workspace from 1, its ``title``, the role it's by (``author``) and when it was saved
 * (``time``).
 */
export interface ReportSummary {
  author: string;
  id: number;
  time: string;
  title: string;
}
/**
 * The report ``id`` that ``ShowReport`` asked for: its ``title``, its Markdown ``body``,
 * the role it's by (``author``) and when it was saved (``time``); sent to the connection that
 * asked alone and never logged.
 */
export interface ReportShown {
  author: string;
  body: string;
  id: number;
  time: string;
  title: string;
  type: "report_shown";
}
/**
 * The memory each role's turns in the workspace ``workspace_id`` used, of its newest turns
 * the store keeps, one ``roles`` row per role sorted by role, none when no turn is kept; which
 * ``ReadMemoryUse`` asked for. A control-plane event, sent to the connection that asked alone
 * and never logged.
 */
export interface MemoryUse {
  roles?: RoleMemoryUse[];
  type: "memory_use";
  workspace_id: string;
}
/**
 * The memory the turns of ``role`` used, as ``MemoryUse`` lists it: how many ``turns``, the
 * median of their highest ``anon``, ``typical_mb``, the highest of all, ``highest_mb``, the
 * memory its latest turn held, ``held_mb``, ``null`` for no limit, and how many were killed for
 * memory, ``kills``, in whole megabytes.
 */
export interface RoleMemoryUse {
  held_mb?: number | null;
  highest_mb: number;
  kills: number;
  role: string;
  turns: number;
  typical_mb: number;
}
/**
 * ``Hello`` ``command_id`` was received, in place of its ``CommandAccepted``: the backend,
 * orbit ``server_version``, publishes its events from here on.
 */
export interface Welcome {
  command_id: string;
  server_version: string;
  type: "welcome";
}
