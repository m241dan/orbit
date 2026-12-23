import type { LinkState } from "../link/state";
import type {
  AcceptTask,
  AgentEntry,
  AgentRef,
  Attach,
  BatchSummary,
  DirectoryListing,
  EventEnvelope,
  HistoryPage,
  MergeHold,
  ReviewStatus,
  SessionStateChanged,
  SessionSummary,
  Settings,
  SettingsChanged,
  Snapshot,
  TaskSpec,
  TaskState,
  TriggerEntry,
  Usage,
  UsageChanged,
  WorkspaceCloning,
  WorkspaceEntry,
} from "../protocol";
import {
  dropHeld,
  followHeld,
  type HeldQueue,
  type HeldRequest,
  type HeldShow,
  NOTHING_HELD,
  placeHeld,
  queueHeld,
  tellDecided,
  tellHeld,
} from "../view/approvals";
import { type PromptFile, refuseAttaching } from "../view/attachments";
import { type Banner, listBanners } from "../view/banners";
import {
  dropBatch,
  filterRepos,
  findBatch,
  findBatchedWorkspaces,
  putBatch,
  type RepoChip,
  type Toast,
  wordBatchFinish,
} from "../view/batches";
import type { ChosenFile } from "../view/batchStart";
import {
  activate,
  type Browsing,
  chooseMarked,
  escapeFrom,
  expandGroup,
  type Focus,
  findMark,
  forgetDropped,
  keepGroupShown,
  leave,
  markEntry,
  marksShown,
  moveMark,
  NO_BROWSING,
  toggleEntry,
  toggleGroup,
} from "../view/browsing";
import type { Confirm } from "../view/confirm";
import { findEditRefusal } from "../view/edits";
import type { FlowFilter, FlowTab } from "../view/flow/filters";
import { LANDED_SPOKE } from "../view/flow/orbital";
import {
  askEarlier,
  losePaging,
  NO_PAGING,
  type Paging,
  pagingNote,
  readPaging,
  rebasePaging,
  receivePage,
  refusePaging,
  reopenPaging,
} from "../view/history";
import { keptHighlight } from "../view/keptHighlight";
import { findViewTab, listPanelWindows, type PanelView } from "../view/panels";
import { buildSubmission, findLabel, findSeat, type Seat, type Submission } from "../view/prompt";
import {
  type ActivationOffer,
  findTurnedIdle,
  findViewing,
  isReadOnly,
  offerActivation,
  offerIdleNow,
  type PickerRow,
  pausedWords,
  pickerRows,
  type RunPill,
  runningWords,
  type Viewing,
  viewingMark,
  wordRunPill,
} from "../view/sessions";
import {
  describeSettings,
  type LinePart,
  type Menu,
  NO_DEPTH,
  type PickerKind,
  type ReportedDepth,
  readDepth,
} from "../view/settings";
import {
  type CausedSpent,
  describeRoleCorner,
  describeSpending,
  type RoleSpent,
} from "../view/spend";
import { haltStatus, STORAGE_FAILED } from "../view/storage";
import {
  conversationLanes,
  filterTabEntries,
  findShownTab,
  type Layout,
  layOutStrip,
  pinnedKeys,
  type Tab,
} from "../view/tabs";
import { isAcceptable, isExplained, listLanesPresent, stepLane } from "../view/tasks";
import { findTaskTab, type TaskTab } from "../view/taskTabs";
import type { ToolCall } from "../view/toolCalls";
import { findHoldingGroup, groupToolCalls, orderAsDrawn, type ToolGroup } from "../view/toolGroups";
import { PLANNER } from "../view/transcript";
import { costText } from "../view/usage";
import {
  type CentreView,
  isSidebarWindow,
  type Sidebar,
  type SidebarWindow,
  type WindowName,
} from "../view/windows";
import {
  type Added,
  activeSession,
  dropClone,
  findAddedWorkspace,
  followClone,
  listRowKeys,
  listWorkspaceRows,
  type WorkspaceRow,
  withState,
} from "../view/workspaces";
import {
  type AgentsPane,
  clickAgent,
  enterAgents,
  followAgents,
  leaveAgents,
  moveAgentHighlight,
  NO_AGENTS_PANE,
  readAgentsPane,
} from "./agents";
import {
  askBatchView,
  BATCH_CLOSED,
  type BatchAsking,
  type BatchStart,
  type BatchView,
  chooseFiles,
  filterBatchView,
  followBatchView,
  highlightBatchView,
  moveBatchView,
  noteBatchView,
  noteStart,
  openBatchView,
  pressBatchChip,
  START_CLOSED,
  START_OPENED,
} from "./batches";
import {
  applyToConversation,
  buildConversation,
  type Conversation,
  conversationWithEarlier,
  type Entry,
  findOldestSeq,
  isOldestDropped,
  markBusy,
  NO_CONVERSATION,
  prependRoleEarlier,
  showRefusal,
} from "./conversation";
import {
  acceptCompletion,
  acceptListing,
  askCompletion,
  askListing,
  completeField,
  EXPLORER_CLOSED,
  EXPLORER_OPENED,
  type Explorer,
  type ExplorerFocus,
  focusExplorer,
  highlightExplorer,
  moveExplorer,
  type NotePlace,
  noteExplorer,
  receiveListing,
  refuseCompletion,
  refuseListing,
  toggleHidden,
  writeField,
} from "./explorer";
import {
  type Flow,
  type FlowDimension,
  type FlowWindow,
  type FoldShow,
  isFoldChosen,
  NO_FLOW,
  stepFlowItem,
} from "./flow";
import { orderFlow, readFlowSource } from "./flow-view";
import {
  closeHaltModal,
  findHaltModal,
  haltStorage,
  NOT_HALTED,
  readHalt,
  type StorageHalt,
} from "./halt";
import { findById } from "./ids";
import { describeLink, findLinkNotice } from "./link";
import type { NavMode } from "./navRail";
import {
  isAwaiting,
  isSamePlace,
  losePlace,
  NOWHERE,
  type Place,
  placeAttaching,
  placeStarting,
  refusePlace,
  servePlace,
  viewedName,
  viewPlace,
} from "./place";
import {
  type Attaching,
  acceptPrompt,
  attachFiles,
  chooseAttaching,
  NO_PROMPT,
  type PromptState,
  removeFile,
  stepAnswering,
} from "./prompt";
import {
  askDeleteReport,
  dropReport,
  highlightReports,
  listReports,
  moveReports,
  noteReport,
  openReports,
  REPORTS_CLOSED,
  type Reports,
  showReport,
  showReportsList,
  stepBackReports,
} from "./reports";
import {
  findMenu,
  findRoleSettings,
  highlightSettings,
  moveSettings,
  openSettings,
  SETTINGS_CLOSED,
  type SettingsPicker,
} from "./settings";
import {
  cycleConversations,
  cycleTab,
  markOutput,
  NO_TAB_VIEW,
  showTab,
  type TabView,
  toggleThinking,
} from "./tabs";
import {
  answerTakeover,
  followOffer,
  NO_TAKEOVER,
  refuseTakeover,
  type Takeover,
} from "./takeover";
import {
  decideSave,
  noteEditor,
  openTaskEditor,
  pickEditorRole,
  pickEditorSetting,
  type Saving,
  type SettingPick,
  sendEditor,
  type TaskEditor,
  type TextField,
  typeInEditor,
} from "./taskEditor";
import {
  clickTask,
  enterTaskList,
  escapeTaskList,
  fitTaskListToTab,
  holdTaskList,
  keepTaskList,
  leaveTaskList,
  moveTaskHighlight,
  NEW_TASK_ROW,
  NO_TASK_LIST,
  narrowTaskList,
  noteTaskList,
  type TaskList,
} from "./taskList";
import { findRoleLanes, listShownTasks, listTabTasks } from "./taskRows";
import { addToast, dismissToast, NO_TOASTS, type Toasts } from "./toasts";

export interface Workspace {
  readonly id: string;
  readonly label: string;
  readonly path: string | null;
  readonly readOnly: boolean;
  readonly managed: boolean;
  readonly sessions: readonly SessionSummary[];
  readonly agents: readonly AgentEntry[];
  readonly mappedSkills: readonly string[];
}

export type Adding = { readonly kind: "nothing" } | Added;

export const NOT_ADDING: Adding = { kind: "nothing" };

export type Removing =
  | { readonly kind: "nothing" }
  | { readonly kind: "asking"; readonly workspace: Workspace };

export const NOT_REMOVING: Removing = { kind: "nothing" };

export type Picker =
  | { readonly kind: "closed" }
  | {
      readonly kind: "open";
      readonly highlighted: number;
      readonly note: string | null;
      readonly explorer: Explorer;
      readonly adding: Adding;
      readonly removing: Removing;
      readonly batch: BatchView;
      readonly starting: BatchStart;
    };

export type OpenPicker = Extract<Picker, { kind: "open" }>;

const CLOSED: Picker = { kind: "closed" };
export const PICKER_OPENED: OpenPicker = {
  kind: "open",
  highlighted: 0,
  note: null,
  explorer: EXPLORER_CLOSED,
  adding: NOT_ADDING,
  removing: NOT_REMOVING,
  batch: BATCH_CLOSED,
  starting: START_CLOSED,
};
const OPENED: Picker = PICKER_OPENED;

export type SessionsBox =
  | { readonly kind: "list" }
  | { readonly kind: "naming"; readonly text: string }
  | { readonly kind: "renaming"; readonly session: string; readonly text: string }
  | { readonly kind: "deleting"; readonly session: string; readonly name: string };

export const SESSIONS_LIST: SessionsBox = { kind: "list" };

export type SessionsPicker =
  | { readonly kind: "closed" }
  | {
      readonly kind: "open";
      readonly workspace: string;
      readonly startup: boolean;
      readonly highlighted: number;
      readonly note: string | null;
      readonly box: SessionsBox;
    };

export type OpenSessionsPicker = Extract<SessionsPicker, { kind: "open" }>;

const SESSIONS_CLOSED: SessionsPicker = { kind: "closed" };

export type Spending = "open" | "closed";

export type Shortcuts =
  | { readonly kind: "closed" }
  | { readonly kind: "open"; readonly filter: string };

const SHORTCUTS_CLOSED: Shortcuts = { kind: "closed" };

function filterShortcuts(shortcuts: Shortcuts, filter: string): Shortcuts {
  return shortcuts.kind === "open" ? { kind: "open", filter } : shortcuts;
}

export type Asking = "nothing" | "lost" | "stopped";

export type Page = "live" | "disconnected";

export type { Sidebar, WindowName } from "../view/windows";

export type DetailPane =
  | { readonly kind: "closed" }
  | { readonly kind: "open"; readonly focus: Focus; readonly note: string | null };

const DETAIL_CLOSED: DetailPane = { kind: "closed" };
const DETAIL_OPENED: DetailPane = { kind: "open", focus: "left", note: null };

export interface AppState {
  readonly generation: number;
  readonly page: Page;
  readonly serverVersion: string | null;
  readonly workspaces: readonly Workspace[];
  readonly cloning: readonly WorkspaceCloning[];
  readonly batches: readonly BatchSummary[];
  readonly toasts: Toasts;
  readonly triggers: readonly TriggerEntry[];
  readonly agents: readonly AgentRef[];
  readonly place: Place;
  readonly conversation: Conversation;
  readonly tabs: TabView;
  readonly browsing: Browsing;
  readonly paging: Paging;
  readonly rolePaging: Readonly<Record<string, Paging>>;
  readonly latePages: Readonly<Record<string, number>>;
  readonly selected: WindowName;
  readonly detail: DetailPane;
  readonly prompt: PromptState;
  readonly sidebar: Sidebar;
  readonly panelView: PanelView;
  readonly taskList: TaskList;
  readonly flow: Flow;
  readonly navMode: NavMode;
  readonly agentsPane: AgentsPane;
  readonly why: TaskState | null;
  readonly waitingToMerge: readonly string[];
  readonly mergeHolds: readonly MergeHold[];
  readonly review: ReviewStatus | null;
  readonly usage: UsageChanged | null;
  readonly roleSpent: RoleSpent;
  readonly causedSpent: CausedSpent;
  readonly spending: Spending;
  readonly shortcuts: Shortcuts;
  readonly confirm: Confirm | null;
  readonly activation: ActivationOffer | null;
  readonly heldBack: string | null;
  readonly takeover: Takeover;
  readonly held: HeldQueue;
  readonly heldPlace: HeldPlace | null;
  readonly halt: StorageHalt;
  readonly editor: TaskEditor | null;
  readonly openings: number;
  readonly roleSettings: Readonly<Record<string, Settings>>;
  readonly modelChoices: readonly string[];
  readonly modelIds: Readonly<Record<string, string>>;
  readonly depth: ReportedDepth;
  readonly settingsPicker: SettingsPicker;
  readonly reports: Reports;
  readonly picker: Picker;
  readonly sessions: SessionsPicker;
  readonly navNote: string | null;
  readonly link: LinkState | null;
  readonly asking: Asking;
}

export type AppEvent =
  | { readonly kind: "linkChanged"; readonly state: LinkState }
  | { readonly kind: "received"; readonly envelope: EventEnvelope; readonly at: number }
  | { readonly kind: "lostDue" }
  | { readonly kind: "keptTrying" }
  | { readonly kind: "disconnected" }
  | { readonly kind: "reconnected" }
  | { readonly kind: "explorerOpened" }
  | { readonly kind: "explorerAsked"; readonly path: string | null }
  | { readonly kind: "explorerListed" }
  | { readonly kind: "explorerRefused"; readonly why: string }
  | { readonly kind: "explorerMoved"; readonly by: number }
  | { readonly kind: "explorerHighlighted"; readonly index: number }
  | { readonly kind: "explorerHiddenToggled" }
  | { readonly kind: "explorerTyped"; readonly text: string }
  | { readonly kind: "explorerFocused"; readonly focus: ExplorerFocus }
  | {
      readonly kind: "explorerCompleted";
      readonly listing: DirectoryListing;
      readonly parent: string;
    }
  | { readonly kind: "explorerCompletionAsked"; readonly parent: string; readonly request: number }
  | { readonly kind: "explorerCompletionAccepted"; readonly request: number }
  | { readonly kind: "explorerCompletionRefused"; readonly request: number; readonly why: string }
  | { readonly kind: "explorerNoted"; readonly place: NotePlace; readonly note: string | null }
  | { readonly kind: "explorerAdded"; readonly added: Added }
  | { readonly kind: "explorerClosed" }
  | { readonly kind: "pickerOpened" }
  | { readonly kind: "pickerMoved"; readonly by: number }
  | { readonly kind: "pickerHighlighted"; readonly index: number }
  | { readonly kind: "pickerClosed" }
  | { readonly kind: "pickerNoted"; readonly note: string | null }
  | { readonly kind: "removeAsked"; readonly workspace: Workspace }
  | { readonly kind: "removeAnswered" }
  | { readonly kind: "batchOpened"; readonly name: string }
  | { readonly kind: "batchMoved"; readonly by: number }
  | { readonly kind: "batchHighlighted"; readonly index: number }
  | { readonly kind: "batchChipPressed"; readonly chip: RepoChip }
  | { readonly kind: "batchFilterTyped"; readonly text: string }
  | { readonly kind: "batchNoted"; readonly note: string | null }
  | { readonly kind: "batchAsked"; readonly asking: BatchAsking }
  | { readonly kind: "batchClosed" }
  | { readonly kind: "batchStartOpened" }
  | { readonly kind: "batchFilesChosen"; readonly chosen: readonly ChosenFile[] }
  | { readonly kind: "batchStartNoted"; readonly note: string | null }
  | { readonly kind: "batchStartClosed" }
  | { readonly kind: "batchAttached"; readonly attach: Attach }
  | { readonly kind: "toastDismissed"; readonly id: number }
  | { readonly kind: "toastShown"; readonly toast: Toast }
  | { readonly kind: "attachSent"; readonly attach: Attach }
  | { readonly kind: "startSent"; readonly workspace: string }
  | { readonly kind: "sessionsOpened"; readonly workspace: string }
  | { readonly kind: "sessionsMoved"; readonly by: number }
  | { readonly kind: "sessionsHighlighted"; readonly index: number }
  | { readonly kind: "sessionsBack" }
  | { readonly kind: "sessionsClosed" }
  | { readonly kind: "tabShown"; readonly key: string | null }
  | { readonly kind: "tabCycled"; readonly by: 1 | -1 }
  | { readonly kind: "conversationsCycled" }
  | { readonly kind: "thinkingToggled" }
  | { readonly kind: "windowSelected"; readonly window: WindowName }
  | { readonly kind: "detailActivated" }
  | { readonly kind: "detailEscaped" }
  | { readonly kind: "detailClosed" }
  | { readonly kind: "detailNoted"; readonly note: string | null }
  | { readonly kind: "promptTyped"; readonly text: string }
  | { readonly kind: "promptNoted"; readonly note: string | null }
  | {
      readonly kind: "promptAccepted";
      readonly text: string;
      readonly files: readonly PromptFile[];
    }
  | {
      readonly kind: "promptFilesAttached";
      readonly files: readonly PromptFile[];
      readonly note: string | null;
    }
  | { readonly kind: "promptFileRemoved"; readonly index: number }
  | { readonly kind: "laneMarked"; readonly lane: string; readonly busy: boolean }
  | { readonly kind: "sidebarToggled" }
  | { readonly kind: "panelViewShown"; readonly view: PanelView }
  | { readonly kind: "windowNarrowed" }
  | { readonly kind: "navModeChosen"; readonly mode: NavMode }
  | { readonly kind: "taskListEntered" }
  | { readonly kind: "taskListEscaped" }
  | { readonly kind: "taskMoved"; readonly by: 1 | -1 }
  | { readonly kind: "taskClicked"; readonly id: string }
  | { readonly kind: "taskPicked"; readonly id: string }
  | { readonly kind: "taskListHeld" }
  | { readonly kind: "centreShown"; readonly view: CentreView }
  | { readonly kind: "flowTabShown"; readonly tab: FlowTab }
  | { readonly kind: "flowFiltered"; readonly filter: FlowFilter }
  | { readonly kind: "flowMoved"; readonly by: 1 | -1 }
  | { readonly kind: "flowSelected"; readonly id: string }
  | { readonly kind: "flowEntered" }
  | { readonly kind: "flowDimensionChosen"; readonly dimension: FlowDimension }
  | { readonly kind: "flowWindowChosen"; readonly window: FlowWindow }
  | { readonly kind: "flowWebglLost" }
  | { readonly kind: "agentsEntered" }
  | { readonly kind: "agentsEscaped" }
  | { readonly kind: "agentMoved"; readonly by: 1 | -1 }
  | { readonly kind: "agentClicked"; readonly id: string }
  | { readonly kind: "laneCycled" }
  | { readonly kind: "whyOpened" }
  | { readonly kind: "whyClicked"; readonly id: string }
  | { readonly kind: "whyClosed" }
  | { readonly kind: "taskListNoted"; readonly note: string | null }
  | { readonly kind: "editorOpened"; readonly taskId: string | null }
  | { readonly kind: "editorTyped"; readonly field: TextField; readonly text: string }
  | { readonly kind: "editorRolePicked"; readonly role: string }
  | { readonly kind: "editorSettingPicked"; readonly pick: SettingPick }
  | { readonly kind: "editorNoted"; readonly opening: number; readonly note: string | null }
  | { readonly kind: "editorSent"; readonly opening: number }
  | { readonly kind: "editorSaved"; readonly opening: number }
  | { readonly kind: "editorClosed" }
  | { readonly kind: "conversationEntered" }
  | { readonly kind: "conversationEscaped" }
  | { readonly kind: "markMoved"; readonly by: 1 | -1 }
  | { readonly kind: "entryMarked"; readonly id: number }
  | { readonly kind: "entryToggled"; readonly id: number }
  | { readonly kind: "groupToggled"; readonly id: number }
  | { readonly kind: "earlierAsked"; readonly role: string | null }
  | {
      readonly kind: "earlierRefused";
      readonly role: string | null;
      readonly why: string;
      readonly generation: number;
    }
  | { readonly kind: "confirmOpened"; readonly confirm: Confirm }
  | { readonly kind: "confirmClosed" }
  | { readonly kind: "heldDecided"; readonly key: string }
  | { readonly kind: "heldPlaced"; readonly key: string; readonly ratio: number }
  | { readonly kind: "spendingOpened" }
  | { readonly kind: "spendingClosed" }
  | { readonly kind: "shortcutsOpened" }
  | { readonly kind: "shortcutsClosed" }
  | { readonly kind: "shortcutsFiltered"; readonly filter: string }
  | { readonly kind: "settingsOpened"; readonly picker: PickerKind }
  | { readonly kind: "settingsMoved"; readonly by: number }
  | { readonly kind: "settingsHighlighted"; readonly index: number }
  | { readonly kind: "settingsClosed" }
  | { readonly kind: "refusalShown"; readonly message: string }
  | { readonly kind: "activationAsked" }
  | { readonly kind: "pickViewed" }
  | { readonly kind: "activationClosed" }
  | { readonly kind: "takeoverAnswered" }
  | { readonly kind: "takeoverRefused" }
  | { readonly kind: "haltClosed" }
  | { readonly kind: "haltLifted" }
  | { readonly kind: "reportsOpened" }
  | { readonly kind: "reportsMoved"; readonly by: number }
  | { readonly kind: "reportsHighlighted"; readonly index: number }
  | { readonly kind: "reportsBack" }
  | { readonly kind: "reportDeleteAsked" }
  | { readonly kind: "reportDeleteAnswered" }
  | { readonly kind: "reportDeleted"; readonly id: number }
  | { readonly kind: "reportNoted"; readonly note: string }
  | { readonly kind: "namingStarted" }
  | { readonly kind: "renameStarted"; readonly session: string; readonly name: string }
  | { readonly kind: "deleteAsked"; readonly session: string; readonly name: string }
  | { readonly kind: "deleteAnswered" }
  | { readonly kind: "changeRefused"; readonly workspace: string; readonly why: string }
  | { readonly kind: "nameTyped"; readonly text: string }
  | {
      readonly kind: "pickRefused";
      readonly workspace: string;
      readonly startup: boolean;
      readonly why: string;
    }
  | { readonly kind: "navRefused"; readonly why: string }
  | { readonly kind: "navCleared" };

export const INITIAL_STATE: AppState = {
  generation: 0,
  page: "live",
  serverVersion: null,
  workspaces: [],
  cloning: [],
  batches: [],
  toasts: NO_TOASTS,
  triggers: [],
  agents: [],
  place: NOWHERE,
  conversation: NO_CONVERSATION,
  tabs: NO_TAB_VIEW,
  browsing: NO_BROWSING,
  paging: NO_PAGING,
  rolePaging: {},
  latePages: {},
  selected: "conversation",
  detail: DETAIL_CLOSED,
  prompt: NO_PROMPT,
  sidebar: "shown",
  panelView: "work",
  taskList: NO_TASK_LIST,
  flow: NO_FLOW,
  navMode: "full",
  agentsPane: NO_AGENTS_PANE,
  why: null,
  waitingToMerge: [],
  mergeHolds: [],
  review: null,
  usage: null,
  roleSpent: {},
  causedSpent: {},
  spending: "closed",
  shortcuts: SHORTCUTS_CLOSED,
  confirm: null,
  activation: null,
  heldBack: null,
  takeover: NO_TAKEOVER,
  held: NOTHING_HELD,
  heldPlace: null,
  halt: NOT_HALTED,
  editor: null,
  openings: 0,
  roleSettings: {},
  modelChoices: [],
  modelIds: {},
  depth: NO_DEPTH,
  settingsPicker: SETTINGS_CLOSED,
  reports: REPORTS_CLOSED,
  picker: CLOSED,
  sessions: SESSIONS_CLOSED,
  navNote: null,
  link: null,
  asking: "nothing",
};

export function toWorkspace(entry: WorkspaceEntry): Workspace {
  const { id, label, path = null, read_only: readOnly = false, managed = false, sessions } = entry;
  const { agents = [], mapped_skills: mappedSkills = [] } = entry;
  return { id, label, path, readOnly, managed, sessions, agents, mappedSkills };
}

function moveLink(state: AppState, link: LinkState): AppState {
  const moved = { ...state, link, asking: decideAsking(state, link) };
  return link.kind === "connected"
    ? moved
    : { ...forgetPages(moved), place: losePlace(state.place) };
}

function forgetPages(state: AppState): AppState {
  const rolePaging = Object.fromEntries(
    Object.entries(state.rolePaging).map(([role, paging]) => [role, losePaging(paging)]),
  );
  return { ...state, paging: losePaging(state.paging), rolePaging, latePages: {} };
}

function decideAsking(state: AppState, link: LinkState): Asking {
  switch (link.kind) {
    case "reconnecting":
      return state.asking;
    case "stopped":
      return state.asking === "nothing" ? "stopped" : state.asking;
    default:
      return "nothing";
  }
}

type Payload = EventEnvelope["payload"];

type Receivers = {
  readonly [Type in Payload["type"]]?: (
    state: AppState,
    payload: Extract<Payload, { type: Type }>,
    envelope: EventEnvelope,
    at: number,
  ) => AppState;
};

const RECEIVERS: Receivers = {
  welcome: (state, { server_version }) => ({
    ...state,
    serverVersion: server_version,
    cloning: [],
  }),
  catalog: (state, { workspaces, triggers, batches = [] }) =>
    followHeldBack(
      pickAdded(
        serveWorkspaces(keepBatches({ ...state, triggers }, batches), workspaces.map(toWorkspace)),
      ),
    ),
  batch_changed: (state, { batch }) => keepBatches(state, putBatch(state.batches, batch)),
  batch_deleted: (state, { name }) => keepBatches(state, dropBatch(state.batches, name)),
  batch_finished: (state, finished) => ({
    ...state,
    toasts: addToast(state.toasts, wordBatchFinish(finished)),
  }),
  workspace_cloning: (state, progress) => ({
    ...state,
    cloning: followClone(state.cloning, progress),
  }),
  error_occurred: (state, error, envelope, at) => {
    const url = error.url ?? null;
    return url === null ? followEvent(state, envelope, at) : failClone(state, url, error.message);
  },
  directory_listing: (state, listing) =>
    changeExplorer(state, (explorer) => receiveListing(explorer, listing)),
  agents_changed: (state, { agents }) => ({ ...state, agents }),
  session_state_changed: (state, changed) =>
    followHeldBack({
      ...state,
      workspaces: withStates(state.workspaces, changed),
      ...followHolds(state, changed),
      ...followSpent(state, changed),
    }),
  usage_changed: (state, report) => ({ ...state, usage: report }),
  review_status: (state, review, envelope) =>
    isOurs(state, envelope) ? { ...state, review } : state,
  settings_changed: (state, changed, envelope) =>
    isOurs(state, envelope) ? followSettings(state, changed) : state,
  planner_depth_changed: (state, changed, envelope) =>
    isOurs(state, envelope)
      ? { ...state, depth: readDepth(changed.depth, changed.in_effect, changed.default) }
      : state,
  approval_requested: (state, request, envelope) => holdRequest(state, request, envelope),
  tool_call_held: (state, request, envelope) => holdRequest(state, request, envelope),
  approval_decided: (state, decided, envelope) =>
    isOurs(state, envelope)
      ? { ...state, held: dropHeld(state.held, tellDecided(decided)) }
      : state,
  tool_call_decided: (state, decided, envelope) =>
    isOurs(state, envelope)
      ? { ...state, held: dropHeld(state.held, tellDecided(decided)) }
      : state,
  snapshot: (state, snapshot, envelope, at) =>
    viewing(state, snapshot, envelope.workspace ?? null, at),
  ownership_offered: (state, _offered, envelope) =>
    isOnWorkspace(state, envelope) ? { ...state, takeover: "asking" } : state,
  ownership_taken: (state, _taken, envelope) =>
    isOnWorkspace(state, envelope) ? claimWorkspace(state) : state,
  ownership_declined: (state, _declined, envelope) =>
    isOnWorkspace(state, envelope) ? { ...state, takeover: NO_TAKEOVER } : state,
  history_page: (state, page, _envelope, at) => showPage(state, page, at),
  reports_listed: (state, { reports }) => ({
    ...state,
    reports: listReports(state.reports, reports),
  }),
  report_shown: (state, report) => ({ ...state, reports: showReport(state.reports, report) }),
};

function holdRequest(state: AppState, request: HeldRequest, envelope: EventEnvelope): AppState {
  return isOurs(state, envelope) ? { ...state, held: queueHeld(state.held, request) } : state;
}

export function findHeld(state: AppState): HeldRequest | null {
  return state.held[0] ?? null;
}

export interface HeldPlace {
  readonly key: string;
  readonly show: HeldShow;
}

export function findHeldShow(state: AppState): HeldShow | null {
  const request = findHeld(state);
  const place = state.heldPlace;
  return request !== null && place?.key === tellHeld(request) ? place.show : null;
}

function placeArrived(state: AppState, key: string, ratio: number): AppState {
  const request = findHeld(state);
  if (request === null || tellHeld(request) !== key || findHeldShow(state) !== null) {
    return state;
  }
  const view = isConversationOpen(state) ? "shown" : "hidden";
  return { ...state, heldPlace: { key, show: placeHeld(ratio, view) } };
}

function placeUnseen(state: AppState): AppState {
  const request = findHeld(state);
  if (request === null || findHeldShow(state) !== null || isConversationOpen(state)) {
    return state;
  }
  return placeArrived(state, tellHeld(request), 0);
}

function readHeld(held: HeldQueue, snapshot: Snapshot): HeldQueue {
  return followHeld(held, [...(snapshot.approvals ?? []), ...(snapshot.tool_calls ?? [])]);
}

function keepHeld(
  state: AppState,
  snapshot: Snapshot,
  place: Place,
): Pick<AppState, "held" | "heldPlace"> {
  return isSamePlace(place, state.place)
    ? { held: readHeld(state.held, snapshot), heldPlace: state.heldPlace }
    : { held: readHeld(NOTHING_HELD, snapshot), heldPlace: null };
}

function readHolds(snapshot: Snapshot): Pick<AppState, "waitingToMerge" | "mergeHolds"> {
  return {
    waitingToMerge: snapshot.waiting_to_merge ?? [],
    mergeHolds: snapshot.merge_holds ?? [],
  };
}

function readSpent(snapshot: Snapshot): Pick<AppState, "roleSpent" | "causedSpent"> {
  return { roleSpent: snapshot.role_spent ?? {}, causedSpent: snapshot.caused_spent ?? {} };
}

function followHolds(
  state: AppState,
  changed: SessionStateChanged,
): Pick<AppState, "waitingToMerge" | "mergeHolds"> {
  if (changed.session !== state.place.session) {
    return { waitingToMerge: state.waitingToMerge, mergeHolds: state.mergeHolds };
  }
  return { waitingToMerge: changed.waiting_to_merge ?? [], mergeHolds: changed.merge_holds ?? [] };
}

function followSpent(
  state: AppState,
  changed: SessionStateChanged,
): Pick<AppState, "roleSpent" | "causedSpent"> {
  if (changed.session !== state.place.session) {
    return { roleSpent: state.roleSpent, causedSpent: state.causedSpent };
  }
  return {
    roleSpent: changed.role_spent ?? state.roleSpent,
    causedSpent: changed.caused_spent ?? state.causedSpent,
  };
}

function receive(state: AppState, envelope: EventEnvelope, at: number): AppState {
  const take = RECEIVERS[envelope.payload.type] as
    | ((state: AppState, payload: Payload, envelope: EventEnvelope, at: number) => AppState)
    | undefined;
  const received =
    take === undefined
      ? followEvent(state, envelope, at)
      : relistPicker(state, relistSessions(state, take(state, envelope.payload, envelope, at)));
  return followHalt(received, envelope);
}

function followHalt(state: AppState, envelope: EventEnvelope): AppState {
  const payload = envelope.payload;
  const halting =
    payload.type === "command_refused" ||
    (payload.type === "error_occurred" && isOurs(state, envelope));
  return halting && payload.code === STORAGE_FAILED
    ? { ...state, halt: haltStorage(payload.message) }
    : state;
}

export function findHaltStatus(state: AppState): string | null {
  return state.halt.kind === "halted" ? haltStatus(state.halt.explanation) : null;
}

export function findBanners(state: AppState): Banner[] {
  return listBanners({
    link: describeLink(state.link),
    halt: findHaltStatus(state),
    viewing: findViewingMark(state),
    paused: findPaused(state),
  });
}

export function findHaltExplanation(state: AppState): string | null {
  return findHaltModal(state.halt);
}

function computeLayout(state: Pick<AppState, "workspaces" | "place" | "triggers">): Layout {
  const workspace = findById(state.workspaces, state.place.workspace);
  return { triggers: state.triggers, agents: workspace?.agents ?? NO_AGENTS };
}

const NO_AGENTS: readonly AgentEntry[] = [];

export type StripState = Pick<
  AppState,
  "workspaces" | "place" | "triggers" | "conversation" | "tabs"
>;

export function listTabs(state: StripState): Tab[] {
  const { seating, busy } = state.conversation;
  return layOutStrip(computeLayout(state), seating, busy, state.tabs.unread);
}

export function isPicking(state: Pick<AppState, "picker" | "sessions">): boolean {
  return state.picker.kind === "open" || state.sessions.kind === "open";
}

export type Cover =
  | "link"
  | "halt"
  | "approval"
  | "takeover"
  | "confirm"
  | "activation"
  | "why"
  | "editor"
  | "spending"
  | "settings"
  | "reports"
  | "shortcuts";

const COVERS: readonly (readonly [Cover, (state: AppState) => boolean])[] = [
  ["link", (state) => state.page !== "live" || findLinkNotice(state.link, state.asking) !== null],
  ["halt", (state) => findHaltModal(state.halt) !== null],
  ["approval", (state) => findHeldShow(state) === "card and modal"],
  ["takeover", (state) => state.takeover === "asking"],
  ["confirm", (state) => state.confirm !== null],
  ["activation", (state) => state.activation !== null],
  ["why", (state) => state.why !== null],
  ["editor", (state) => state.editor !== null],
  ["spending", (state) => state.spending === "open"],
  ["settings", (state) => state.settingsPicker.kind === "open"],
  ["reports", (state) => state.reports.kind === "open"],
  ["shortcuts", (state) => state.shortcuts.kind === "open"],
];

export function findCover(state: AppState): Cover | null {
  return COVERS.find(([, covers]) => covers(state))?.[0] ?? null;
}

export function isWorkspaceShown(state: AppState): boolean {
  return state.serverVersion !== null && state.place.workspace !== null;
}

export function isConversationOpen(state: AppState): boolean {
  const viewing = state.serverVersion !== null && state.place.session !== null;
  const covered = COVERS.some(([cover, covers]) => cover !== "approval" && covers(state));
  return viewing && state.flow.view === "conversation" && !isPicking(state) && !covered;
}

export function isCovered(state: AppState): boolean {
  return findCover(state) !== null;
}

/** The reports, the triggers and the run actions all derive from it, so a new blocker holds them all back. */
export function isPageOpen(state: AppState): boolean {
  return state.place.session !== null && !isPicking(state) && !isCovered(state);
}

export function canOpenReports(state: AppState): boolean {
  return isPageOpen(state);
}

export function findShownKey(state: AppState): string | null {
  return findShownTab(listTabs(state), state.tabs.active).key;
}

const IS_ACTIVE: Readonly<Partial<Record<WindowName, (state: AppState) => boolean>>> = {
  conversation: (state) => state.browsing.focus === "active",
  detail: (state) => state.detail.kind === "open" && state.detail.focus === "active",
  tasks: (state) => state.taskList.focus === "active",
  agents: (state) => state.agentsPane.focus === "active",
};

export function findActiveWindow(state: AppState): WindowName | null {
  const isActive = IS_ACTIVE[state.selected];
  return isActive?.(state) === true ? state.selected : null;
}

export function isConversationalShown(state: AppState): boolean {
  return findShownTab(listTabs(state), state.tabs.active).lane !== null;
}

export function findCorner(state: AppState): string {
  const tab = findShownTab(listTabs(state), state.tabs.active);
  const key = tab.key;
  if (key === null) {
    return "";
  }
  return tab.lane === null
    ? findTabCost(state, key)
    : describeRoleCorner(key, state.roleSpent, state.causedSpent);
}

function findTabCost(state: AppState, key: string): string {
  if (pinnedKeys(computeLayout(state)).has(key)) {
    return costText(state.roleSpent[key] ?? {});
  }
  const usage = findAgentUsage(state, key);
  return usage === null ? "" : costText(usage);
}

function findAgentUsage(state: AppState, agent: string): Usage | null {
  const ref = state.agents.find((each) => each.agent_id === agent);
  const task = findById(state.conversation.tasks, ref?.task_id ?? null);
  return task === null ? null : (task.usage ?? {});
}

export function findSpending(state: AppState): string {
  return describeSpending(state.roleSpent, state.causedSpent);
}

export function findPaused(state: AppState, timeZone?: string): string | null {
  const { workspace, session } = state.place;
  const summary = listSessions(state.workspaces, workspace ?? "").find(
    (each) => each.id === session,
  );
  return summary === undefined ? null : pausedWords(summary, timeZone);
}

export function findViewingMark(state: AppState): string | null {
  const { workspace, session } = state.place;
  const sessions = workspace === null ? [] : listSessions(state.workspaces, workspace);
  if (!isReadOnly(sessions, session)) {
    return null;
  }
  const active = activeSession(sessions)?.name ?? null;
  return viewingMark(viewedName(state.place, state.workspaces), active, runningWords(sessions));
}

export function findViewedRunning(state: AppState): RunPill | null {
  const viewed = listPlaceSessions(state).filter((each) => each.id === state.place.session);
  return runningWords(viewed) === null ? null : wordRunPill(state.agentsPane.rows.length);
}

export function listShownEntries(state: AppState): readonly Entry[] {
  return filterTabEntries(state.conversation.entries, findShownKey(state), state.tabs.thinking);
}

export function listBrowsedEntries(state: AppState): readonly Entry[] {
  return orderAsDrawn(listShownEntries(state));
}

export function findShownRole(state: AppState): string | null {
  const tab = findShownTab(listTabs(state), state.tabs.active);
  return tab.lane === null ? null : tab.key;
}

export function findPaging(state: AppState, role: string | null): Paging {
  if (role === null) {
    return state.paging;
  }
  const { entries } = state.conversation;
  const oldest = findOldestSeq(entries, role) ?? findOldestSeq(entries);
  const paging = state.rolePaging[role] ?? reopenPaging(NO_PAGING, state.place.session, oldest);
  return rebasePaging(paging, oldest);
}

export function listUnfilledRoles(state: AppState): readonly string[] {
  const { entries } = state.conversation;
  return Object.keys(conversationLanes(computeLayout(state).agents)).filter(
    (role) =>
      filterTabEntries(entries, role, "shown").length === 0 &&
      findPaging(state, role).kind === "more",
  );
}

function nameLatePaging(role: string | null): string {
  return role ?? "";
}

function forgetLatePage(state: AppState, role: string | null): AppState {
  const key = nameLatePaging(role);
  const late = Math.max((state.latePages[key] ?? 0) - 1, 0);
  return { ...state, latePages: { ...state.latePages, [key]: late } };
}

function isLatePage(state: AppState, page: HistoryPage): boolean {
  const late = state.latePages[nameLatePaging(page.role ?? null)] ?? 0;
  return late > 0 && page.session === state.place.session;
}

function refuseEarlier(
  state: AppState,
  role: string | null,
  why: string,
  generation: number,
): AppState {
  return generation === state.conversation.generation
    ? changePaging(state, role, (paging) => refusePaging(paging, why))
    : forgetLatePage(state, role);
}

function countLatePages(state: AppState, session: string): Readonly<Record<string, number>> {
  const kept = session === state.place.session ? state.latePages : {};
  const pagings = [["", state.paging] as const, ...Object.entries(state.rolePaging)];
  const loading = pagings.filter(
    ([, paging]) => paging.kind === "loading" && paging.session === session,
  );
  return {
    ...kept,
    ...Object.fromEntries(loading.map(([key]) => [key, (kept[key] ?? 0) + 1])),
  };
}

export function findPagingNote(state: AppState): string | null {
  const role = findShownRole(state);
  return pagingNote(findPaging(state, role), role);
}

function changePaging(
  state: AppState,
  role: string | null,
  change: (paging: Paging) => Paging,
): AppState {
  const paging = change(findPaging(state, role));
  return role === null
    ? { ...state, paging }
    : { ...state, rolePaging: { ...state.rolePaging, [role]: paging } };
}

function showPage(state: AppState, page: HistoryPage, at: number): AppState {
  const role = page.role ?? null;
  if (isLatePage(state, page)) {
    return forgetLatePage(state, role);
  }
  const paging = receivePage(findPaging(state, role), page);
  if (paging === null) {
    return state;
  }
  const layout = computeLayout(state);
  const conversation =
    role === null
      ? conversationWithEarlier(state.conversation, page.events, at, layout)
      : prependRoleEarlier(state.conversation, role, page.events, at, layout);
  const browsing = forgetDropped(
    state.browsing,
    conversation.entries,
    state.tabs.thinking,
    "newest",
  );
  return changePaging({ ...state, conversation, browsing }, role, () => paging);
}

export function findPromptSeat(state: AppState): Seat {
  return findSeat(computeLayout(state).agents, findShownKey(state));
}

export function answeringIn(state: AppState, lane: string): string | null {
  const role = state.prompt.answering[lane];
  return role === undefined ? null : findLabel(computeLayout(state).agents, role);
}

export function isSeatBusy(state: AppState, seat: Seat): boolean {
  return state.conversation.busy[seat.lane] === true;
}

export function choosePromptAttaching<F extends Pick<PromptFile, "name" | "size">>(
  state: AppState,
  files: readonly F[],
): Attaching<F> {
  return chooseAttaching(state.prompt.files, files, refuseAttaching(findPromptSeat(state).name));
}

function attachReadFiles(
  state: AppState,
  files: readonly PromptFile[],
  note: string | null,
): AppState {
  const attached = attachFiles(state.prompt, files, refuseAttaching(findPromptSeat(state).name));
  return { ...state, prompt: { ...attached, note: attached.note ?? note } };
}

export function promptSubmission(state: AppState): Submission {
  const seat = findPromptSeat(state);
  return buildSubmission({
    text: state.prompt.text,
    files: state.prompt.files,
    seat,
    readOnly: isViewedReadOnly(state),
    busy: isSeatBusy(state, seat),
    answering: answeringIn(state, seat.lane),
  });
}

export function findSettingsLine(state: AppState): LinePart[] | null {
  const role = findPromptSeat(state).name;
  const settings = findRoleSettings(state, role);
  if (settings === null) {
    return null;
  }
  return describeSettings(settings, role === PLANNER ? state.depth.inEffect : null);
}

export function findSettingsMenu(state: AppState): {
  readonly picker: PickerKind;
  readonly menu: Menu;
  readonly highlighted: number;
} | null {
  const picker = state.settingsPicker;
  if (picker.kind === "closed") {
    return null;
  }
  return { picker: picker.picker, menu: findMenu(state, picker), highlighted: picker.highlighted };
}

export function isWorkspaceReadOnly(state: AppState): boolean {
  return findById(state.workspaces, state.place.workspace)?.readOnly === true;
}

export function isViewedReadOnly(state: AppState): boolean {
  const { workspace, session } = state.place;
  return workspace !== null && isReadOnly(listSessions(state.workspaces, workspace), session);
}

export function markedEntry(state: AppState): Entry | null {
  const mark = findMark(state.browsing, findShownKey(state));
  return findById(listShownEntries(state), mark);
}

export function findDetailCall(state: AppState): ToolCall | null {
  return markedEntry(state)?.call ?? null;
}

function openDetail(state: AppState): AppState {
  return state.detail.kind === "open" ? state : { ...state, detail: DETAIL_OPENED };
}

function closeDetail(state: AppState): AppState {
  return { ...state, detail: DETAIL_CLOSED, selected: withoutDetail(state.selected) };
}

function withoutDetail(selected: WindowName): WindowName {
  return selected === "detail" ? "conversation" : selected;
}

function focusDetail(detail: DetailPane, focus: Focus): DetailPane {
  return detail.kind === "open" ? { ...detail, focus } : detail;
}

function selectWindow(state: AppState, window: WindowName): AppState {
  const selected = isSidebarWindow(window)
    ? selectSidebarWindow(state, window)
    : selectMainWindow(state, window);
  if (selected === state) {
    return state;
  }
  return {
    ...selected,
    taskList: window === "tasks" ? selected.taskList : leaveTaskList(selected.taskList),
    agentsPane: window === "agents" ? selected.agentsPane : leaveAgents(selected.agentsPane),
  };
}

function selectSidebarWindow(state: AppState, window: SidebarWindow): AppState {
  const covered = state.sidebar === "hidden" || state.detail.kind === "open";
  if (covered || !listPanelWindows(state.panelView).includes(window)) {
    return state;
  }
  const detail = focusDetail(state.detail, "left");
  return { ...state, selected: window, detail, browsing: leave(state.browsing) };
}

function selectMainWindow(state: AppState, window: Exclude<WindowName, SidebarWindow>): AppState {
  if (window === "flow") {
    return state.flow.view === "flow" ? { ...state, selected: window } : state;
  }
  if (window === "conversation") {
    return { ...state, selected: window, detail: focusDetail(state.detail, "left") };
  }
  if (window === "prompt") {
    const detail = focusDetail(state.detail, "left");
    return { ...state, selected: window, detail, browsing: leave(state.browsing) };
  }
  if (state.detail.kind === "closed") {
    return state;
  }
  return { ...state, selected: window, browsing: leave(state.browsing) };
}

function activateDetail(state: AppState): AppState {
  const selected = selectWindow(state, "detail");
  return { ...selected, detail: focusDetail(selected.detail, "active") };
}

function escapeDetail(state: AppState): AppState {
  const detail = state.detail;
  if (detail.kind === "open" && detail.focus === "active") {
    return { ...state, detail: { ...detail, focus: "left" } };
  }
  return closeDetail(state);
}

function noteDetail(state: AppState, note: string | null): AppState {
  return state.detail.kind === "open" ? { ...state, detail: { ...state.detail, note } } : state;
}

function enterConversation(state: AppState): AppState {
  const active = state.browsing.focus === "active";
  if (active && markedEntry(state)?.action === "inspect") {
    return openDetail(state);
  }
  return expandMarkedGroup(
    browseShown(state, (browsing, key, shown) =>
      active ? chooseMarked(browsing, key, shown) : activate(browsing, key, shown),
    ),
  );
}

function escapeConversation(state: AppState): AppState {
  const active = state.browsing.focus === "active";
  if (active && state.detail.kind === "open") {
    return closeDetail(state);
  }
  const escaped = browseShown(state, (browsing, key) => escapeFrom(browsing, key));
  return active ? escaped : closeDetail(escaped);
}

function clickEntry(state: AppState, id: number): AppState {
  const marked = selectWindow(
    { ...state, browsing: markEntry(state.browsing, findShownKey(state), id) },
    "conversation",
  );
  const entry = findById(state.conversation.entries, id);
  return entry?.action === "inspect" ? openDetail(marked) : marked;
}

function browseShown(
  state: AppState,
  browse: (browsing: Browsing, key: string | null, shown: readonly Entry[]) => Browsing,
): AppState {
  return {
    ...state,
    browsing: browse(state.browsing, findShownKey(state), listShownEntries(state)),
  };
}

function toggleEntryById(state: AppState, id: number): AppState {
  const entry = findById(state.conversation.entries, id);
  return entry === null ? state : { ...state, browsing: toggleEntry(state.browsing, entry) };
}

function toggleGroupById(state: AppState, id: number): AppState {
  const group = findHoldingGroup(groupToolCalls(listShownEntries(state)), id);
  return group === null ? state : { ...state, browsing: toggleGroup(state.browsing, group) };
}

function expandMarkedGroup(state: AppState): AppState {
  const mark = findMark(state.browsing, findShownKey(state));
  const group =
    mark === null ? null : findHoldingGroup(groupToolCalls(listShownEntries(state)), mark);
  return group === null || !group.calls.some((call) => call.id === mark)
    ? state
    : { ...state, browsing: expandGroup(state.browsing, group) };
}

function keepEndedGroupsShown(state: AppState, before: Conversation): AppState {
  const running = new Set(Object.values(state.conversation.calls).map((call) => call.entry));
  const ended = new Set(
    Object.values(before.calls)
      .map((call) => call.entry)
      .filter((entry) => !running.has(entry)),
  );
  if (ended.size === 0) {
    return state;
  }
  const groups = groupToolCalls(listShownEntries(state)).filter(
    (run): run is ToolGroup<Entry> => run.kind === "group" && run.ids.some((id) => ended.has(id)),
  );
  return { ...state, browsing: groups.reduce(keepGroupShown, state.browsing) };
}

function showTabs(state: AppState, tabs: TabView): AppState {
  const browsing = leave(state.browsing);
  return { ...closeDetail(state), tabs, browsing, settingsPicker: SETTINGS_CLOSED };
}

function toggleThinkingShown(state: AppState): AppState {
  const tabs = toggleThinking(state.tabs);
  const browsing = marksShown(state.browsing, state.conversation.entries, tabs.thinking);
  return { ...state, tabs, browsing };
}

function isOurs(state: AppState, envelope: EventEnvelope): boolean {
  const { workspace, session } = state.place;
  return session !== null && envelope.session === session && envelope.workspace === workspace;
}

function followEvent(state: AppState, envelope: EventEnvelope, at: number): AppState {
  if (!isOurs(state, envelope)) {
    return state;
  }
  const followed = followAnswering(followInConversation(state, envelope, at), envelope.payload);
  const agentsPane = followAgents(followed.agentsPane, envelope.payload);
  return agentsPane === followed.agentsPane ? followed : { ...followed, agentsPane };
}

function followSettings(state: AppState, changed: SettingsChanged): AppState {
  const { role = PLANNER, settings, model_choices: modelChoices = [] } = changed;
  const { model_ids: modelIds = {} } = changed;
  return {
    ...state,
    roleSettings: { ...state.roleSettings, [role]: settings },
    modelChoices,
    modelIds,
  };
}

function followAnswering(state: AppState, payload: Payload): AppState {
  const lanes = conversationLanes(computeLayout(state).agents);
  const answering = stepAnswering(state.prompt.answering, payload, lanes);
  return answering === state.prompt.answering
    ? state
    : { ...state, prompt: { ...state.prompt, answering } };
}

function followInConversation(state: AppState, envelope: EventEnvelope, at: number): AppState {
  const conversation = applyToConversation(
    state.conversation,
    envelope.payload,
    at,
    computeLayout(state),
    envelope.seq,
  );
  if (conversation === state.conversation) {
    return state;
  }
  const before = state.conversation.entries;
  const tabs = markOutput(state.tabs, envelope.payload.type, before, conversation.entries);
  const followed = keepEndedGroupsShown({ ...state, conversation, tabs }, state.conversation);
  return isOldestDropped(before, conversation.entries)
    ? keepAfterDropping(followed, before)
    : followed;
}

function keepAfterDropping(state: AppState, before: readonly Entry[]): AppState {
  const { entries } = state.conversation;
  const session = state.place.session;
  const kept = before.findIndex((entry) => entry.id === entries[0]?.id);
  const dropped = new Set(before.slice(0, Math.max(kept, 0)).map((entry) => entry.tab));
  const reopened = Object.keys(state.rolePaging)
    .filter((role) => dropped.has(role))
    .map((role) => {
      const oldest = findOldestSeq(entries, role) ?? findOldestSeq(entries);
      return [role, reopenPaging(findPaging(state, role), session, oldest)] as const;
    });
  return {
    ...state,
    browsing: forgetDropped(state.browsing, entries, state.tabs.thinking, "oldest"),
    paging: reopenPaging(state.paging, session, findOldestSeq(entries)),
    rolePaging: { ...state.rolePaging, ...Object.fromEntries(reopened) },
  };
}

function relistSessions(before: AppState, after: AppState): AppState {
  const shown = before.sessions;
  const next = after.sessions;
  if (shown.kind === "closed" || next.kind === "closed" || shown.workspace !== next.workspace) {
    return after;
  }
  const highlighted = keptHighlight(
    rowKeys(before, shown),
    shown.highlighted,
    rowKeys(after, next),
  );
  return { ...after, sessions: { ...next, highlighted } };
}

function rowKeys(state: AppState, picker: OpenSessionsPicker): string[] {
  return listSessionRows(state, picker).rows.flatMap((row) =>
    row.kind === "session" ? [row.summary.id] : [],
  );
}

export interface SessionRows {
  readonly sessions: readonly SessionSummary[];
  readonly viewing: Viewing;
  readonly rows: readonly PickerRow[];
}

/** The one derivation of the rows, so the highlight the reducer keeps and a pick index the same order. */
export function listSessionRows(
  state: Pick<AppState, "workspaces" | "place">,
  picker: OpenSessionsPicker,
): SessionRows {
  const sessions = listSessions(state.workspaces, picker.workspace);
  const viewing = findViewing(picker.workspace, sessions, state.place);
  return { sessions, viewing, rows: pickerRows(sessions, viewing, picker.startup) };
}

export interface SessionsShown extends SessionRows {
  readonly picker: OpenSessionsPicker;
}

export function findListedSessions(
  state: Pick<AppState, "workspaces" | "place" | "navNote">,
): SessionsShown | null {
  const { workspace, session } = state.place;
  if (workspace === null) {
    return null;
  }
  const picker: OpenSessionsPicker = {
    kind: "open",
    workspace,
    startup: session === null,
    highlighted: 0,
    note: state.navNote,
    box: SESSIONS_LIST,
  };
  return { picker, ...listSessionRows(state, picker) };
}

function withStates(
  workspaces: readonly Workspace[],
  changed: SessionStateChanged,
): readonly Workspace[] {
  return workspaces.map((workspace) => ({
    ...workspace,
    sessions: workspace.sessions.map((summary) => withState(summary, changed)),
  }));
}

export function listSessions(
  workspaces: readonly Workspace[],
  workspace: string,
): readonly SessionSummary[] {
  return findById(workspaces, workspace)?.sessions ?? [];
}

function serveWorkspaces(state: AppState, workspaces: readonly Workspace[]): AppState {
  const place = servePlace(state.place, workspaces);
  const sessions = serveSessions(state.sessions, workspaces);
  const idle = !isAwaiting(place) && sessions.kind === "closed";
  const lost = place.workspace === null && idle && state.picker.kind === "closed";
  const picker = lost ? OPENED : state.picker;
  return { ...state, workspaces, place, picker, sessions, ...serveHeld(state, place) };
}

function serveHeld(state: AppState, place: Place): Pick<AppState, "held" | "heldPlace"> {
  return place.session === null
    ? { held: NOTHING_HELD, heldPlace: null }
    : { held: state.held, heldPlace: state.heldPlace };
}

function relistPicker(before: AppState, after: AppState): AppState {
  const shown = before.picker;
  const next = after.picker;
  if (shown.kind === "closed" || next.kind === "closed") {
    return after;
  }
  const highlighted = keptHighlight(
    listPickerKeys(before),
    shown.highlighted,
    listPickerKeys(after),
  );
  return { ...after, picker: { ...next, highlighted } };
}

function listPickerKeys(state: AppState): string[] {
  return listRowKeys(
    listUnbatched(state).map((entry) => entry.id),
    state.cloning,
    state.batches,
  );
}

function countPickerRows(state: AppState): number {
  return listPickerRows(state).length;
}

export function listUnbatched(
  state: Pick<AppState, "workspaces" | "batches">,
): readonly Workspace[] {
  const held = findBatchedWorkspaces(state.batches, state.workspaces);
  return state.workspaces.filter((entry) => !held.has(entry.id));
}

export function listPickerRows(state: AppState): WorkspaceRow<Workspace>[] {
  return listWorkspaceRows(listUnbatched(state), state.cloning, state.batches);
}

function keepBatches(state: AppState, batches: readonly BatchSummary[]): AppState {
  const picker = state.picker;
  if (picker.kind === "closed") {
    return { ...state, batches };
  }
  const batch = followBatchView(picker.batch, state.batches, batches, state.workspaces);
  return { ...state, batches, picker: { ...picker, batch } };
}

function changeBatchView(state: AppState, change: (view: BatchView) => BatchView): AppState {
  const picker = state.picker;
  return picker.kind === "closed"
    ? state
    : { ...state, picker: { ...picker, batch: change(picker.batch) } };
}

function changeBatchStart(state: AppState, change: (start: BatchStart) => BatchStart): AppState {
  const picker = state.picker;
  return picker.kind === "closed"
    ? state
    : { ...state, picker: { ...picker, starting: change(picker.starting) } };
}

function countBatchRows(state: AppState): number {
  const picker = state.picker;
  if (picker.kind === "closed" || picker.batch.kind === "closed") {
    return 0;
  }
  const batch = findBatch(state.batches, picker.batch.name);
  return batch === null ? 0 : filterRepos(batch, picker.batch.filter, state.workspaces).length;
}

function attachBatchSession(state: AppState, attach: Attach): AppState {
  return { ...attachSent(state, attach), picker: CLOSED };
}

function pickAdded(state: AppState): AppState {
  const picker = state.picker;
  if (
    picker.kind === "closed" ||
    picker.adding.kind !== "path" ||
    picker.explorer.kind === "open"
  ) {
    return state;
  }
  const entry = findAddedWorkspace(state.workspaces, picker.adding.path);
  return entry === null ? state : openSessions(state, entry.id);
}

function failClone(state: AppState, url: string, message: string): AppState {
  const cloning = dropClone(state.cloning, url);
  const picker = state.picker;
  if (picker.kind === "closed" || picker.adding.kind !== "url" || picker.adding.url !== url) {
    return { ...state, cloning };
  }
  return { ...state, cloning, picker: { ...picker, note: message, adding: NOT_ADDING } };
}

function changeExplorer(state: AppState, change: (explorer: Explorer) => Explorer): AppState {
  const picker = state.picker;
  return picker.kind === "closed"
    ? state
    : { ...state, picker: { ...picker, explorer: change(picker.explorer) } };
}

function openExplorer(state: AppState): AppState {
  return changeExplorer(state, () => EXPLORER_OPENED);
}

function acceptAdd(state: AppState, added: Added): AppState {
  const picker = state.picker;
  if (picker.kind === "closed" || picker.explorer.kind === "closed") {
    return state;
  }
  return pickAdded({ ...state, picker: { ...picker, explorer: EXPLORER_CLOSED, adding: added } });
}

function serveSessions(picker: SessionsPicker, workspaces: readonly Workspace[]): SessionsPicker {
  if (picker.kind === "closed" || findById(workspaces, picker.workspace) !== null) {
    return picker;
  }
  return SESSIONS_CLOSED;
}

function keepWithin(index: number, rows: number): number {
  return Math.max(0, Math.min(index, rows - 1));
}

function applySnapshot(
  workspaces: readonly Workspace[],
  workspace: string | null,
  snapshot: Snapshot,
): readonly Workspace[] {
  return workspaces.map((entry) =>
    entry.id === workspace ? showWorkspace(entry, snapshot) : entry,
  );
}

function showWorkspace(entry: Workspace, snapshot: Snapshot): Workspace {
  const sessions =
    snapshot.active === true ? activateIn(entry.sessions, snapshot.session.id) : entry.sessions;
  return { ...entry, readOnly: snapshot.read_only ?? entry.readOnly, sessions };
}

function activateIn(sessions: readonly SessionSummary[], session: string): SessionSummary[] {
  return sessions.map((summary) => ({ ...summary, active: summary.id === session }));
}

function keepActivation(
  activation: ActivationOffer | null,
  snapshot: Snapshot,
): ActivationOffer | null {
  const kept = activation?.session === snapshot.session.id && snapshot.active !== true;
  return kept ? activation : null;
}

function keepHeldBack(heldBack: string | null, snapshot: Snapshot): string | null {
  return heldBack === snapshot.session.id && snapshot.active !== true ? heldBack : null;
}

function findActivation(state: AppState): ActivationOffer | null {
  const { session } = state.place;
  const sessions = listPlaceSessions(state);
  const active = activeSession(sessions);
  if (session === null || active === null || !isReadOnly(sessions, session)) {
    return null;
  }
  const viewed = viewedName(state.place, state.workspaces);
  return offerActivation(session, viewed, active.name, runningWords(sessions));
}

function offerPicked(state: AppState): AppState {
  const activation = findActivation(state);
  const running = activation !== null && runningWords(listPlaceSessions(state)) !== null;
  return { ...state, activation, heldBack: running ? activation.session : null };
}

function followHeldBack(state: AppState): AppState {
  const { heldBack } = state;
  if (heldBack === null) {
    return state;
  }
  const open = findTurnedIdle(listPlaceSessions(state), heldBack);
  return open === null
    ? state
    : { ...state, activation: offerIdleNow(heldBack, open), heldBack: null };
}

function listPlaceSessions(state: AppState): readonly SessionSummary[] {
  return listSessions(state.workspaces, state.place.workspace ?? "");
}

function isOnWorkspace(state: AppState, envelope: EventEnvelope): boolean {
  return state.place.workspace !== null && envelope.workspace === state.place.workspace;
}

function claimWorkspace(state: AppState): AppState {
  const workspaces = state.workspaces.map((entry) =>
    entry.id === state.place.workspace ? { ...entry, readOnly: false } : entry,
  );
  return { ...state, workspaces, takeover: NO_TAKEOVER };
}

function resetRolePaging(
  snapshot: Snapshot,
  layout: Layout,
  entries: readonly Entry[],
): Readonly<Record<string, Paging>> {
  const paging = readPaging(snapshot);
  const session = snapshot.session.id;
  return Object.fromEntries(
    Object.keys(conversationLanes(layout.agents)).map((role) => [
      role,
      reopenPaging(paging, session, findOldestSeq(entries, role)),
    ]),
  );
}

function viewing(
  state: AppState,
  snapshot: Snapshot,
  workspace: string | null,
  at: number,
): AppState {
  const place = viewPlace(state.place, snapshot, workspace);
  const workspaces = applySnapshot(state.workspaces, place.workspace, snapshot);
  const layout = computeLayout({ ...state, place, workspaces });
  const conversation = buildConversation(snapshot, at, state.conversation, layout);
  const tabs = { ...state.tabs, unread: [] };
  const shown = {
    place,
    conversation,
    tabs,
    browsing: NO_BROWSING,
    paging: readPaging(snapshot),
    rolePaging: resetRolePaging(snapshot, layout, conversation.entries),
    latePages: countLatePages(state, snapshot.session.id),
    detail: DETAIL_CLOSED,
    selected: withoutDetail(state.selected),
    prompt: { ...state.prompt, answering: {} },
    taskList: keepTaskList(state.taskList, conversation.tasks),
    flow: state.flow,
    agentsPane: readAgentsPane(snapshot.agents),
    why: null,
    ...readHolds(snapshot),
    ...keepHeld(state, snapshot, place),
    halt: readHalt(snapshot.storage_halt),
    review: snapshot.review ?? null,
    ...readSpent(snapshot),
    editor: null,
    roleSettings: { ...snapshot.role_settings, [PLANNER]: snapshot.settings },
    modelChoices: snapshot.model_choices,
    modelIds: snapshot.model_ids ?? {},
    depth: readDepth(
      snapshot.planner_depth,
      snapshot.planner_depth_in_effect,
      snapshot.planner_depth_default,
    ),
    settingsPicker: SETTINGS_CLOSED,
    workspaces,
    activation: keepActivation(state.activation, snapshot),
    heldBack: keepHeldBack(state.heldBack, snapshot),
    takeover: followOffer(snapshot.ownership_offered === true),
  };
  if (!isAwaiting(state.place)) {
    return { ...state, ...shown };
  }
  return { ...state, ...shown, picker: CLOSED, sessions: SESSIONS_CLOSED };
}

function openPicker(state: AppState): AppState {
  const picker = state.picker.kind === "closed" ? OPENED : state.picker;
  return { ...state, picker, sessions: SESSIONS_CLOSED };
}

function movePicker(state: AppState, by: number): AppState {
  const picker = state.picker;
  return picker.kind === "closed" ? state : highlightPicker(state, picker.highlighted + by);
}

function highlightPicker(state: AppState, index: number): AppState {
  const picker = state.picker;
  if (picker.kind === "closed") {
    return state;
  }
  return {
    ...state,
    picker: { ...picker, highlighted: keepWithin(index, countPickerRows(state)) },
  };
}

function closePicker(state: AppState): AppState {
  return state.place.workspace === null ? state : { ...state, picker: CLOSED };
}

function notePicker(state: AppState, note: string | null): AppState {
  return state.picker.kind === "open" ? { ...state, picker: { ...state.picker, note } } : state;
}

function placeRefusal(state: AppState, message: string): AppState {
  if (state.place.workspace !== null) {
    return { ...state, conversation: showRefusal(state.conversation, message) };
  }
  if (state.picker.kind === "open") {
    return notePicker(state, message);
  }
  if (state.sessions.kind === "open") {
    return { ...state, sessions: { ...state.sessions, note: message } };
  }
  return { ...state, toasts: addToast(state.toasts, { message, severity: "warning" }) };
}

function askPicker(state: AppState, removing: Removing): AppState {
  return state.picker.kind === "open" ? { ...state, picker: { ...state.picker, removing } } : state;
}

function attachSent(state: AppState, attach: Attach): AppState {
  const picker = state.picker.kind === "open" ? { ...state.picker, note: null } : state.picker;
  return { ...state, place: placeAttaching(state.place, attach), picker, navNote: null };
}

function openSessions(state: AppState, workspace: string): AppState {
  const shown = state.sessions;
  if (shown.kind === "open" && shown.workspace === workspace) {
    return { ...state, picker: CLOSED };
  }
  const startup = state.place.session === null;
  return { ...state, picker: CLOSED, sessions: sessionsAt(workspace, startup, null) };
}

function sessionsAt(workspace: string, startup: boolean, note: string | null): SessionsPicker {
  return {
    kind: "open",
    workspace,
    startup,
    highlighted: 0,
    note,
    box: SESSIONS_LIST,
  };
}

function moveSessions(state: AppState, by: number): AppState {
  const shown = state.sessions;
  return shown.kind === "closed" ? state : highlightSessions(state, shown.highlighted + by);
}

function highlightSessions(state: AppState, index: number): AppState {
  const shown = state.sessions;
  if (shown.kind === "closed") {
    return state;
  }
  const rows = listSessions(state.workspaces, shown.workspace).length + 1;
  return { ...state, sessions: { ...shown, highlighted: keepWithin(index, rows) } };
}

function sessionsBack(state: AppState): AppState {
  const shown = state.sessions;
  if (shown.kind === "closed") {
    return state;
  }
  if (shown.box.kind === "naming" || shown.box.kind === "renaming") {
    return { ...state, sessions: { ...shown, box: SESSIONS_LIST } };
  }
  return shown.startup ? openPicker(state) : { ...state, sessions: SESSIONS_CLOSED };
}

function startNaming(state: AppState): AppState {
  const shown = state.sessions;
  if (shown.kind === "closed") {
    return state;
  }
  return { ...state, sessions: { ...shown, box: { kind: "naming", text: "" } } };
}

function nameSessions(state: AppState, text: string): AppState {
  const shown = state.sessions;
  if (shown.kind === "closed") {
    return state;
  }
  const box = fillName(shown.box, text);
  return box === shown.box ? state : { ...state, sessions: { ...shown, box } };
}

function fillName(box: SessionsBox, text: string): SessionsBox {
  return box.kind === "naming" || box.kind === "renaming" ? { ...box, text } : box;
}

function showSessionsBox(state: AppState, box: SessionsBox): AppState {
  const shown = state.sessions;
  if (shown.kind === "closed") {
    return state;
  }
  return { ...state, sessions: { ...shown, box, note: null } };
}

function refuseChange(state: AppState, workspace: string, why: string): AppState {
  const shown = state.sessions;
  if (shown.kind === "closed" || shown.workspace !== workspace) {
    return state;
  }
  return { ...state, sessions: { ...shown, note: why } };
}

function refusePick(state: AppState, workspace: string, startup: boolean, why: string): AppState {
  const shown = state.sessions;
  const kept = shown.kind === "open" && shown.workspace === workspace;
  const sessions = kept
    ? { ...shown, note: why, box: SESSIONS_LIST }
    : sessionsAt(workspace, startup, why);
  return { ...state, place: refusePlace(state.place), picker: CLOSED, sessions };
}

function startAskingLost(state: AppState): AppState {
  const down = state.link?.kind === "reconnecting";
  return down && state.asking === "nothing" ? { ...state, asking: "lost" } : state;
}

function listTasks(
  state: AppState,
  step: (list: TaskList, shown: readonly TaskState[], tab: TaskTab | null) => TaskList,
): AppState {
  const tab = findViewTab(state.panelView);
  return { ...state, taskList: step(state.taskList, listShownTasks(state), tab) };
}

function showPanelView(state: AppState, view: PanelView): AppState {
  if (view === state.panelView) {
    return state;
  }
  const widened = { ...state, panelView: view, taskList: narrowTaskList(state.taskList, null) };
  const shown = listTasks(widened, fitTaskListToTab);
  const hidden =
    isSidebarWindow(state.selected) && !listPanelWindows(view).includes(state.selected);
  if (!hidden) {
    return shown;
  }
  return {
    ...shown,
    selected: findCentreWindow(state),
    taskList: leaveTaskList(shown.taskList),
    agentsPane: leaveAgents(state.agentsPane),
  };
}

function toggleSidebar(state: AppState): AppState {
  return state.sidebar === "hidden" ? { ...state, sidebar: "shown" } : hideSidebar(state);
}

function hideSidebar(state: AppState): AppState {
  if (state.sidebar === "hidden") {
    return state;
  }
  const selected = isSidebarWindow(state.selected) ? findCentreWindow(state) : state.selected;
  return {
    ...state,
    sidebar: "hidden",
    selected,
    taskList: leaveTaskList(state.taskList),
    agentsPane: leaveAgents(state.agentsPane),
  };
}

function clickTaskRow(state: AppState, id: string): AppState {
  const selected = selectWindow(state, "tasks");
  return { ...selected, taskList: clickTask(selected.taskList, id) };
}

function pickTaskRow(state: AppState, id: string): AppState {
  const active = state.selected === "tasks" && state.taskList.focus === "active";
  const clicked = clickTaskRow(state, id);
  return active ? openEditor(clicked, id === NEW_TASK_ROW ? null : id) : clicked;
}

function clickAgentRow(state: AppState, id: string): AppState {
  const selected = selectWindow(state, "agents");
  return { ...selected, agentsPane: clickAgent(selected.agentsPane, id) };
}

function holdList(state: AppState): AppState {
  const taskList = holdTaskList(state.taskList);
  return taskList === state.taskList ? state : { ...state, taskList };
}

function cycleLane(state: AppState): AppState {
  const present = listLanesPresent(listTabTasks(state), findRoleLanes(state));
  return {
    ...state,
    taskList: narrowTaskList(state.taskList, stepLane(state.taskList.lane, present)),
  };
}

function findCentreWindow(state: AppState): WindowName {
  return state.flow.view === "flow" ? "flow" : "conversation";
}

function showCentre(state: AppState, view: CentreView): AppState {
  if (view === state.flow.view) {
    return state;
  }
  return view === "flow" ? openFlow(state) : closeFlow(state);
}

function openFlow(state: AppState): AppState {
  const closed = closeDetail(state);
  return {
    ...closed,
    selected: isSidebarWindow(closed.selected) ? closed.selected : "flow",
    browsing: leave(closed.browsing),
    flow: { ...state.flow, view: "flow" },
    heldPlace: showCardModal(state.heldPlace),
  };
}

export type SelectionSource = Pick<AppState, "conversation" | "taskList" | "flow" | "selected">;

/** The task list's highlight is the one owner of Flow's selection. */
export function findFlowSelection(
  state: Pick<SelectionSource, "conversation" | "taskList">,
): string | null {
  const highlighted = state.taskList.highlighted;
  return state.conversation.tasks.some((task) => task.id === highlighted) ? highlighted : null;
}

export function findFlowItem(
  state: Pick<SelectionSource, "conversation" | "taskList" | "flow">,
): string | null {
  return isFoldChosen(state.flow) ? LANDED_SPOKE : findFlowSelection(state);
}

export function findMarkedTaskRow(state: SelectionSource): string | null {
  if (state.selected === "tasks" && state.taskList.focus === "active") {
    return state.taskList.highlighted;
  }
  return state.flow.view === "flow" && findFlowItem(state) !== LANDED_SPOKE
    ? findFlowSelection(state)
    : null;
}

function showCardModal(place: HeldPlace | null): HeldPlace | null {
  return place?.show === "card" ? { ...place, show: "card and modal" } : place;
}

function closeFlow(state: AppState): AppState {
  const shown = {
    ...state,
    flow: { ...state.flow, view: "conversation" as const },
    selected: state.selected === "flow" ? "conversation" : state.selected,
  } satisfies AppState;
  const header = findTaskHeader(listShownEntries(shown), findFlowSelection(state));
  return header === null
    ? shown
    : { ...shown, browsing: markEntry(shown.browsing, findShownKey(shown), header) };
}

function findTaskHeader(entries: readonly Entry[], id: string | null): number | null {
  return id === null ? null : (entries.findLast((entry) => entry.task === id)?.id ?? null);
}

export const WEBGL_LOST = "3D stopped: the browser lost WebGL.";

function chooseDimension(state: AppState, dimension: FlowDimension): AppState {
  if (dimension === "3d" && state.flow.webgl === "missing") {
    return state;
  }
  return { ...state, flow: { ...state.flow, dimension } };
}

function loseWebgl(state: AppState): AppState {
  return {
    ...chooseDimension(state, "2d"),
    toasts: addToast(state.toasts, { message: WEBGL_LOST, severity: "warning" }),
  };
}

function moveFlowSelection(state: AppState, by: 1 | -1): AppState {
  const order = orderFlow(readFlowSource(state));
  const id = stepFlowItem(order, findFlowItem(state), by);
  if (id === LANDED_SPOKE) {
    return chooseFold(state, "selected");
  }
  return id === null ? state : selectFlowTask(state, id);
}

function chooseFold(state: AppState, show: FoldShow): AppState {
  return { ...state, flow: { ...state.flow, fold: show } };
}

function selectFlowItem(state: AppState, id: string): AppState {
  return id === LANDED_SPOKE
    ? chooseFold({ ...state, sidebar: "shown" }, "open")
    : selectFlowTask(state, id);
}

function selectFlowTask(state: AppState, id: string): AppState {
  const task = findById(state.conversation.tasks, id);
  if (task === null) {
    return state;
  }
  const shown = showPanelView(state, findTaskTab(task));
  const listed = listShownTasks(shown).some((each) => each.id === id);
  const taskList = listed ? shown.taskList : narrowTaskList(shown.taskList, null);
  return {
    ...shown,
    flow: { ...shown.flow, fold: null },
    taskList: { ...taskList, highlighted: id },
  };
}

function enterFlow(state: AppState): AppState {
  if (findFlowItem(state) === LANDED_SPOKE) {
    return chooseFold({ ...state, sidebar: "shown" }, "open");
  }
  const id = findFlowSelection(state);
  if (id === null) {
    return state;
  }
  const selected = selectFlowTask({ ...state, sidebar: "shown" }, id);
  return { ...selected, taskList: holdTaskList(selected.taskList) };
}

function openWhy(state: AppState): AppState {
  const highlighted = state.taskList.highlighted;
  const task = findById(listShownTasks(state), highlighted);
  return task !== null && isExplained(task) ? { ...state, why: task } : state;
}

function clickWhy(state: AppState, id: string): AppState {
  return openWhy(clickTaskRow(state, id));
}

function openEditor(state: AppState, taskId: string | null): AppState {
  if (taskId === null) {
    return showEditor(state, null, null);
  }
  const current = findById(state.conversation.tasks, taskId);
  if (current === null) {
    return state;
  }
  const refusal = findEditRefusal(current);
  if (refusal !== null) {
    return { ...state, taskList: noteTaskList(state.taskList, refusal.message) };
  }
  return showEditor(state, taskId, current.task);
}

function showEditor(state: AppState, taskId: string | null, task: TaskSpec | null): AppState {
  const openings = state.openings + 1;
  const settings = findRoleSettings(state, findPromptSeat(state).name);
  const editor = openTaskEditor(openings, taskId, task, settings);
  return { ...state, editor, openings, taskList: noteTaskList(state.taskList, null) };
}

function editEditor(
  state: AppState,
  edit: (editor: TaskEditor) => TaskEditor | null,
  opening: number | null = null,
): AppState {
  const editor = state.editor;
  if (editor === null || (opening !== null && editor.opening !== opening)) {
    return state;
  }
  return { ...state, editor: edit(editor) };
}

function noteOpening(state: AppState, opening: number, note: string | null): AppState {
  if (state.editor?.opening === opening) {
    return editEditor(state, (editor) => noteEditor(editor, note), opening);
  }
  return note === null ? state : { ...state, taskList: noteTaskList(state.taskList, note) };
}

export function listWorkspaceAgents(state: AppState): readonly AgentEntry[] {
  return computeLayout(state).agents;
}

export function decideEditorSave(state: AppState): Saving | null {
  const editor = state.editor;
  if (editor === null || editor.stage === "saving") {
    return null;
  }
  return decideSave(editor, state.conversation.tasks);
}

export function decideAccept(state: AppState, id: string): AcceptTask | null {
  const task = findById(listShownTasks(state), id);
  return task !== null && isAcceptable(task) ? { type: "accept_task", task_id: id } : null;
}

type Handlers = {
  readonly [Kind in AppEvent["kind"]]: (
    state: AppState,
    event: Extract<AppEvent, { kind: Kind }>,
  ) => AppState;
};

const HANDLERS: Handlers = {
  linkChanged: (state, { state: link }) => moveLink(state, link),
  received: (state, { envelope, at }) => receive(state, envelope, at),
  lostDue: startAskingLost,
  keptTrying: (state) => ({ ...state, asking: "nothing" }),
  disconnected: (state) => ({ ...state, page: "disconnected", asking: "nothing" }),
  reconnected: (state) => ({
    ...INITIAL_STATE,
    generation: state.generation + 1,
    flow: {
      ...NO_FLOW,
      dimension: state.flow.dimension,
      webgl: state.flow.webgl,
      window: state.flow.window,
    },
    navMode: state.navMode,
  }),
  pickerOpened: openPicker,
  pickerMoved: (state, { by }) => movePicker(state, by),
  pickerHighlighted: (state, { index }) => highlightPicker(state, index),
  pickerClosed: closePicker,
  pickerNoted: (state, { note }) => notePicker(state, note),
  removeAsked: (state, { workspace }) => askPicker(state, { kind: "asking", workspace }),
  removeAnswered: (state) => askPicker(state, NOT_REMOVING),
  batchOpened: (state, { name }) => changeBatchView(state, () => openBatchView(name)),
  batchMoved: (state, { by }) =>
    changeBatchView(state, (view) => moveBatchView(view, by, countBatchRows(state))),
  batchHighlighted: (state, { index }) =>
    changeBatchView(state, (view) => highlightBatchView(view, index, countBatchRows(state))),
  batchChipPressed: (state, { chip }) =>
    changeBatchView(state, (view) => pressBatchChip(view, chip)),
  batchFilterTyped: (state, { text }) =>
    changeBatchView(state, (view) => filterBatchView(view, text)),
  batchNoted: (state, { note }) => changeBatchView(state, (view) => noteBatchView(view, note)),
  batchAsked: (state, { asking }) => changeBatchView(state, (view) => askBatchView(view, asking)),
  batchClosed: (state) => changeBatchView(state, () => BATCH_CLOSED),
  batchAttached: (state, { attach }) => attachBatchSession(state, attach),
  batchStartOpened: (state) => changeBatchStart(state, () => START_OPENED),
  batchFilesChosen: (state, { chosen }) =>
    changeBatchStart(state, (start) => chooseFiles(start, chosen)),
  batchStartNoted: (state, { note }) => changeBatchStart(state, (start) => noteStart(start, note)),
  batchStartClosed: (state) => changeBatchStart(state, () => START_CLOSED),
  toastDismissed: (state, { id }) => ({ ...state, toasts: dismissToast(state.toasts, id) }),
  toastShown: (state, { toast }) => ({ ...state, toasts: addToast(state.toasts, toast) }),
  explorerOpened: openExplorer,
  explorerAsked: (state, { path }) =>
    changeExplorer(state, (explorer) => askListing(explorer, path)),
  explorerListed: (state) => changeExplorer(state, acceptListing),
  explorerRefused: (state, { why }) =>
    changeExplorer(state, (explorer) => refuseListing(explorer, why)),
  explorerMoved: (state, { by }) => changeExplorer(state, (explorer) => moveExplorer(explorer, by)),
  explorerHighlighted: (state, { index }) =>
    changeExplorer(state, (explorer) => highlightExplorer(explorer, index)),
  explorerHiddenToggled: (state) => changeExplorer(state, toggleHidden),
  explorerTyped: (state, { text }) =>
    changeExplorer(state, (explorer) => writeField(explorer, text)),
  explorerFocused: (state, { focus }) =>
    changeExplorer(state, (explorer) => focusExplorer(explorer, focus)),
  explorerCompleted: (state, { listing, parent }) =>
    changeExplorer(state, (explorer) => completeField(explorer, listing, parent)),
  explorerCompletionAsked: (state, { parent, request }) =>
    changeExplorer(state, (explorer) => askCompletion(explorer, parent, request)),
  explorerCompletionAccepted: (state, { request }) =>
    changeExplorer(state, (explorer) => acceptCompletion(explorer, request)),
  explorerCompletionRefused: (state, { request, why }) =>
    changeExplorer(state, (explorer) => refuseCompletion(explorer, request, why)),
  explorerNoted: (state, { place, note }) =>
    changeExplorer(state, (explorer) => noteExplorer(explorer, place, note)),
  explorerAdded: (state, { added }) => acceptAdd(state, added),
  explorerClosed: (state) => changeExplorer(state, () => EXPLORER_CLOSED),
  attachSent: (state, { attach }) => attachSent(state, attach),
  startSent: (state, { workspace }) => ({
    ...state,
    place: placeStarting(state.place, workspace),
    navNote: null,
  }),
  sessionsOpened: (state, { workspace }) => openSessions(state, workspace),
  sessionsMoved: (state, { by }) => moveSessions(state, by),
  sessionsHighlighted: (state, { index }) => highlightSessions(state, index),
  sessionsBack,
  sessionsClosed: (state) => ({ ...state, sessions: SESSIONS_CLOSED }),
  tabShown: (state, { key }) => showTabs(state, showTab(state.tabs, key)),
  tabCycled: (state, { by }) => showTabs(state, cycleTab(state.tabs, listTabs(state), by)),
  conversationsCycled: (state) => showTabs(state, cycleConversations(state.tabs, listTabs(state))),
  thinkingToggled: toggleThinkingShown,
  windowSelected: (state, { window }) => selectWindow(state, window),
  detailActivated: activateDetail,
  detailEscaped: escapeDetail,
  detailClosed: closeDetail,
  detailNoted: (state, { note }) => noteDetail(state, note),
  promptTyped: (state, { text }) => ({ ...state, prompt: { ...state.prompt, text } }),
  promptNoted: (state, { note }) => ({ ...state, prompt: { ...state.prompt, note } }),
  promptAccepted: (state, { text, files }) => ({
    ...state,
    prompt: acceptPrompt(state.prompt, text, files),
  }),
  promptFilesAttached: (state, { files, note }) => attachReadFiles(state, files, note),
  promptFileRemoved: (state, { index }) => ({ ...state, prompt: removeFile(state.prompt, index) }),
  laneMarked: (state, { lane, busy }) => ({
    ...state,
    conversation: markBusy(state.conversation, lane, busy),
  }),
  sidebarToggled: toggleSidebar,
  panelViewShown: (state, { view }) => showPanelView(state, view),
  windowNarrowed: hideSidebar,
  navModeChosen: (state, { mode }) => ({ ...state, navMode: mode }),
  taskListEntered: (state) =>
    listTasks(state, (list, shown, tab) => enterTaskList(list, shown, tab)),
  taskListEscaped: (state) => ({ ...state, taskList: escapeTaskList(state.taskList) }),
  taskMoved: (state, { by }) =>
    listTasks(state, (list, shown, tab) => moveTaskHighlight(list, shown, by, tab)),
  taskClicked: (state, { id }) => clickTaskRow(state, id),
  taskPicked: (state, { id }) => pickTaskRow(state, id),
  taskListHeld: holdList,
  centreShown: (state, { view }) => showCentre(state, view),
  flowTabShown: (state, { tab }) => ({ ...state, flow: { ...state.flow, tab, fold: null } }),
  flowFiltered: (state, { filter }) => ({ ...state, flow: { ...state.flow, filter } }),
  flowMoved: (state, { by }) => moveFlowSelection(state, by),
  flowSelected: (state, { id }) => selectFlowItem(state, id),
  flowEntered: enterFlow,
  flowDimensionChosen: (state, { dimension }) => chooseDimension(state, dimension),
  flowWindowChosen: (state, { window }) => ({
    ...state,
    flow: { ...state.flow, window, fold: null },
  }),
  flowWebglLost: loseWebgl,
  laneCycled: cycleLane,
  agentsEntered: (state) => ({ ...state, agentsPane: enterAgents(state.agentsPane) }),
  agentsEscaped: (state) => ({ ...state, agentsPane: leaveAgents(state.agentsPane) }),
  agentMoved: (state, { by }) => ({
    ...state,
    agentsPane: moveAgentHighlight(state.agentsPane, by),
  }),
  agentClicked: (state, { id }) => clickAgentRow(state, id),
  whyOpened: openWhy,
  whyClicked: (state, { id }) => clickWhy(state, id),
  whyClosed: (state) => ({ ...state, why: null }),
  taskListNoted: (state, { note }) => ({ ...state, taskList: noteTaskList(state.taskList, note) }),
  editorOpened: (state, { taskId }) => openEditor(state, taskId),
  editorTyped: (state, { field, text }) =>
    editEditor(state, (editor) => typeInEditor(editor, field, text)),
  editorRolePicked: (state, { role }) =>
    editEditor(state, (editor) => pickEditorRole(editor, listWorkspaceAgents(state), role)),
  editorSettingPicked: (state, { pick }) =>
    editEditor(state, (editor) => pickEditorSetting(editor, pick)),
  editorNoted: (state, { opening, note }) => noteOpening(state, opening, note),
  editorSent: (state, { opening }) => editEditor(state, sendEditor, opening),
  editorSaved: (state, { opening }) => editEditor(state, () => null, opening),
  editorClosed: (state) => ({ ...state, editor: null }),
  conversationEntered: enterConversation,
  conversationEscaped: escapeConversation,
  markMoved: (state, { by }) =>
    expandMarkedGroup({
      ...state,
      browsing: moveMark(state.browsing, findShownKey(state), listBrowsedEntries(state), by),
    }),
  entryMarked: (state, { id }) => clickEntry(state, id),
  entryToggled: (state, { id }) => toggleEntryById(state, id),
  groupToggled: (state, { id }) => toggleGroupById(state, id),
  earlierAsked: (state, { role }) => changePaging(state, role, askEarlier),
  earlierRefused: (state, { role, why, generation }) => refuseEarlier(state, role, why, generation),
  confirmOpened: (state, { confirm }) => ({ ...state, confirm }),
  confirmClosed: (state) => ({ ...state, confirm: null }),
  activationAsked: (state) => ({ ...state, activation: findActivation(state) }),
  pickViewed: offerPicked,
  activationClosed: (state) => ({ ...state, activation: null }),
  takeoverAnswered: (state) => ({ ...state, takeover: answerTakeover(state.takeover) }),
  takeoverRefused: (state) => ({ ...state, takeover: refuseTakeover(state.takeover) }),
  heldDecided: (state, { key }) => ({ ...state, held: dropHeld(state.held, key) }),
  heldPlaced: (state, { key, ratio }) => placeArrived(state, key, ratio),
  spendingOpened: (state) => ({ ...state, spending: "open" }),
  spendingClosed: (state) => ({ ...state, spending: "closed" }),
  shortcutsOpened: (state) => ({ ...state, shortcuts: { kind: "open", filter: "" } }),
  shortcutsClosed: (state) => ({ ...state, shortcuts: SHORTCUTS_CLOSED }),
  shortcutsFiltered: (state, { filter }) => ({
    ...state,
    shortcuts: filterShortcuts(state.shortcuts, filter),
  }),
  settingsOpened: (state, { picker }) => ({
    ...state,
    settingsPicker: openSettings(state, picker, findPromptSeat(state).name),
  }),
  settingsMoved: (state, { by }) => ({
    ...state,
    settingsPicker: moveSettings(state, state.settingsPicker, by),
  }),
  settingsHighlighted: (state, { index }) => ({
    ...state,
    settingsPicker: highlightSettings(state, state.settingsPicker, index),
  }),
  settingsClosed: (state) => ({ ...state, settingsPicker: SETTINGS_CLOSED }),
  refusalShown: (state, { message }) => placeRefusal(state, message),
  haltClosed: (state) => ({ ...state, halt: closeHaltModal(state.halt) }),
  haltLifted: (state) => ({ ...state, halt: NOT_HALTED }),
  reportsOpened: (state) => ({ ...state, reports: openReports(state.reports) }),
  reportsMoved: (state, { by }) => ({ ...state, reports: moveReports(state.reports, by) }),
  reportsHighlighted: (state, { index }) => ({
    ...state,
    reports: highlightReports(state.reports, index),
  }),
  reportsBack: (state) => ({ ...state, reports: stepBackReports(state.reports) }),
  reportDeleteAsked: (state) => ({ ...state, reports: askDeleteReport(state.reports) }),
  reportDeleteAnswered: (state) => ({ ...state, reports: showReportsList(state.reports) }),
  reportDeleted: (state, { id }) => ({ ...state, reports: dropReport(state.reports, id) }),
  reportNoted: (state, { note }) => ({ ...state, reports: noteReport(state.reports, note) }),
  namingStarted: (state) => startNaming(state),
  renameStarted: (state, { session, name }) =>
    showSessionsBox(state, { kind: "renaming", session, text: name }),
  deleteAsked: (state, { session, name }) =>
    showSessionsBox(state, { kind: "deleting", session, name }),
  deleteAnswered: (state) => showSessionsBox(state, SESSIONS_LIST),
  changeRefused: (state, { workspace, why }) => refuseChange(state, workspace, why),
  nameTyped: (state, { text }) => nameSessions(state, text),
  pickRefused: (state, { workspace, startup, why }) => refusePick(state, workspace, startup, why),
  navRefused: (state, { why }) => ({ ...state, place: refusePlace(state.place), navNote: why }),
  navCleared: (state) => ({ ...state, navNote: null }),
};

export function reduce(state: AppState, event: AppEvent): AppState {
  const handle = HANDLERS[event.kind] as (state: AppState, event: AppEvent) => AppState;
  return placeUnseen(leaveNavNote(state, leaveFold(state, handle(state, event))));
}

function leaveFold(state: AppState, next: AppState): AppState {
  const moved =
    next.taskList.highlighted !== state.taskList.highlighted ||
    next.flow.filter !== state.flow.filter;
  return moved && next.flow.fold !== null ? { ...next, flow: { ...next.flow, fold: null } } : next;
}

function leaveNavNote(state: AppState, next: AppState): AppState {
  const moved = next.place.workspace !== state.place.workspace;
  return moved && next.navNote !== null ? { ...next, navNote: null } : next;
}

export function findLostSince(state: AppState): number | null {
  const link = state.link;
  return state.page === "live" && link?.kind === "reconnecting" ? link.since : null;
}
