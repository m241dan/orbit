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

/** A workspace the control plane serves, as the app lists it. */
export interface Workspace {
  readonly id: string;
  readonly label: string;
  /** Where it is on the control plane's host, if it has a place. */
  readonly path: string | null;
  /** Whether another orbit owns its repository. */
  readonly readOnly: boolean;
  /** Whether it's a clone orbit made, which purging it deletes. */
  readonly managed: boolean;
  readonly sessions: readonly SessionSummary[];
  /** The agents of its enabled roles, whose conversational ones each have a tab. */
  readonly agents: readonly AgentEntry[];
  /** The skills its project's `[[skills]]` entries map, which every task's agent gets. */
  readonly mappedSkills: readonly string[];
}

/**
 * What the workspace picker awaits of an add accepted: nothing, the workspace added at `path` to
 * be listed, to pick it, or the clone of `url` to end, to say why if it fails.
 */
export type Adding = { readonly kind: "nothing" } | Added;

/** The workspace picker awaiting no add. */
export const NOT_ADDING: Adding = { kind: "nothing" };

/** What the workspace picker asks over its list: nothing, or whether to stop serving `workspace`. */
export type Removing =
  | { readonly kind: "nothing" }
  | { readonly kind: "asking"; readonly workspace: Workspace };

/** The workspace picker asking nothing. */
export const NOT_REMOVING: Removing = { kind: "nothing" };

/**
 * The workspace picker: closed, or open with the row `highlighted`, the `note` under its list,
 * such as why picking was refused, the `explorer` over it, what it awaits of an add, its
 * `adding`, what it asks of a removal, its `removing`, the `batch` view over it, and the dialog
 * `starting` a batch from files over it.
 */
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

/** The workspace picker while it's open. */
export type OpenPicker = Extract<Picker, { kind: "open" }>;

const CLOSED: Picker = { kind: "closed" };
/** The workspace picker as it opens, its first row highlighted. */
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

/**
 * What the session picker shows over its list: nothing, the name box with `text` typed, naming
 * a new session or renaming the session `session`, or the confirmation asking whether to delete
 * the session `session`, called `name`.
 */
export type SessionsBox =
  | { readonly kind: "list" }
  | { readonly kind: "naming"; readonly text: string }
  | { readonly kind: "renaming"; readonly session: string; readonly text: string }
  | { readonly kind: "deleting"; readonly session: string; readonly name: string };

/** The session picker showing just its list. */
export const SESSIONS_LIST: SessionsBox = { kind: "list" };

/**
 * The session picker: closed, or open on the workspace `workspace`, as at `startup` while the
 * app views no session yet, with the row `highlighted`, the `note` under its list, such as why
 * a pick was refused, and what it shows over its list, its `box`.
 */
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

/** The session picker while it's open. */
export type OpenSessionsPicker = Extract<SessionsPicker, { kind: "open" }>;

const SESSIONS_CLOSED: SessionsPicker = { kind: "closed" };

/** Whether the breakdown of usage by role shows. */
export type Spending = "open" | "closed";

/** The sheet of keyboard shortcuts `?` opens: closed, or open with its filter box's text. */
export type Shortcuts =
  | { readonly kind: "closed" }
  | { readonly kind: "open"; readonly filter: string };

const SHORTCUTS_CLOSED: Shortcuts = { kind: "closed" };

/** The sheet `shortcuts` with `filter` in its filter box, if it's open; a closed sheet stays closed. */
function filterShortcuts(shortcuts: Shortcuts, filter: string): Shortcuts {
  return shortcuts.kind === "open" ? { kind: "open", filter } : shortcuts;
}

/** What the app asks of the user while the link is down: nothing, or whether to keep trying. */
export type Asking = "nothing" | "lost" | "stopped";

/** Which page shows: the app, or the one saying the user disconnected. */
export type Page = "live" | "disconnected";

export type { Sidebar, WindowName } from "../view/windows";

/**
 * The conversation's detail pane: closed, or open on the entry the conversation marks, with its
 * `focus`, active while `j`/`k` scroll it, and the `note` copying left, if any.
 */
export type DetailPane =
  | { readonly kind: "closed" }
  | { readonly kind: "open"; readonly focus: Focus; readonly note: string | null };

const DETAIL_CLOSED: DetailPane = { kind: "closed" };
const DETAIL_OPENED: DetailPane = { kind: "open", focus: "left", note: null };

/** What the app shows, made only of the events it's been told. */
export interface AppState {
  /** Counts the links started, so a reconnect starts a new one. */
  readonly generation: number;
  readonly page: Page;
  /** The control plane's version, once it welcomed the app. */
  readonly serverVersion: string | null;
  readonly workspaces: readonly Workspace[];
  /** The clones under way, as `WorkspaceCloning` reports them, until served or failed. */
  readonly cloning: readonly WorkspaceCloning[];
  /** The batches the server keeps, as the `Catalog`, `BatchChanged` and `BatchDeleted` say. */
  readonly batches: readonly BatchSummary[];
  /** The toasts shown, such as a batch finishing's. */
  readonly toasts: Toasts;
  /** The triggers the `Catalog` lists, whose tabs the conversation pins. */
  readonly triggers: readonly TriggerEntry[];
  /** The agents running, as `AgentsChanged` last listed them. */
  readonly agents: readonly AgentRef[];
  readonly place: Place;
  /** The conversation of the session viewed, as its `Snapshot` and live events show it. */
  readonly conversation: Conversation;
  /** How the user views the conversation's tabs. */
  readonly tabs: TabView;
  /** How the user moves through the conversation: its marks and collapsed entries. */
  readonly browsing: Browsing;
  /**
   * How far back the conversation shows its session, and whether a page of it loads, as All and
   * every tab that isn't a conversational role's page back through it.
   */
  readonly paging: Paging;
  /** How far back each conversational role's tab shows its role's events, by role. */
  readonly rolePaging: Readonly<Record<string, Paging>>;
  /**
   * How many pages each paging, by role, `""` for the unfiltered one, still awaits from requests
   * sent before a Snapshot of the same session started it afresh, which are ignored as they come.
   */
  readonly latePages: Readonly<Record<string, number>>;
  /** The window selected, whose keys work. */
  readonly selected: WindowName;
  /** The conversation's detail pane, showing the call of the entry it marks. */
  readonly detail: DetailPane;
  /** The prompt at the bottom: the text in it, and the note by it. */
  readonly prompt: PromptState;
  /** Whether the sidebar, holding the task list, shows. */
  readonly sidebar: Sidebar;
  /** Which tab the sidebar shows, Work, Reviews or Checks, kept across Snapshots. */
  readonly panelView: PanelView;
  /** How the user holds and moves through the task list of the session viewed. */
  readonly taskList: TaskList;
  /** What the centre shows, and the Flow view's tab, filter and selection, kept across Snapshots. */
  readonly flow: Flow;
  /** How the nav on the left shows, in full or as a rail of icons, kept across reconnects. */
  readonly navMode: NavMode;
  /** The agents running in the session viewed, and how the user moves through their pane. */
  readonly agentsPane: AgentsPane;
  /** The task whose "why it ended" modal shows, as it was when opened; none while it's closed. */
  readonly why: TaskState | null;
  /** The ids of the session viewed's tasks whose verified work waits for merges to lift. */
  readonly waitingToMerge: readonly string[];
  /** The holds on merges in the session viewed, by sets that haven't passed and findings not fixed. */
  readonly mergeHolds: readonly MergeHold[];
  /** Whether the session viewed's review is paused, and its open batches; none without a review. */
  readonly review: ReviewStatus | null;
  /** The latest usage limits reported, whatever runtime reported them; none before any is. */
  readonly usage: UsageChanged | null;
  /** What each role of the session viewed spent itself, as its Snapshot and state changes say. */
  readonly roleSpent: RoleSpent;
  /** What each role of the session viewed caused each consultant to spend. */
  readonly causedSpent: CausedSpent;
  /** Whether the breakdown of usage by role shows. */
  readonly spending: Spending;
  /** The sheet of keyboard shortcuts: whether it shows, and its filter. */
  readonly shortcuts: Shortcuts;
  /** The confirmation asked before a key's action, while it shows. */
  readonly confirm: Confirm | null;
  /** The offer to make the session viewed read-only the active one, while it shows. */
  readonly activation: ActivationOffer | null;
  /**
   * The session a pick viewed read-only while the active session ran, offered again once that's
   * idle; none otherwise.
   */
  readonly heldBack: string | null;
  /** The offer of the repository of the workspace the app is on, freed by the orbit owning it. */
  readonly takeover: Takeover;
  /**
   * The consultations and agents' calls of the session viewed held for the user's approval, the
   * one asked first.
   */
  readonly held: HeldQueue;
  /**
   * How the request asked about shows, once placed as it arrived in the session viewed; none
   * before, and none again once another session is viewed.
   */
  readonly heldPlace: HeldPlace | null;
  /** Whether the session viewed is halted because storage failed, and the halt's modal open. */
  readonly halt: StorageHalt;
  /** The task editor, while it's open. */
  readonly editor: TaskEditor | null;
  /** How many task editors have been opened, so each opening is told apart. */
  readonly openings: number;
  /** The settings of each conversational role of the session viewed, as last reported, by role. */
  readonly roleSettings: Readonly<Record<string, Settings>>;
  /** The models the session's runtime takes, as last reported, which the editor offers. */
  readonly modelChoices: readonly string[];
  /** The id each of the model choices resolves to, by alias. */
  readonly modelIds: Readonly<Record<string, string>>;
  /** The planner's depth in the session viewed, as last reported. */
  readonly depth: ReportedDepth;
  /** The settings picker open, if one is. */
  readonly settingsPicker: SettingsPicker;
  /** The workspace's reports, while the user browses them. */
  readonly reports: Reports;
  readonly picker: Picker;
  readonly sessions: SessionsPicker;
  /** Why the nav's last pick of a session was refused, shown under its Sessions heading. */
  readonly navNote: string | null;
  /** How the link stands; `null` until it's first reported. */
  readonly link: LinkState | null;
  readonly asking: Asking;
}

/** Something that happened to the app. */
export type AppEvent =
  /** The link moved to `state`. */
  | { readonly kind: "linkChanged"; readonly state: LinkState }
  /** The control plane sent `envelope`, received `at` the time `Date.now()` gave. */
  | { readonly kind: "received"; readonly envelope: EventEnvelope; readonly at: number }
  /** The link has been down long enough to ask whether to keep trying. */
  | { readonly kind: "lostDue" }
  /** The user chose to keep trying. */
  | { readonly kind: "keptTrying" }
  /** The user disconnected. */
  | { readonly kind: "disconnected" }
  /** The user asked to connect anew. */
  | { readonly kind: "reconnected" }
  /** The user opened the explorer over the workspace picker. */
  | { readonly kind: "explorerOpened" }
  /** The app asked for the listing of the directory at `path`, the starting one for `null`. */
  | { readonly kind: "explorerAsked"; readonly path: string | null }
  /** The listing last asked for was accepted. */
  | { readonly kind: "explorerListed" }
  /** The listing last asked for was refused, as `why` says. */
  | { readonly kind: "explorerRefused"; readonly why: string }
  /** The user moved the explorer's highlight by `by` rows. */
  | { readonly kind: "explorerMoved"; readonly by: number }
  /** The user put the explorer's highlight on row `index`, clicking or focusing it. */
  | { readonly kind: "explorerHighlighted"; readonly index: number }
  /** The user showed hidden directories, or hid them. */
  | { readonly kind: "explorerHiddenToggled" }
  /** The user typed `text` in the explorer's field. */
  | { readonly kind: "explorerTyped"; readonly text: string }
  /** The keys went to the explorer's listing or its field, `focus`. */
  | { readonly kind: "explorerFocused"; readonly focus: ExplorerFocus }
  /** The path typed in the explorer's field is completed from `listing`, of `parent`, shown. */
  | {
      readonly kind: "explorerCompleted";
      readonly listing: DirectoryListing;
      readonly parent: string;
    }
  /** The explorer asked for the listing of `parent` alone, request number `request`, to complete from. */
  | { readonly kind: "explorerCompletionAsked"; readonly parent: string; readonly request: number }
  /** The control plane accepted request number `request`, a listing to complete from. */
  | { readonly kind: "explorerCompletionAccepted"; readonly request: number }
  /** The control plane refused request number `request`, a listing to complete from, saying `why`. */
  | { readonly kind: "explorerCompletionRefused"; readonly request: number; readonly why: string }
  /** The explorer shows `note` at `place`; none clears it. */
  | { readonly kind: "explorerNoted"; readonly place: NotePlace; readonly note: string | null }
  /** The control plane accepted adding `added`, sent from the explorer. */
  | { readonly kind: "explorerAdded"; readonly added: Added }
  /** The user went back from the explorer to the workspace picker. */
  | { readonly kind: "explorerClosed" }
  /** The user asked for the workspace picker. */
  | { readonly kind: "pickerOpened" }
  /** The user moved the picker's highlight by `by` rows. */
  | { readonly kind: "pickerMoved"; readonly by: number }
  /** The user put the picker's highlight on row `index`, clicking or focusing it. */
  | { readonly kind: "pickerHighlighted"; readonly index: number }
  /** The user closed the picker. */
  | { readonly kind: "pickerClosed" }
  /** The picker shows `note` under its list, or nothing there for `null`. */
  | { readonly kind: "pickerNoted"; readonly note: string | null }
  /** The user asked to remove `workspace`, so the picker asks whether to stop serving it. */
  | { readonly kind: "removeAsked"; readonly workspace: Workspace }
  /** The user answered whether to stop serving the workspace the picker asked of. */
  | { readonly kind: "removeAnswered" }
  /** The user opened the batch view of the batch `name` over the workspace picker. */
  | { readonly kind: "batchOpened"; readonly name: string }
  /** The user moved the batch view's highlight by `by` rows. */
  | { readonly kind: "batchMoved"; readonly by: number }
  /** The user put the batch view's highlight on row `index`, clicking or focusing it. */
  | { readonly kind: "batchHighlighted"; readonly index: number }
  /** The user pressed the batch view's chip `chip`, keeping the repositories in its states. */
  | { readonly kind: "batchChipPressed"; readonly chip: RepoChip }
  /** The user typed `text` in the box filtering the batch view's repositories. */
  | { readonly kind: "batchFilterTyped"; readonly text: string }
  /** The batch view shows `note` under its list, or nothing there for `null`. */
  | { readonly kind: "batchNoted"; readonly note: string | null }
  /** The batch view asks `asking` over its list, or nothing for `"nothing"`. */
  | { readonly kind: "batchAsked"; readonly asking: BatchAsking }
  /** The user went back from the batch view to the workspace picker. */
  | { readonly kind: "batchClosed" }
  /** The user opened the dialog starting a batch from files over the workspace picker. */
  | { readonly kind: "batchStartOpened" }
  /** The user chose the files `chosen` in the dialog starting a batch, read in the browser. */
  | { readonly kind: "batchFilesChosen"; readonly chosen: readonly ChosenFile[] }
  /** The dialog starting a batch says `note`, or nothing for `null`. */
  | { readonly kind: "batchStartNoted"; readonly note: string | null }
  /** The dialog starting a batch closed, the user going back or the batch accepted. */
  | { readonly kind: "batchStartClosed" }
  /** The user opened a repository's batch session from the batch view, sending `attach`. */
  | { readonly kind: "batchAttached"; readonly attach: Attach }
  /** The toast `id` went, clicked or its time up. */
  | { readonly kind: "toastDismissed"; readonly id: number }
  /** The app has `toast` to show, such as that it copied why a task ended. */
  | { readonly kind: "toastShown"; readonly toast: Toast }
  /** The app sent `attach`. */
  | { readonly kind: "attachSent"; readonly attach: Attach }
  /** The app sent a `NewSession` to start a session on the workspace `workspace`. */
  | { readonly kind: "startSent"; readonly workspace: string }
  /** The user asked for the session picker of the workspace `workspace`. */
  | { readonly kind: "sessionsOpened"; readonly workspace: string }
  /** The user moved the session picker's highlight by `by` rows. */
  | { readonly kind: "sessionsMoved"; readonly by: number }
  /** The user put the session picker's highlight on row `index`, clicking or focusing it. */
  | { readonly kind: "sessionsHighlighted"; readonly index: number }
  /** The user went back: out of the name box, else to the workspace picker at startup, else out. */
  | { readonly kind: "sessionsBack" }
  /** The session picker closed, the user having picked. */
  | { readonly kind: "sessionsClosed" }
  /** The user asked to show the tab keyed `key`, `null` for All. */
  | { readonly kind: "tabShown"; readonly key: string | null }
  /** The user asked to show the tab `by` along from the one shown. */
  | { readonly kind: "tabCycled"; readonly by: 1 | -1 }
  /** The user asked to show the next conversational role's tab. */
  | { readonly kind: "conversationsCycled" }
  /** The user asked to hide agents' thinking, or show it again. */
  | { readonly kind: "thinkingToggled" }
  /** The user selected the window `window`, clicking it or moving to it by key. */
  | { readonly kind: "windowSelected"; readonly window: WindowName }
  /** The user activated the open detail pane, so `j`/`k` scroll it. */
  | { readonly kind: "detailActivated" }
  /** The user pressed `esc` on the detail pane. */
  | { readonly kind: "detailEscaped" }
  /** The user closed the detail pane, clicking its close button. */
  | { readonly kind: "detailClosed" }
  /** The detail pane says `note`, such as that its call was copied; nothing for `null`. */
  | { readonly kind: "detailNoted"; readonly note: string | null }
  /** The user typed in the prompt, which now holds `text`. */
  | { readonly kind: "promptTyped"; readonly text: string }
  /** The prompt says `note` by it, such as why a prompt was refused; nothing for `null`. */
  | { readonly kind: "promptNoted"; readonly note: string | null }
  /** A prompt of `text`, trimmed, with the `files` attached, was accepted. */
  | {
      readonly kind: "promptAccepted";
      readonly text: string;
      readonly files: readonly PromptFile[];
    }
  /**
   * The user picked or dropped files to attach to the prompt, `files` those read of them, and
   * `note` why the first of the rest was refused or not read; nothing for `null`.
   */
  | {
      readonly kind: "promptFilesAttached";
      readonly files: readonly PromptFile[];
      readonly note: string | null;
    }
  /** The user removed the file attached to the prompt at `index`. */
  | { readonly kind: "promptFileRemoved"; readonly index: number }
  /**
   * A prompt was sent to a role answering in `lane`, marking it `busy` from then, or was refused
   * or not sent, freeing it.
   */
  | { readonly kind: "laneMarked"; readonly lane: string; readonly busy: boolean }
  /** The user hid the sidebar, or showed it again. */
  | { readonly kind: "sidebarToggled" }
  /** The user switched the sidebar's header to the Work, Reviews or Checks tab. */
  | { readonly kind: "panelViewShown"; readonly view: PanelView }
  /** The window became narrow, or was narrow as a link started: the sidebar hides if it shows. */
  | { readonly kind: "windowNarrowed" }
  /** The user collapsed the nav to its rail of icons, or showed it in full again: `mode`. */
  | { readonly kind: "navModeChosen"; readonly mode: NavMode }
  /** The user pressed `enter` on the task list. */
  | { readonly kind: "taskListEntered" }
  /** The user pressed `esc` on the task list. */
  | { readonly kind: "taskListEscaped" }
  /** The user moved the task list's highlight `by` rows. */
  | { readonly kind: "taskMoved"; readonly by: 1 | -1 }
  /** The user clicked the menu of the row of the task `id`. */
  | { readonly kind: "taskClicked"; readonly id: string }
  /** The user clicked the row of the task `id`, or the `+ new task` row for `NEW_TASK_ROW`. */
  | { readonly kind: "taskPicked"; readonly id: string }
  /** The user scrolled the task list, which holds it. */
  | { readonly kind: "taskListHeld" }
  /** The user switched the centre to `view`, by `alt+v` or the top bar's switch. */
  | { readonly kind: "centreShown"; readonly view: CentreView }
  /** The user picked the Flow tab `tab`, by its key or a click. */
  | { readonly kind: "flowTabShown"; readonly tab: FlowTab }
  /** The user pressed the Flow filter chip `filter`. */
  | { readonly kind: "flowFiltered"; readonly filter: FlowFilter }
  /** The user stepped the Flow view's selection `by` items. */
  | { readonly kind: "flowMoved"; readonly by: 1 | -1 }
  /** The user selected the item `id` in the Flow view, a task or Orbital's landed spoke, as a click does. */
  | { readonly kind: "flowSelected"; readonly id: string }
  /** The user pressed `enter` on the Flow view. */
  | { readonly kind: "flowEntered" }
  /** The user chose to draw Flow in `dimension`, by `v` or the tool row's switch. */
  | { readonly kind: "flowDimensionChosen"; readonly dimension: FlowDimension }
  /** The user chose to show `window` in Flow, by the tool row's switch. */
  | { readonly kind: "flowWindowChosen"; readonly window: FlowWindow }
  /** The browser lost WebGL while Flow drew in 3D. */
  | { readonly kind: "flowWebglLost" }
  /** The user pressed `enter` on the agents pane. */
  | { readonly kind: "agentsEntered" }
  /** The user pressed `esc` on the agents pane. */
  | { readonly kind: "agentsEscaped" }
  /** The user moved the agents pane's highlight `by` rows. */
  | { readonly kind: "agentMoved"; readonly by: 1 | -1 }
  /** The user clicked the row of the agent `id`. */
  | { readonly kind: "agentClicked"; readonly id: string }
  /** The user narrowed the task list to the next lane its tasks run in, or widened it. */
  | { readonly kind: "laneCycled" }
  /** The user asked why the highlighted task ended. */
  | { readonly kind: "whyOpened" }
  | { readonly kind: "whyClicked"; readonly id: string }
  /** The user closed the modal saying why a task ended. */
  | { readonly kind: "whyClosed" }
  /** The task list says `note` under it, such as why removing a task was refused; nothing for `null`. */
  | { readonly kind: "taskListNoted"; readonly note: string | null }
  /** The user asked to edit the task `taskId`, or to add one for `null`. */
  | { readonly kind: "editorOpened"; readonly taskId: string | null }
  /** The user typed in the task editor's `field`, which now holds `text`. */
  | { readonly kind: "editorTyped"; readonly field: TextField; readonly text: string }
  /** The user picked the role `role` in the task editor. */
  | { readonly kind: "editorRolePicked"; readonly role: string }
  /** The user picked a setting in the task editor. */
  | { readonly kind: "editorSettingPicked"; readonly pick: SettingPick }
  /** The task editor `opening` says `note`, such as why saving it was refused; nothing for `null`. */
  | { readonly kind: "editorNoted"; readonly opening: number; readonly note: string | null }
  /** The task editor `opening` sent its save, which awaits the control plane's answer. */
  | { readonly kind: "editorSent"; readonly opening: number }
  /** What the task editor `opening` saved was accepted. */
  | { readonly kind: "editorSaved"; readonly opening: number }
  /** The user closed the task editor without saving. */
  | { readonly kind: "editorClosed" }
  /** The user pressed `enter` on the conversation. */
  | { readonly kind: "conversationEntered" }
  /** The user pressed `esc` on the conversation. */
  | { readonly kind: "conversationEscaped" }
  /** The user moved the conversation's mark `by` entries. */
  | { readonly kind: "markMoved"; readonly by: 1 | -1 }
  /** The user marked the entry `id`, clicking it. */
  | { readonly kind: "entryMarked"; readonly id: number }
  /** The user collapsed or expanded the entry `id`, clicking its marker. */
  | { readonly kind: "entryToggled"; readonly id: number }
  /** The user collapsed or expanded the group of tool calls `id`, clicking its head. */
  | { readonly kind: "groupToggled"; readonly id: number }
  /**
   * The app asked for the page of the session's events before those it shows, of the
   * conversational role `role`'s alone when given.
   */
  | { readonly kind: "earlierAsked"; readonly role: string | null }
  /**
   * The page of earlier events asked for, of `role`'s alone when given, while the conversation
   * was in its `generation`, was refused as `why` says.
   */
  | {
      readonly kind: "earlierRefused";
      readonly role: string | null;
      readonly why: string;
      readonly generation: number;
    }
  /** The user asked for an action that asks `confirm` first. */
  | { readonly kind: "confirmOpened"; readonly confirm: Confirm }
  /** The user answered the confirmation, or cancelled it. */
  | { readonly kind: "confirmClosed" }
  /** The user decided on the held request `key` tells apart, as `tellHeld` gives it. */
  | { readonly kind: "heldDecided"; readonly key: string }
  /**
   * The card asking about the held request `key` tells apart was measured as it arrived, `ratio`
   * of it in view, from 0 to 1.
   */
  | { readonly kind: "heldPlaced"; readonly key: string; readonly ratio: number }
  /** The user asked for the breakdown of usage by role. */
  | { readonly kind: "spendingOpened" }
  /** The user closed the breakdown of usage by role. */
  | { readonly kind: "spendingClosed" }
  /** The user asked for the sheet of keyboard shortcuts. */
  | { readonly kind: "shortcutsOpened" }
  /** The user closed the sheet of keyboard shortcuts. */
  | { readonly kind: "shortcutsClosed" }
  /** The user typed `filter` in the shortcut sheet's filter box. */
  | { readonly kind: "shortcutsFiltered"; readonly filter: string }
  /** The user asked for the settings picker `picker`, on the role the prompt talks to. */
  | { readonly kind: "settingsOpened"; readonly picker: PickerKind }
  /** The user moved the settings picker's highlight by `by` options. */
  | { readonly kind: "settingsMoved"; readonly by: number }
  /** The user put the settings picker's highlight on option `index`, focusing it. */
  | { readonly kind: "settingsHighlighted"; readonly index: number }
  /** The settings picker closed, the user having picked or cancelled. */
  | { readonly kind: "settingsClosed" }
  /**
   * A command the user sent was refused, as `message` says, which the conversation shows, or,
   * before a workspace is open, the note under the workspace list.
   */
  | { readonly kind: "refusalShown"; readonly message: string }
  /** The user asked to make the session viewed read-only the active one. */
  | { readonly kind: "activationAsked" }
  /** The `Attach` of a pick that only views a session was accepted, which offers to switch. */
  | { readonly kind: "pickViewed" }
  /** The user answered the offer to make the session viewed the active one. */
  | { readonly kind: "activationClosed" }
  /** The user answered the offer of the repository, sending the answer. */
  | { readonly kind: "takeoverAnswered" }
  /** The answer to the offer of the repository was refused. */
  | { readonly kind: "takeoverRefused" }
  /** The user closed the storage halt's modal, the session still halted. */
  | { readonly kind: "haltClosed" }
  /** The control plane accepted trying the writes again, lifting the storage halt. */
  | { readonly kind: "haltLifted" }
  /** The user asked for the workspace's reports. */
  | { readonly kind: "reportsOpened" }
  /** The user moved the reports' highlight by `by` rows. */
  | { readonly kind: "reportsMoved"; readonly by: number }
  /** The user put the reports' highlight on row `index`, focusing it. */
  | { readonly kind: "reportsHighlighted"; readonly index: number }
  /** The user went back: to the list of reports from over it, else out of it. */
  | { readonly kind: "reportsBack" }
  /** The user asked to delete the report highlighted, which asks first. */
  | { readonly kind: "reportDeleteAsked" }
  /** The user answered whether to delete a report. */
  | { readonly kind: "reportDeleteAnswered" }
  /** The report `id` was deleted. */
  | { readonly kind: "reportDeleted"; readonly id: number }
  /** The report shown says `note`, such as that it was copied. */
  | { readonly kind: "reportNoted"; readonly note: string }
  /** The user asked to name a new session. */
  | { readonly kind: "namingStarted" }
  /** The user asked to rename the session `session`, now called `name`. */
  | { readonly kind: "renameStarted"; readonly session: string; readonly name: string }
  /** The user asked to delete the session `session`, called `name`, which asks first. */
  | { readonly kind: "deleteAsked"; readonly session: string; readonly name: string }
  /** The user answered whether to delete a session. */
  | { readonly kind: "deleteAnswered" }
  /**
   * A rename or delete in the session picker of the workspace `workspace` was refused, as `why`
   * says, which shows under its list.
   */
  | { readonly kind: "changeRefused"; readonly workspace: string; readonly why: string }
  /** The user typed `text` in the name box. */
  | { readonly kind: "nameTyped"; readonly text: string }
  /**
   * A pick in the session picker of the workspace `workspace`, opened as at `startup`, was
   * refused, as `why` says.
   */
  | {
      readonly kind: "pickRefused";
      readonly workspace: string;
      readonly startup: boolean;
      readonly why: string;
    }
  /** A pick of a session in the nav was refused, as `why` says, which shows under its heading. */
  | { readonly kind: "navRefused"; readonly why: string }
  /** The note under the nav's Sessions heading was cleared, as a new pick there clears it. */
  | { readonly kind: "navCleared" };

/** The app before any link started. */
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

/** `entry`, from a `Catalog`, as the app lists it. */
export function toWorkspace(entry: WorkspaceEntry): Workspace {
  const { id, label, path = null, read_only: readOnly = false, managed = false, sessions } = entry;
  const { agents = [], mapped_skills: mappedSkills = [] } = entry;
  return { id, label, path, readOnly, managed, sessions, agents, mappedSkills };
}

/**
 * `state` once the link moves to `link`: no longer awaiting a `NewSession` once it isn't
 * connected, so the next `Catalog` opens the workspace picker again, nor any page of earlier
 * events, whose request went with the connection.
 */
function moveLink(state: AppState, link: LinkState): AppState {
  const moved = { ...state, link, asking: decideAsking(state, link) };
  return link.kind === "connected"
    ? moved
    : { ...forgetPages(moved), place: losePlace(state.place) };
}

/**
 * `state` awaiting no page of earlier events, late or loading, as once its connection drops:
 * each paging loading may be asked again.
 */
function forgetPages(state: AppState): AppState {
  const rolePaging = Object.fromEntries(
    Object.entries(state.rolePaging).map(([role, paging]) => [role, losePaging(paging)]),
  );
  return { ...state, paging: losePaging(state.paging), rolePaging, latePages: {} };
}

/**
 * What `state` asks once the link moves to `link`: nothing once connected or ended, whether to
 * keep trying at once when the control plane stopped, unless something's being asked, and
 * otherwise what it asked.
 */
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

// What each event the app acts on makes of its state; it ignores the others.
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

/** `state` asking about `request` too, if `envelope` is of the session it views. */
function holdRequest(state: AppState, request: HeldRequest, envelope: EventEnvelope): AppState {
  return isOurs(state, envelope) ? { ...state, held: queueHeld(state.held, request) } : state;
}

/** The request held that `state` asks about now, the first of its queue; none while none is. */
export function findHeld(state: AppState): HeldRequest | null {
  return state.held[0] ?? null;
}

/** How the held request `key` tells apart shows, as it was placed when it arrived. */
export interface HeldPlace {
  readonly key: string;
  readonly show: HeldShow;
}

/** How the request `state` asks about shows, once placed; none while none is held or placed. */
export function findHeldShow(state: AppState): HeldShow | null {
  const request = findHeld(state);
  const place = state.heldPlace;
  return request !== null && place?.key === tellHeld(request) ? place.show : null;
}

/**
 * `state` with the request it asks about, `key` tells apart, placed as its card was measured,
 * `ratio` of it in view, while the conversation shows or not, as `placeHeld` says; the very same
 * once it's placed, as it's placed only as it arrives, or if it isn't the one asked about.
 */
function placeArrived(state: AppState, key: string, ratio: number): AppState {
  const request = findHeld(state);
  if (request === null || tellHeld(request) !== key || findHeldShow(state) !== null) {
    return state;
  }
  const view = isConversationOpen(state) ? "shown" : "hidden";
  return { ...state, heldPlace: { key, show: placeHeld(ratio, view) } };
}

/**
 * `state` with the request it asks about placed with the modal as well if the conversation
 * doesn't show, so no card can be measured; the very same if it's placed or the conversation shows.
 */
function placeUnseen(state: AppState): AppState {
  const request = findHeld(state);
  if (request === null || findHeldShow(state) !== null || isConversationOpen(state)) {
    return state;
  }
  return placeArrived(state, tellHeld(request), 0);
}

/**
 * `held` asking about the consultations and agents' calls `snapshot` holds alone, consultations
 * first, as `followHeld` follows them.
 */
function readHeld(held: HeldQueue, snapshot: Snapshot): HeldQueue {
  return followHeld(held, [...(snapshot.approvals ?? []), ...(snapshot.tool_calls ?? [])]);
}

/**
 * The requests held in `state` once `snapshot` comes, viewing `place`, and the placement of the one
 * asked about: the one asked first and its placement are kept only for the same session, as held
 * requests are told apart only within one.
 */
function keepHeld(
  state: AppState,
  snapshot: Snapshot,
  place: Place,
): Pick<AppState, "held" | "heldPlace"> {
  return isSamePlace(place, state.place)
    ? { held: readHeld(state.held, snapshot), heldPlace: state.heldPlace }
    : { held: readHeld(NOTHING_HELD, snapshot), heldPlace: null };
}

/** The work waiting to merge and the holds on merges `snapshot` gives. */
function readHolds(snapshot: Snapshot): Pick<AppState, "waitingToMerge" | "mergeHolds"> {
  return {
    waitingToMerge: snapshot.waiting_to_merge ?? [],
    mergeHolds: snapshot.merge_holds ?? [],
  };
}

/** What the session `snapshot` gives spent by role, and caused its consultants to spend. */
function readSpent(snapshot: Snapshot): Pick<AppState, "roleSpent" | "causedSpent"> {
  return { roleSpent: snapshot.role_spent ?? {}, causedSpent: snapshot.caused_spent ?? {} };
}

/**
 * The work waiting to merge and the holds on merges in `state` once `changed` comes: its own for
 * the session viewed, else those `state` has.
 */
function followHolds(
  state: AppState,
  changed: SessionStateChanged,
): Pick<AppState, "waitingToMerge" | "mergeHolds"> {
  if (changed.session !== state.place.session) {
    return { waitingToMerge: state.waitingToMerge, mergeHolds: state.mergeHolds };
  }
  return { waitingToMerge: changed.waiting_to_merge ?? [], mergeHolds: changed.merge_holds ?? [] };
}

/**
 * What the session viewed in `state` spent by role once `changed` comes: its own for the session
 * viewed, each kept as `state` has it where `changed` doesn't say, else those `state` has.
 */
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

/**
 * `state` once the control plane sent `envelope`, received `at`, the session picker's highlight
 * kept on its session as its rows change, and halted if `envelope` says storage failed; an event
 * the app doesn't act on goes to the conversation.
 */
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

/**
 * `state` halted, its halt's modal open on the explanation, if `envelope` says storage failed: a
 * halting error of the session viewed, or a command refused for the halt, as
 * `orbit.tui.view.router` follows them; the very same otherwise.
 */
function followHalt(state: AppState, envelope: EventEnvelope): AppState {
  const payload = envelope.payload;
  const halting =
    payload.type === "command_refused" ||
    (payload.type === "error_occurred" && isOurs(state, envelope));
  return halting && payload.code === STORAGE_FAILED
    ? { ...state, halt: haltStorage(payload.message) }
    : state;
}

/** The halt's banner over the composer while the session viewed in `state` is halted; else none. */
export function findHaltStatus(state: AppState): string | null {
  return state.halt.kind === "halted" ? haltStatus(state.halt.explanation) : null;
}

/**
 * The banners over the composer in `state`, in their order: the link while it's retried, the
 * storage halt, the read-only view and the usage pause, each while it applies.
 */
export function findBanners(state: AppState): Banner[] {
  return listBanners({
    link: describeLink(state.link),
    halt: findHaltStatus(state),
    viewing: findViewingMark(state),
    paused: findPaused(state),
  });
}

/** The explanation the storage halt's modal shows in `state`, while it's open; else none. */
export function findHaltExplanation(state: AppState): string | null {
  return findHaltModal(state.halt);
}

/** What the conversation's pinned tabs follow in `state`: the triggers, and its workspace's roles. */
function computeLayout(state: Pick<AppState, "workspaces" | "place" | "triggers">): Layout {
  const workspace = findById(state.workspaces, state.place.workspace);
  return { triggers: state.triggers, agents: workspace?.agents ?? NO_AGENTS };
}

const NO_AGENTS: readonly AgentEntry[] = [];

/** The parts of the app's state its conversation's strip of tabs comes from. */
export type StripState = Pick<
  AppState,
  "workspaces" | "place" | "triggers" | "conversation" | "tabs"
>;

/** The tabs of the conversation's strip in `state`, All first. */
export function listTabs(state: StripState): Tab[] {
  const { seating, busy } = state.conversation;
  return layOutStrip(computeLayout(state), seating, busy, state.tabs.unread);
}

/** Whether `state` shows a picker, the workspace picker or a session picker, over the rest. */
export function isPicking(state: Pick<AppState, "picker" | "sessions">): boolean {
  return state.picker.kind === "open" || state.sessions.kind === "open";
}

/**
 * What covers the whole page, the keys under it giving way: `link` off the live page or while a
 * modal asks about the link, else the storage halt's modal, the modal asking about a request
 * held for approval while it shows (see `findHeldShow`), the offer of the repository, the
 * confirmation, the offer to make the session viewed the active one, the "why it ended" modal,
 * the task editor, the breakdown of usage by role, a settings picker, the workspace's reports, or
 * the sheet of keyboard shortcuts.
 */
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

/** Each cover and whether it covers the page in a state, the first that does winning. */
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

/** What covers the page in `state`, the first of `COVERS` that does; none while nothing does. */
export function findCover(state: AppState): Cover | null {
  return COVERS.find(([, covers]) => covers(state))?.[0] ?? null;
}

/** Whether the centre shows a session of a workspace in `state`: on one, welcomed. */
export function isWorkspaceShown(state: AppState): boolean {
  return state.serverVersion !== null && state.place.workspace !== null;
}

/**
 * Whether the centre shows the conversation of the session viewed in `state`, a held request's
 * card at the end of its timeline: welcomed, the conversation in the centre rather than Flow,
 * with no picker open and nothing but the modal asking about a held request over it.
 */
export function isConversationOpen(state: AppState): boolean {
  const viewing = state.serverVersion !== null && state.place.session !== null;
  const covered = COVERS.some(([cover, covers]) => cover !== "approval" && covers(state));
  return viewing && state.flow.view === "conversation" && !isPicking(state) && !covered;
}

/** Whether anything covers the page in `state`. */
export function isCovered(state: AppState): boolean {
  return findCover(state) !== null;
}

/**
 * Whether the page takes actions in `state`: while it views a session with no picker or cover
 * over it. The reports, the triggers and the run actions all derive from it, so a new blocker
 * holds them all back alike.
 */
export function isPageOpen(state: AppState): boolean {
  return state.place.session !== null && !isPicking(state) && !isCovered(state);
}

/**
 * Whether the reports may open in `state`: while the page takes actions, as `ctrl+k`'s layer
 * binds it. It lives here, not beside the reports' state, which this module imports.
 */
export function canOpenReports(state: AppState): boolean {
  return isPageOpen(state);
}

/** The key of the conversation's tab shown in `state`, `null` for All. */
export function findShownKey(state: AppState): string | null {
  return findShownTab(listTabs(state), state.tabs.active).key;
}

/** Whether each window that can be activated is active in a state. */
const IS_ACTIVE: Readonly<Partial<Record<WindowName, (state: AppState) => boolean>>> = {
  conversation: (state) => state.browsing.focus === "active",
  detail: (state) => state.detail.kind === "open" && state.detail.focus === "active",
  tasks: (state) => state.taskList.focus === "active",
  agents: (state) => state.agentsPane.focus === "active",
};

/**
 * The window selected in `state`, if it's active, so its own keys take over from the app's
 * moving between windows and tabs, as the TUI's focused window does; none while it isn't.
 */
export function findActiveWindow(state: AppState): WindowName | null {
  const isActive = IS_ACTIVE[state.selected];
  return isActive?.(state) === true ? state.selected : null;
}

/** Whether the tab shown in `state` is a conversational role's, where `u` opens the breakdown. */
export function isConversationalShown(state: AppState): boolean {
  return findShownTab(listTabs(state), state.tabs.active).lane !== null;
}

/**
 * What the conversation's corner says of the tab shown in `state`: on All nothing, as the right
 * panel's header says what the session spent; on a conversational role's tab, its own and caused
 * spend; on another pinned role's, its own; on an agent's, its task's cost, if its task is listed.
 */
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

/**
 * What the tab keyed `key` in `state`, not a conversational role's, spent: a pinned role's own
 * total, or an agent's task's cost, if its task is listed.
 */
function findTabCost(state: AppState, key: string): string {
  if (pinnedKeys(computeLayout(state)).has(key)) {
    return costText(state.roleSpent[key] ?? {});
  }
  const usage = findAgentUsage(state, key);
  return usage === null ? "" : costText(usage);
}

/** What the task of the agent `agent` has cost, if it runs one the session viewed lists. */
function findAgentUsage(state: AppState, agent: string): Usage | null {
  const ref = state.agents.find((each) => each.agent_id === agent);
  const task = findById(state.conversation.tasks, ref?.task_id ?? null);
  return task === null ? null : (task.usage ?? {});
}

/** The breakdown by role of what the session viewed in `state` spent. */
export function findSpending(state: AppState): string {
  return describeSpending(state.roleSpent, state.causedSpent);
}

/**
 * What the banner over the composer says while the run of the session viewed in `state` is paused,
 * times in `timeZone`, the local one by default; none while it isn't, or no session is viewed.
 */
export function findPaused(state: AppState, timeZone?: string): string | null {
  const { workspace, session } = state.place;
  const summary = listSessions(state.workspaces, workspace ?? "").find(
    (each) => each.id === session,
  );
  return summary === undefined ? null : pausedWords(summary, timeZone);
}

/**
 * What the banner over the composer says while `state` views a session read-only, named as the
 * catalog names it, with what the active session is doing, a wait for a coder included; none
 * while the session viewed is the active one.
 */
export function findViewingMark(state: AppState): string | null {
  const { workspace, session } = state.place;
  const sessions = workspace === null ? [] : listSessions(state.workspaces, workspace);
  if (!isReadOnly(sessions, session)) {
    return null;
  }
  const active = activeSession(sessions)?.name ?? null;
  return viewingMark(viewedName(state.place, state.workspaces), active, runningWords(sessions));
}

/**
 * The top bar's running pill while the session viewed in `state` runs, counting the agents its
 * pane lists, `2 agents`; none while it's idle or isn't the active session.
 */
export function findViewedRunning(state: AppState): RunPill | null {
  const viewed = listPlaceSessions(state).filter((each) => each.id === state.place.session);
  return runningWords(viewed) === null ? null : wordRunPill(state.agentsPane.rows.length);
}

/** The entries the conversation's tab shown in `state` shows, as thinking shows or not. */
export function listShownEntries(state: AppState): readonly Entry[] {
  return filterTabEntries(state.conversation.entries, findShownKey(state), state.tabs.thinking);
}

/**
 * The entries the conversation's tab shown in `state` shows, in the order they're drawn, which
 * `j`/`k` move the mark along: a group's requests after its calls.
 */
export function listBrowsedEntries(state: AppState): readonly Entry[] {
  return orderAsDrawn(listShownEntries(state));
}

/**
 * The conversational role whose tab `state` shows, which pages back by its role's events alone;
 * `null` on All and every other tab.
 */
export function findShownRole(state: AppState): string | null {
  const tab = findShownTab(listTabs(state), state.tabs.active);
  return tab.lane === null ? null : tab.key;
}

/**
 * How far back the tab of the conversational role `role` shows its events in `state`, asking from
 * the oldest event its tab shows where that's earlier than where its paging asks from, else from
 * there, or from the oldest the conversation holds when it has no paging yet; the unfiltered
 * paging for `null`.
 */
export function findPaging(state: AppState, role: string | null): Paging {
  if (role === null) {
    return state.paging;
  }
  const { entries } = state.conversation;
  const oldest = findOldestSeq(entries, role) ?? findOldestSeq(entries);
  const paging = state.rolePaging[role] ?? reopenPaging(NO_PAGING, state.place.session, oldest);
  return rebasePaging(paging, oldest);
}

/**
 * The conversational roles whose tabs in `state` show no entries and whose paging may ask for
 * their role's earlier events, which a Snapshot fills with a page each; none when the transcript
 * held nothing, or before any Snapshot.
 */
export function listUnfilledRoles(state: AppState): readonly string[] {
  const { entries } = state.conversation;
  return Object.keys(conversationLanes(computeLayout(state).agents)).filter(
    (role) =>
      filterTabEntries(entries, role, "shown").length === 0 &&
      findPaging(state, role).kind === "more",
  );
}

/** The key of `role`'s paging among `AppState.latePages`, `""` for the unfiltered one. */
function nameLatePaging(role: string | null): string {
  return role ?? "";
}

/** `state` with one page fewer awaited late by the paging of `role`, none below none. */
function forgetLatePage(state: AppState, role: string | null): AppState {
  const key = nameLatePaging(role);
  const late = Math.max((state.latePages[key] ?? 0) - 1, 0);
  return { ...state, latePages: { ...state.latePages, [key]: late } };
}

/** Whether `page` is one its paging in `state` awaits late, asked before a Snapshot of its session. */
function isLatePage(state: AppState, page: HistoryPage): boolean {
  const late = state.latePages[nameLatePaging(page.role ?? null)] ?? 0;
  return late > 0 && page.session === state.place.session;
}

/**
 * `state` once the page of earlier events of `role` asked for while the conversation was in
 * `generation` was refused as `why` says: its paging refused, or, asked before a Snapshot
 * started it afresh, one late page fewer awaited.
 */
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

/**
 * The pages each paging of `state` awaits late once a Snapshot of `session` starts them afresh:
 * one more for each loading a page of that session, none for another session's.
 */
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

/** What shows at the top of the tab `state` shows, from its own paging. */
export function findPagingNote(state: AppState): string | null {
  const role = findShownRole(state);
  return pagingNote(findPaging(state, role), role);
}

/** `state` with the paging of `role`, the unfiltered one for `null`, changed by `change`. */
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

/**
 * `state` once `page`, received `at`, comes: its events shown above the conversation's, if it's
 * the page the paging of its role, or the unfiltered one, waits for, the marks staying on their
 * entries, but those on entries it drops, which move to the newest their tab keeps; a page that
 * paging awaits late, asked for before a Snapshot started it afresh, is ignored.
 */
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

/** The seat the prompt talks to in `state`: the shown tab's conversational role's, else the planner's. */
export function findPromptSeat(state: AppState): Seat {
  return findSeat(computeLayout(state).agents, findShownKey(state));
}

/**
 * The label of the conversational role answering in `lane` in `state`; none while that isn't
 * known, or the role isn't listed.
 */
export function answeringIn(state: AppState, lane: string): string | null {
  const role = state.prompt.answering[lane];
  return role === undefined ? null : findLabel(computeLayout(state).agents, role);
}

/** Whether the lane of the role the prompt talks to in `state` is busy. */
export function isSeatBusy(state: AppState, seat: Seat): boolean {
  return state.conversation.busy[seat.lane] === true;
}

/**
 * Which of `files` the prompt in `state` may attach, by their names and sizes alone, before any is
 * read: none while it talks to a role that takes no attachments, else each in turn that may join
 * those attached, the note saying why the first of the rest was refused.
 */
export function choosePromptAttaching<F extends Pick<PromptFile, "name" | "size">>(
  state: AppState,
  files: readonly F[],
): Attaching<F> {
  return chooseAttaching(state.prompt.files, files, refuseAttaching(findPromptSeat(state).name));
}

/**
 * `state` with the `files` read attached to its prompt as they may be still, the note saying why
 * the first was refused, else `note`, why one offered wasn't read or attached.
 */
function attachReadFiles(
  state: AppState,
  files: readonly PromptFile[],
  note: string | null,
): AppState {
  const attached = attachFiles(state.prompt, files, refuseAttaching(findPromptSeat(state).name));
  return { ...state, prompt: { ...attached, note: attached.note ?? note } };
}

/** What sending the prompt in `state` does: nothing, a warning, or a message to its role. */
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

/**
 * The settings chips in the composer in `state`: the settings of the role it talks to, with the
 * planner's depth in effect when that's the planner; none before any settings were reported.
 */
export function findSettingsLine(state: AppState): LinePart[] | null {
  const role = findPromptSeat(state).name;
  const settings = findRoleSettings(state, role);
  if (settings === null) {
    return null;
  }
  return describeSettings(settings, role === PLANNER ? state.depth.inEffect : null);
}

/**
 * The settings picker open in `state`: which it is, its menu and the option highlighted; none
 * while closed.
 */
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

/** Whether another orbit owns the repository of the workspace the app is on in `state`. */
export function isWorkspaceReadOnly(state: AppState): boolean {
  return findById(state.workspaces, state.place.workspace)?.readOnly === true;
}

/** Whether `state` views a session read-only: one listed that isn't the active one. */
export function isViewedReadOnly(state: AppState): boolean {
  const { workspace, session } = state.place;
  return workspace !== null && isReadOnly(listSessions(state.workspaces, workspace), session);
}

/** The entry the conversation's tab shown in `state` marks, if it shows it. */
export function markedEntry(state: AppState): Entry | null {
  const mark = findMark(state.browsing, findShownKey(state));
  return findById(listShownEntries(state), mark);
}

/** The call the detail pane shows in `state`: the marked entry's, if it's a call's. */
export function findDetailCall(state: AppState): ToolCall | null {
  return markedEntry(state)?.call ?? null;
}

/** `state` with the detail pane open, as it is if it's open already. */
function openDetail(state: AppState): AppState {
  return state.detail.kind === "open" ? state : { ...state, detail: DETAIL_OPENED };
}

/** `state` with the detail pane closed, and the conversation selected again if the pane was. */
function closeDetail(state: AppState): AppState {
  return { ...state, detail: DETAIL_CLOSED, selected: withoutDetail(state.selected) };
}

/** The window selected once the detail pane closes, with `selected` selected before. */
function withoutDetail(selected: WindowName): WindowName {
  return selected === "detail" ? "conversation" : selected;
}

/** `detail` with its `focus`, if it's open. */
function focusDetail(detail: DetailPane, focus: Focus): DetailPane {
  return detail.kind === "open" ? { ...detail, focus } : detail;
}

/**
 * `state` with `window` selected: a window of the sidebar, if it shows, the conversation and the
 * detail pane left; else the window `selectMainWindow` selects; the sidebar's other windows left.
 */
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

/**
 * `state` with the sidebar's `window` selected, if the sidebar shows it on the tab shown and the
 * detail pane's inspector doesn't cover it, the others left.
 */
function selectSidebarWindow(state: AppState, window: SidebarWindow): AppState {
  const covered = state.sidebar === "hidden" || state.detail.kind === "open";
  if (covered || !listPanelWindows(state.panelView).includes(window)) {
    return state;
  }
  const detail = focusDetail(state.detail, "left");
  return { ...state, selected: window, detail, browsing: leave(state.browsing) };
}

/**
 * `state` with `window` selected: Flow, while it shows; the conversation, the detail pane left;
 * the detail pane, if it's open, the conversation left, holding its mark; or the prompt, both
 * left.
 */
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

/** `state` with the detail pane selected and active, if it's open. */
function activateDetail(state: AppState): AppState {
  const selected = selectWindow(state, "detail");
  return { ...selected, detail: focusDetail(selected.detail, "active") };
}

/** `state` once the user presses `esc` on the detail pane: left if it was active, else closed. */
function escapeDetail(state: AppState): AppState {
  const detail = state.detail;
  if (detail.kind === "open" && detail.focus === "active") {
    return { ...state, detail: { ...detail, focus: "left" } };
  }
  return closeDetail(state);
}

/** `state` with the detail pane saying `note`, if it's open. */
function noteDetail(state: AppState, note: string | null): AppState {
  return state.detail.kind === "open" ? { ...state, detail: { ...state.detail, note } } : state;
}

/**
 * `state` once the user presses `enter` on the conversation: the detail pane opened on a marked
 * tool call or request while it's active; else the marked entry collapsed or expanded, or the
 * conversation activated.
 */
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

/**
 * `state` once the user presses `esc` on the conversation: the detail pane closed if it's open
 * while the conversation is active; else the conversation left, or its mark let go of, which
 * closes the pane.
 */
function escapeConversation(state: AppState): AppState {
  const active = state.browsing.focus === "active";
  if (active && state.detail.kind === "open") {
    return closeDetail(state);
  }
  const escaped = browseShown(state, (browsing, key) => escapeFrom(browsing, key));
  return active ? escaped : closeDetail(escaped);
}

/** `state` with the entry `id` marked, as a click does, opening the detail pane on a call. */
function clickEntry(state: AppState, id: number): AppState {
  const marked = selectWindow(
    { ...state, browsing: markEntry(state.browsing, findShownKey(state), id) },
    "conversation",
  );
  const entry = findById(state.conversation.entries, id);
  return entry?.action === "inspect" ? openDetail(marked) : marked;
}

/** `state` with `browse` making its browsing, given the tab shown and the entries it shows. */
function browseShown(
  state: AppState,
  browse: (browsing: Browsing, key: string | null, shown: readonly Entry[]) => Browsing,
): AppState {
  return {
    ...state,
    browsing: browse(state.browsing, findShownKey(state), listShownEntries(state)),
  };
}

/** `state` with the entry `id`, if there's one, collapsed or expanded. */
function toggleEntryById(state: AppState, id: number): AppState {
  const entry = findById(state.conversation.entries, id);
  return entry === null ? state : { ...state, browsing: toggleEntry(state.browsing, entry) };
}

/** `state` with the group of tool calls `id` the tab shown shows, if there's one, collapsed or expanded. */
function toggleGroupById(state: AppState, id: number): AppState {
  const group = findHoldingGroup(groupToolCalls(listShownEntries(state)), id);
  return group === null ? state : { ...state, browsing: toggleGroup(state.browsing, group) };
}

/**
 * `state` with the group of tool calls holding the call the tab shown marks expanded, if any; a
 * marked request leaves its group as it is, sitting outside its collapse.
 */
function expandMarkedGroup(state: AppState): AppState {
  const mark = findMark(state.browsing, findShownKey(state));
  const group =
    mark === null ? null : findHoldingGroup(groupToolCalls(listShownEntries(state)), mark);
  return group === null || !group.calls.some((call) => call.id === mark)
    ? state
    : { ...state, browsing: expandGroup(state.browsing, group) };
}

/**
 * `state` with the groups of tool calls the tab shown shows whose calls stopped running since
 * `before` kept as they show, so a group that ran expanded doesn't fold away as it finishes.
 */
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

/**
 * `state` with `tabs` showing, the conversation left, each tab holding its mark, and the detail
 * pane and any settings picker closed, since a picker picks for the role it opened on.
 */
function showTabs(state: AppState, tabs: TabView): AppState {
  const browsing = leave(state.browsing);
  return { ...closeDetail(state), tabs, browsing, settingsPicker: SETTINGS_CLOSED };
}

/** `state` with agents' thinking hidden or shown again, each mark on the nearest entry shown. */
function toggleThinkingShown(state: AppState): AppState {
  const tabs = toggleThinking(state.tabs);
  const browsing = marksShown(state.browsing, state.conversation.entries, tabs.thinking);
  return { ...state, tabs, browsing };
}

/** Whether `envelope` is an event of the session `state` views, on the workspace it's on. */
function isOurs(state: AppState, envelope: EventEnvelope): boolean {
  const { workspace, session } = state.place;
  return session !== null && envelope.session === session && envelope.workspace === workspace;
}

/**
 * `state` with its conversation, and who answers in each lane, following `envelope`, received
 * `at`, if it's an event of the session viewed, on the workspace the app is on; the very same
 * otherwise, or when neither changes.
 */
function followEvent(state: AppState, envelope: EventEnvelope, at: number): AppState {
  if (!isOurs(state, envelope)) {
    return state;
  }
  const followed = followAnswering(followInConversation(state, envelope, at), envelope.payload);
  const agentsPane = followAgents(followed.agentsPane, envelope.payload);
  return agentsPane === followed.agentsPane ? followed : { ...followed, agentsPane };
}

/** `state` with a conversational role's settings, and the model choices, as `changed` says. */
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

/** `state` with who answers in each of its conversational roles' lanes following `payload`. */
function followAnswering(state: AppState, payload: Payload): AppState {
  const lanes = conversationLanes(computeLayout(state).agents);
  const answering = stepAnswering(state.prompt.answering, payload, lanes);
  return answering === state.prompt.answering
    ? state
    : { ...state, prompt: { ...state.prompt, answering } };
}

/**
 * `state` with its conversation following `envelope`, received `at`, an event of the session
 * viewed; the very same when the conversation doesn't show it.
 */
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

/**
 * `state` once its conversation dropped the oldest of its entries `before`: the marks on them
 * moved to the oldest kept, their collapses forgotten, and the paging asking for them again, as
 * does that of each conversational role whose tab showed any of them.
 */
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

/**
 * `after`, with the session picker's highlight where `keptHighlight` puts it once the rows it
 * listed in `before` change to those of `after`, while it's open on the same workspace in both.
 */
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

/** The ids of the sessions the session picker `picker` lists in `state`, in their rows' order. */
function rowKeys(state: AppState, picker: OpenSessionsPicker): string[] {
  return listSessionRows(state, picker).rows.flatMap((row) =>
    row.kind === "session" ? [row.summary.id] : [],
  );
}

/**
 * What the session picker lists: its workspace's sessions, which of them it views, and its
 * rows, in the order its highlight indexes.
 */
export interface SessionRows {
  readonly sessions: readonly SessionSummary[];
  readonly viewing: Viewing;
  readonly rows: readonly PickerRow[];
}

/**
 * What the session picker `picker` lists in `state`: the one derivation of its rows, so the
 * highlight the reducer keeps and the row a pick takes index the same order.
 */
export function listSessionRows(
  state: Pick<AppState, "workspaces" | "place">,
  picker: OpenSessionsPicker,
): SessionRows {
  const sessions = listSessions(state.workspaces, picker.workspace);
  const viewing = findViewing(picker.workspace, sessions, state.place);
  return { sessions, viewing, rows: pickerRows(sessions, viewing, picker.startup) };
}

/** What the session picker shows: the picker open, its workspace's sessions, and its rows. */
export interface SessionsShown extends SessionRows {
  readonly picker: OpenSessionsPicker;
}

/**
 * What the nav lists of `state`'s sessions: those of the workspace it's on, as the session
 * picker opened there would list them, with the note under its Sessions heading; none before a
 * workspace is open.
 */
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

/** `workspaces`, their sessions as `changed` says. */
function withStates(
  workspaces: readonly Workspace[],
  changed: SessionStateChanged,
): readonly Workspace[] {
  return workspaces.map((workspace) => ({
    ...workspace,
    sessions: workspace.sessions.map((summary) => withState(summary, changed)),
  }));
}

/** The sessions of the workspace `workspace` among `workspaces`; none if it isn't listed. */
export function listSessions(
  workspaces: readonly Workspace[],
  workspace: string,
): readonly SessionSummary[] {
  return findById(workspaces, workspace)?.sessions ?? [];
}

/**
 * `state` once the `Catalog` lists `workspaces`: on none once the one it's on isn't listed,
 * holding nothing for approval, nor its placement, once it views no session, as nothing more
 * about the one it left will come, the session picker closed once its workspace isn't, and with
 * the workspace picker open while it's on none and awaits nothing, the workspace picker's
 * highlight kept within its rows.
 */
function serveWorkspaces(state: AppState, workspaces: readonly Workspace[]): AppState {
  const place = servePlace(state.place, workspaces);
  const sessions = serveSessions(state.sessions, workspaces);
  const idle = !isAwaiting(place) && sessions.kind === "closed";
  const lost = place.workspace === null && idle && state.picker.kind === "closed";
  const picker = lost ? OPENED : state.picker;
  return { ...state, workspaces, place, picker, sessions, ...serveHeld(state, place) };
}

/** The requests held in `state`, and the placement of the one asked about, once it's at `place`. */
function serveHeld(state: AppState, place: Place): Pick<AppState, "held" | "heldPlace"> {
  return place.session === null
    ? { held: NOTHING_HELD, heldPlace: null }
    : { held: state.held, heldPlace: state.heldPlace };
}

/**
 * `after`, with the workspace picker's highlight on the row it was on in `before`, or where it
 * was if that one's gone, while it's open in both, as its rows change.
 */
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

/** The keys of the workspace picker's rows in `state`, but `Add a path or URL…`, which is last. */
function listPickerKeys(state: AppState): string[] {
  return listRowKeys(
    listUnbatched(state).map((entry) => entry.id),
    state.cloning,
    state.batches,
  );
}

/** How many rows the workspace picker lists in `state`. */
function countPickerRows(state: AppState): number {
  return listPickerRows(state).length;
}

/** The workspaces `state` serves but those its batches hold, which the workspace picker lists. */
export function listUnbatched(
  state: Pick<AppState, "workspaces" | "batches">,
): readonly Workspace[] {
  const held = findBatchedWorkspaces(state.batches, state.workspaces);
  return state.workspaces.filter((entry) => !held.has(entry.id));
}

/**
 * The rows the workspace picker lists in `state`: the workspaces its batches don't hold, the
 * clones, the batches, and adding a path or URL.
 */
export function listPickerRows(state: AppState): WorkspaceRow<Workspace>[] {
  return listWorkspaceRows(listUnbatched(state), state.cloning, state.batches);
}

/**
 * `state` keeping `batches` in place of its own, the batch view following them: closed once its
 * batch is gone, its highlight kept on its repository.
 */
function keepBatches(state: AppState, batches: readonly BatchSummary[]): AppState {
  const picker = state.picker;
  if (picker.kind === "closed") {
    return { ...state, batches };
  }
  const batch = followBatchView(picker.batch, state.batches, batches, state.workspaces);
  return { ...state, batches, picker: { ...picker, batch } };
}

/** `state` with the batch view changed by `change`, if the workspace picker is open. */
function changeBatchView(state: AppState, change: (view: BatchView) => BatchView): AppState {
  const picker = state.picker;
  return picker.kind === "closed"
    ? state
    : { ...state, picker: { ...picker, batch: change(picker.batch) } };
}

/** `state` with the dialog starting a batch changed by `change`, if the workspace picker is open. */
function changeBatchStart(state: AppState, change: (start: BatchStart) => BatchStart): AppState {
  const picker = state.picker;
  return picker.kind === "closed"
    ? state
    : { ...state, picker: { ...picker, starting: change(picker.starting) } };
}

/** How many repositories the batch view open in `state` shows, through its filter; none while it's closed. */
function countBatchRows(state: AppState): number {
  const picker = state.picker;
  if (picker.kind === "closed" || picker.batch.kind === "closed") {
    return 0;
  }
  const batch = findBatch(state.batches, picker.batch.name);
  return batch === null ? 0 : filterRepos(batch, picker.batch.filter, state.workspaces).length;
}

/**
 * `state` once `attach`, opening a repository's batch session, is sent: awaiting its answer, with
 * the workspace picker and the batch view over it closed.
 */
function attachBatchSession(state: AppState, attach: Attach): AppState {
  return { ...attachSent(state, attach), picker: CLOSED };
}

/**
 * `state` with the session picker of the workspace the picker awaits open, if it's listed, as
 * picking it does, while the explorer is closed.
 */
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

/**
 * `state` once the clone of `url` failed, as `message` says: without its row, and `message` under
 * the workspace picker's list if it's the clone the picker asked for.
 */
function failClone(state: AppState, url: string, message: string): AppState {
  const cloning = dropClone(state.cloning, url);
  const picker = state.picker;
  if (picker.kind === "closed" || picker.adding.kind !== "url" || picker.adding.url !== url) {
    return { ...state, cloning };
  }
  return { ...state, cloning, picker: { ...picker, note: message, adding: NOT_ADDING } };
}

/** `state` with the explorer changed by `change`, if the workspace picker is open. */
function changeExplorer(state: AppState, change: (explorer: Explorer) => Explorer): AppState {
  const picker = state.picker;
  return picker.kind === "closed"
    ? state
    : { ...state, picker: { ...picker, explorer: change(picker.explorer) } };
}

/** `state` with the explorer open over the workspace picker, if that's open. */
function openExplorer(state: AppState): AppState {
  return changeExplorer(state, () => EXPLORER_OPENED);
}

/**
 * `state` once adding `added`, sent from the explorer, is accepted, unless the explorer is closed:
 * back in the workspace picker, awaiting the workspace added by its path, to pick it once it's
 * listed, or the clone of its URL, whose row shows how it goes.
 */
function acceptAdd(state: AppState, added: Added): AppState {
  const picker = state.picker;
  if (picker.kind === "closed" || picker.explorer.kind === "closed") {
    return state;
  }
  return pickAdded({ ...state, picker: { ...picker, explorer: EXPLORER_CLOSED, adding: added } });
}

/**
 * `picker` once the `Catalog` lists `workspaces`: closed if its workspace isn't, else kept, its
 * highlight left for `relistSessions` to keep on its session.
 */
function serveSessions(picker: SessionsPicker, workspaces: readonly Workspace[]): SessionsPicker {
  if (picker.kind === "closed" || findById(workspaces, picker.workspace) !== null) {
    return picker;
  }
  return SESSIONS_CLOSED;
}

/** The row `index`, kept on one of `rows` rows. */
function keepWithin(index: number, rows: number): number {
  return Math.max(0, Math.min(index, rows - 1));
}

/**
 * `workspaces` once `snapshot` comes for the workspace `workspace`: its repository read-only as
 * `snapshot` says, if it says, and the session it shows the active one while it's live.
 */
function applySnapshot(
  workspaces: readonly Workspace[],
  workspace: string | null,
  snapshot: Snapshot,
): readonly Workspace[] {
  return workspaces.map((entry) =>
    entry.id === workspace ? showWorkspace(entry, snapshot) : entry,
  );
}

/** `entry`, the workspace `snapshot` comes for, as `applySnapshot` says. */
function showWorkspace(entry: Workspace, snapshot: Snapshot): Workspace {
  const sessions =
    snapshot.active === true ? activateIn(entry.sessions, snapshot.session.id) : entry.sessions;
  return { ...entry, readOnly: snapshot.read_only ?? entry.readOnly, sessions };
}

/** `sessions` with the session `session` the active one, and none of the others. */
function activateIn(sessions: readonly SessionSummary[], session: string): SessionSummary[] {
  return sessions.map((summary) => ({ ...summary, active: summary.id === session }));
}

/**
 * The offer to make the session viewed the active one, kept once `snapshot` comes while it's for
 * the session `snapshot` shows read-only; moot otherwise, as the TUI's closes.
 */
function keepActivation(
  activation: ActivationOffer | null,
  snapshot: Snapshot,
): ActivationOffer | null {
  const kept = activation?.session === snapshot.session.id && snapshot.active !== true;
  return kept ? activation : null;
}

/**
 * The session held back, kept once `snapshot` comes while that's the session it shows read-only;
 * none otherwise, as another view or the session live makes the offer moot.
 */
function keepHeldBack(heldBack: string | null, snapshot: Snapshot): string | null {
  return heldBack === snapshot.session.id && snapshot.active !== true ? heldBack : null;
}

/**
 * The offer to make the session viewed in `state` the active one, saying what the active session
 * is doing; none while the session viewed isn't read-only or no session is active.
 */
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

/**
 * `state` offering to make the session a pick viewed the active one, holding it back to offer
 * again once the active session is idle, if that runs now, as the TUI's place does.
 */
function offerPicked(state: AppState): AppState {
  const activation = findActivation(state);
  const running = activation !== null && runningWords(listPlaceSessions(state)) !== null;
  return { ...state, activation, heldBack: running ? activation.session : null };
}

/**
 * `state` offering again to make the session held back the active one, once the active session
 * that held it back turns idle, as `orbit.tui.view.place.Place.follow_state` does; the very same
 * otherwise.
 */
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

/** The sessions of the workspace the app is on in `state`; none while it's on none. */
function listPlaceSessions(state: AppState): readonly SessionSummary[] {
  return listSessions(state.workspaces, state.place.workspace ?? "");
}

/** Whether `envelope` is an event of the workspace the app is on in `state`. */
function isOnWorkspace(state: AppState, envelope: EventEnvelope): boolean {
  return state.place.workspace !== null && envelope.workspace === state.place.workspace;
}

/**
 * `state` once this orbit owns the repository of the workspace the app is on: no longer
 * read-only, the offer settled.
 */
function claimWorkspace(state: AppState): AppState {
  const workspaces = state.workspaces.map((entry) =>
    entry.id === state.place.workspace ? { ...entry, readOnly: false } : entry,
  );
  return { ...state, workspaces, takeover: NO_TAKEOVER };
}

/**
 * How far back each conversational role's tab among `layout`'s shows its role's events once
 * `snapshot` comes and the conversation shows `entries`: as far as its transcript, earlier events
 * of the role being asked for from the oldest entry its tab shows, else the transcript's oldest
 * event, by role.
 */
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

/**
 * `state` once `snapshot` comes `at`, for `workspace` if its envelope names one: viewing its
 * session, its conversation showing the snapshot's transcript, its tabs laid out for that
 * workspace and nothing unread, the Flow view kept but for a selected task that's gone, with
 * the pickers closed once the snapshot answers the `Attach`
 * or `NewSession` it sent, and the held request's placement kept only for the same session.
 */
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

/** `state` with the workspace picker open, if it isn't, in place of the session picker. */
function openPicker(state: AppState): AppState {
  const picker = state.picker.kind === "closed" ? OPENED : state.picker;
  return { ...state, picker, sessions: SESSIONS_CLOSED };
}

/** `state` with the picker's highlight moved `by` rows, kept within them. */
function movePicker(state: AppState, by: number): AppState {
  const picker = state.picker;
  return picker.kind === "closed" ? state : highlightPicker(state, picker.highlighted + by);
}

/** `state` with the picker's highlight on row `index`, kept within the rows. */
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

/** `state` with the picker closed, unless the app is on no workspace to go back to. */
function closePicker(state: AppState): AppState {
  return state.place.workspace === null ? state : { ...state, picker: CLOSED };
}

/** `state` with `note` under the picker's list, or none there for `null`, if it's open. */
function notePicker(state: AppState, note: string | null): AppState {
  return state.picker.kind === "open" ? { ...state, picker: { ...state.picker, note } } : state;
}

/**
 * `state` showing the refusal `message` where it can be seen. With a workspace open, in the
 * conversation, as the TUI's does. Before one is open no conversation shows and the next Snapshot
 * would replace it, so it's the note under the workspace list, or under the session picker's,
 * whichever is open; with neither open, as while an Attach awaits its answer, a warning toast,
 * which shows over whatever comes next and leaves the Attach be.
 */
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

/** `state` with the picker, if it's open, asking `removing` over its list. */
function askPicker(state: AppState, removing: Removing): AppState {
  return state.picker.kind === "open" ? { ...state, picker: { ...state.picker, removing } } : state;
}

/** `state` once `attach` is sent: awaiting its answer, the picker's and the nav's notes cleared. */
function attachSent(state: AppState, attach: Attach): AppState {
  const picker = state.picker.kind === "open" ? { ...state.picker, note: null } : state.picker;
  return { ...state, place: placeAttaching(state.place, attach), picker, navNote: null };
}

/**
 * `state` with the session picker of the workspace `workspace` open, as at startup while the
 * app views no session, in place of the workspace picker; kept as it is if it's open there.
 */
function openSessions(state: AppState, workspace: string): AppState {
  const shown = state.sessions;
  if (shown.kind === "open" && shown.workspace === workspace) {
    return { ...state, picker: CLOSED };
  }
  const startup = state.place.session === null;
  return { ...state, picker: CLOSED, sessions: sessionsAt(workspace, startup, null) };
}

/** The session picker open on `workspace`, as at `startup`, with `note` under its list. */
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

/** `state` with the session picker's highlight moved `by` rows, kept within them. */
function moveSessions(state: AppState, by: number): AppState {
  const shown = state.sessions;
  return shown.kind === "closed" ? state : highlightSessions(state, shown.highlighted + by);
}

/** `state` with the session picker's highlight on row `index`, kept within its rows. */
function highlightSessions(state: AppState, index: number): AppState {
  const shown = state.sessions;
  if (shown.kind === "closed") {
    return state;
  }
  const rows = listSessions(state.workspaces, shown.workspace).length + 1;
  return { ...state, sessions: { ...shown, highlighted: keepWithin(index, rows) } };
}

/**
 * `state` once the user goes back in the session picker: out of the name box, else to the
 * workspace picker at startup, where there's no session to keep, else out of it.
 */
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

/** `state` with the name box empty, naming a new session, if the session picker is open. */
function startNaming(state: AppState): AppState {
  const shown = state.sessions;
  if (shown.kind === "closed") {
    return state;
  }
  return { ...state, sessions: { ...shown, box: { kind: "naming", text: "" } } };
}

/** `state` with the name box showing `text`, if the session picker is open with it shown. */
function nameSessions(state: AppState, text: string): AppState {
  const shown = state.sessions;
  if (shown.kind === "closed") {
    return state;
  }
  const box = fillName(shown.box, text);
  return box === shown.box ? state : { ...state, sessions: { ...shown, box } };
}

/** `box` with `text` typed in it, if it's the name box; else `box` as it is. */
function fillName(box: SessionsBox, text: string): SessionsBox {
  return box.kind === "naming" || box.kind === "renaming" ? { ...box, text } : box;
}

/**
 * `state` with the session picker, if it's open, showing `box` over its list, and the note of an
 * earlier rename or delete cleared.
 */
function showSessionsBox(state: AppState, box: SessionsBox): AppState {
  const shown = state.sessions;
  if (shown.kind === "closed") {
    return state;
  }
  return { ...state, sessions: { ...shown, box, note: null } };
}

/** `state` with the session picker of `workspace`, if it's open there, saying `why` under its list. */
function refuseChange(state: AppState, workspace: string, why: string): AppState {
  const shown = state.sessions;
  if (shown.kind === "closed" || shown.workspace !== workspace) {
    return state;
  }
  return { ...state, sessions: { ...shown, note: why } };
}

/**
 * `state` once a pick in the session picker of `workspace`, opened as at `startup`, is refused
 * as `why` says: the picker open there again, saying why under its list.
 */
function refusePick(state: AppState, workspace: string, startup: boolean, why: string): AppState {
  const shown = state.sessions;
  const kept = shown.kind === "open" && shown.workspace === workspace;
  const sessions = kept
    ? { ...shown, note: why, box: SESSIONS_LIST }
    : sessionsAt(workspace, startup, why);
  return { ...state, place: refusePlace(state.place), picker: CLOSED, sessions };
}

/** `state` once it's due to ask whether to keep trying, unless it's asking or the link is up. */
function startAskingLost(state: AppState): AppState {
  const down = state.link?.kind === "reconnecting";
  return down && state.asking === "nothing" ? { ...state, asking: "lost" } : state;
}

/** `state` with `step` making its task list, given the tasks it shows and the tab they're on. */
function listTasks(
  state: AppState,
  step: (list: TaskList, shown: readonly TaskState[], tab: TaskTab | null) => TaskList,
): AppState {
  const tab = findViewTab(state.panelView);
  return { ...state, taskList: step(state.taskList, listShownTasks(state), tab) };
}

/**
 * `state` with the right panel showing `view`, the task list widened and its highlight on a row
 * of the new tab, and the conversation selected in place of a window of the sidebar it doesn't
 * show, which is left, or Flow while it shows; `state` itself if it shows `view` already.
 */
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

/**
 * `state` with the sidebar hidden, the task list left and the conversation selected in its place
 * if it was, or shown again.
 */
function toggleSidebar(state: AppState): AppState {
  return state.sidebar === "hidden" ? { ...state, sidebar: "shown" } : hideSidebar(state);
}

/**
 * `state` with the sidebar hidden, the task list left and the conversation, or Flow while it
 * shows, selected in its place if it was; `state` itself if the sidebar is already hidden.
 */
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

/** `state` with the task list selected, active and held on the task `id`, as a click does. */
function clickTaskRow(state: AppState, id: string): AppState {
  const selected = selectWindow(state, "tasks");
  return { ...selected, taskList: clickTask(selected.taskList, id) };
}

/**
 * `state` once the row of the task `id`, or the `+ new task` row, is clicked: highlighted, and
 * opening the editor on it if the list was active, as a click on the TUI's active list does;
 * else the list selected, activated and held with that row highlighted.
 */
function pickTaskRow(state: AppState, id: string): AppState {
  const active = state.selected === "tasks" && state.taskList.focus === "active";
  const clicked = clickTaskRow(state, id);
  return active ? openEditor(clicked, id === NEW_TASK_ROW ? null : id) : clicked;
}

/** `state` with the agents pane selected, active and on the agent `id`, as a click does. */
function clickAgentRow(state: AppState, id: string): AppState {
  const selected = selectWindow(state, "agents");
  return { ...selected, agentsPane: clickAgent(selected.agentsPane, id) };
}

/** `state` with the task list held, as scrolling it does; the very same if it's held already. */
function holdList(state: AppState): AppState {
  const taskList = holdTaskList(state.taskList);
  return taskList === state.taskList ? state : { ...state, taskList };
}

/**
 * `state` with the task list narrowed to the next lane the tasks on its tab run in, or all of them
 * again.
 */
function cycleLane(state: AppState): AppState {
  const present = listLanesPresent(listTabTasks(state), findRoleLanes(state));
  return {
    ...state,
    taskList: narrowTaskList(state.taskList, stepLane(state.taskList.lane, present)),
  };
}

/** The window in the centre in `state`: Flow while it shows, else the conversation. */
function findCentreWindow(state: AppState): WindowName {
  return state.flow.view === "flow" ? "flow" : "conversation";
}

/**
 * `state` with the centre showing `view`: Flow, as `openFlow` opens it, or the conversation
 * again, as `closeFlow` brings it back; `state` itself if it shows `view` already.
 */
function showCentre(state: AppState, view: CentreView): AppState {
  if (view === state.flow.view) {
    return state;
  }
  return view === "flow" ? openFlow(state) : closeFlow(state);
}

/**
 * `state` with Flow in the conversation's place: the detail pane closed, the conversation left,
 * Flow selected in place of the conversation or the prompt, and a held request's card, no longer
 * in view, asked about in the modal too. Flow's selection is the task list's highlight, as
 * `findFlowSelection` reads it.
 */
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

/** The parts of the app's state Flow's selection, and the task list row marked, come from. */
export type SelectionSource = Pick<AppState, "conversation" | "taskList" | "flow" | "selected">;

/**
 * The id of the task selected in Flow in `state`: the task list's highlight, the one owner of
 * the selection, while it's on a task of the session; none otherwise.
 */
export function findFlowSelection(
  state: Pick<SelectionSource, "conversation" | "taskList">,
): string | null {
  const highlighted = state.taskList.highlighted;
  return state.conversation.tasks.some((task) => task.id === highlighted) ? highlighted : null;
}

/**
 * The id of the item selected in Flow in `state`: Orbital's landed spoke while it's chosen, else
 * the task selected, as `findFlowSelection` has it.
 */
export function findFlowItem(
  state: Pick<SelectionSource, "conversation" | "taskList" | "flow">,
): string | null {
  return isFoldChosen(state.flow) ? LANDED_SPOKE : findFlowSelection(state);
}

/**
 * The key of the task list's row marked in `state`: its highlight while the list is active, else
 * Flow's selection while Flow shows a task selected; none otherwise.
 */
export function findMarkedTaskRow(state: SelectionSource): string | null {
  if (state.selected === "tasks" && state.taskList.focus === "active") {
    return state.taskList.highlighted;
  }
  return state.flow.view === "flow" && findFlowItem(state) !== LANDED_SPOKE
    ? findFlowSelection(state)
    : null;
}

/** `place`, a held request's card shown alone, shown with the modal too, as it can't be seen. */
function showCardModal(place: HeldPlace | null): HeldPlace | null {
  return place?.show === "card" ? { ...place, show: "card and modal" } : place;
}

/**
 * `state` with the conversation back in the centre, selected in place of Flow, marking the header
 * of Flow's selected task in the tab shown, when it shows one.
 */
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

/** The id of the latest of `entries` heading the task `id`; none for no task, or no header. */
function findTaskHeader(entries: readonly Entry[], id: string | null): number | null {
  return id === null ? null : (entries.findLast((entry) => entry.task === id)?.id ?? null);
}

/** What the toast says when the browser loses WebGL while Flow draws in 3D. */
export const WEBGL_LOST = "3D stopped: the browser lost WebGL.";

/** `state` with Flow drawn in `dimension`; `state` itself for 3D without WebGL. */
function chooseDimension(state: AppState, dimension: FlowDimension): AppState {
  if (dimension === "3d" && state.flow.webgl === "missing") {
    return state;
  }
  return { ...state, flow: { ...state.flow, dimension } };
}

/**
 * `state` once the browser lost WebGL: Flow back in 2D, with a warning toast saying so, the
 * choice kept in storage left as it was.
 */
function loseWebgl(state: AppState): AppState {
  return {
    ...chooseDimension(state, "2d"),
    toasts: addToast(state.toasts, { message: WEBGL_LOST, severity: "warning" }),
  };
}

/** `state` with Flow's selection stepped `by` items through the shown tab's order. */
function moveFlowSelection(state: AppState, by: 1 | -1): AppState {
  const order = orderFlow(readFlowSource(state));
  const id = stepFlowItem(order, findFlowItem(state), by);
  if (id === LANDED_SPOKE) {
    return chooseFold(state, "selected");
  }
  return id === null ? state : selectFlowTask(state, id);
}

/** `state` with Orbital's landed spoke chosen, shown as `show`. */
function chooseFold(state: AppState, show: FoldShow): AppState {
  return { ...state, flow: { ...state.flow, fold: show } };
}

/**
 * `state` with the item `id` selected in Flow, as a click does: Orbital's landed spoke, its
 * Landed card open and the right panel shown, if `ctrl+b` hid it; else the task, as
 * `selectFlowTask` selects it.
 */
function selectFlowItem(state: AppState, id: string): AppState {
  return id === LANDED_SPOKE
    ? chooseFold({ ...state, sidebar: "shown" }, "open")
    : selectFlowTask(state, id);
}

/**
 * `state` with the task `id` selected in Flow, highlighted in the task list, the right panel
 * switched to the tab holding it and the list widened to every lane if its lane left the task
 * out, Orbital's landed spoke no longer chosen; `state` itself if the session has no such task.
 */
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

/**
 * `state` once the user presses `enter` on Flow: the right panel shown, if `ctrl+b` hid it, on
 * Orbital's landed spoke's Landed card while the spoke is selected, else on the tab holding the
 * selected task, the task list held on its row; `state` itself while nothing is selected.
 */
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

/** `state` showing why the highlighted task ended, if it has a reason. */
function openWhy(state: AppState): AppState {
  const highlighted = state.taskList.highlighted;
  const task = findById(listShownTasks(state), highlighted);
  return task !== null && isExplained(task) ? { ...state, why: task } : state;
}

/** `state` once the `why?` after the task `id`'s reason is clicked: its row highlighted, and why. */
function clickWhy(state: AppState, id: string): AppState {
  return openWhy(clickTaskRow(state, id));
}

/**
 * `state` with the task editor open on the task `taskId`, or a new one for `null`, its note under
 * the task list cleared; or the task list saying why the task can't be edited, as the backend
 * would refuse it; the very same for a task not listed.
 */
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

/**
 * `state` with a new editor open on `task`, the task `taskId`, or a new task for `null`, its note
 * under the task list cleared.
 */
function showEditor(state: AppState, taskId: string | null, task: TaskSpec | null): AppState {
  const openings = state.openings + 1;
  const settings = findRoleSettings(state, findPromptSeat(state).name);
  const editor = openTaskEditor(openings, taskId, task, settings);
  return { ...state, editor, openings, taskList: noteTaskList(state.taskList, null) };
}

/** `state` with `edit` making its task editor, if it's open, and if `opening` is its, when given. */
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

/**
 * `state` with the task editor `opening` saying `note`, while it's open; once it's closed, or
 * another has opened, the task list says a non-null `note` instead, so a refusal still shows.
 */
function noteOpening(state: AppState, opening: number, note: string | null): AppState {
  if (state.editor?.opening === opening) {
    return editEditor(state, (editor) => noteEditor(editor, note), opening);
  }
  return note === null ? state : { ...state, taskList: noteTaskList(state.taskList, note) };
}

/** The agents of the enabled roles of the workspace the app is on in `state`, whose roles tasks take. */
export function listWorkspaceAgents(state: AppState): readonly AgentEntry[] {
  return computeLayout(state).agents;
}

/**
 * What saving the task editor in `state` does; nothing while it's closed, or while a save it sent
 * awaits the control plane's answer.
 */
export function decideEditorSave(state: AppState): Saving | null {
  const editor = state.editor;
  if (editor === null || editor.stage === "saving") {
    return null;
  }
  return decideSave(editor, state.conversation.tasks);
}

/** The command accepting the task `id` of those `state` lists; nothing unless it's a listed draft. */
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

/**
 * The app's state once `event` happened to it in `state`, a held request arriving while the
 * conversation doesn't show placed with the modal at once.
 */
export function reduce(state: AppState, event: AppEvent): AppState {
  const handle = HANDLERS[event.kind] as (state: AppState, event: AppEvent) => AppState;
  return placeUnseen(leaveNavNote(state, leaveFold(state, handle(state, event))));
}

/**
 * `next`, with Orbital's landed spoke no longer chosen once the task list's highlight or Flow's
 * filter differs from `state`'s, as selecting anything else closes the Landed card.
 */
function leaveFold(state: AppState, next: AppState): AppState {
  const moved =
    next.taskList.highlighted !== state.taskList.highlighted ||
    next.flow.filter !== state.flow.filter;
  return moved && next.flow.fold !== null ? { ...next, flow: { ...next.flow, fold: null } } : next;
}

/**
 * `next`, without the nav's note once it's on another workspace than `state`, since the note
 * speaks of a pick among the sessions of the workspace it was on.
 */
function leaveNavNote(state: AppState, next: AppState): AppState {
  const moved = next.place.workspace !== state.place.workspace;
  return moved && next.navNote !== null ? { ...next, navNote: null } : next;
}

/** When the link in `state` went down, while it's down and the app is live; else `null`. */
export function findLostSince(state: AppState): number | null {
  const link = state.link;
  return state.page === "live" && link?.kind === "reconnecting" ? link.since : null;
}
