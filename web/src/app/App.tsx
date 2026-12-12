import "./orbit.css";
import "./alt.css";
import "./shell.css";
import "./app.css";
import {
  type ActionDispatch,
  Fragment,
  type ReactNode,
  type RefObject,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
} from "react";
import { AgentsControl } from "../control/agent-keys";
import { isWatching } from "../control/app-keys";
import { ApprovalControl } from "../control/approval-keys";
import { type BatchControl, findShownBatch, isBatchShown, type ShownBatch } from "../control/batch";
import type { BatchStarting } from "../control/batchStart";
import type { Layers } from "../control/bindings";
import { ConversationBrowsing } from "../control/conversation-keys";
import { CommandDesk } from "../control/desk";
import { DetailPaneControl } from "../control/detail-keys";
import type { ExplorerControl } from "../control/explorer";
import { FlowControl } from "../control/flow-keys";
import { HaltControl } from "../control/halt-keys";
import { listKeyLayers } from "../control/key-layers";
import { NavRailControl } from "../control/nav-keys";
import { WorkspacePicking } from "../control/picker";
import { PromptControl } from "../control/prompt-keys";
import { receiveEnvelope } from "../control/received";
import { ReportsControl } from "../control/report-keys";
import { RunControl } from "../control/run-keys";
import { findShownSessions, SessionPicking } from "../control/sessions";
import { SettingsControl } from "../control/settings-keys";
import { ShortcutsControl } from "../control/shortcut-keys";
import { SpendingControl } from "../control/spending-keys";
import { TakeoverControl } from "../control/takeover-keys";
import { TaskEditing } from "../control/task-editor";
import { TaskListControl } from "../control/task-keys";
import { TriggerControl } from "../control/trigger-keys";
import { browserClipboard, type Clipboard } from "../link/clipboard";
import type { Clock } from "../link/clock";
import { type MeasureInView, measureInBrowser } from "../link/inView";
import { browserMedia, type Media } from "../link/media";
import { browserPreferences, type Preferences } from "../link/preferences";
import { checkWebGL, type WebGLSupport } from "../link/webgl";
import type { BatchSummary, ReportShown } from "../protocol";
import {
  type AppEvent,
  type AppState,
  canOpenReports,
  type DetailPane,
  findBanners,
  findCorner,
  findFlowItem,
  findHaltExplanation,
  findHeld,
  findHeldShow,
  findLostSince,
  findMarkedTaskRow,
  findPagingNote,
  findPromptSeat,
  findSettingsLine,
  findSettingsMenu,
  findSpending,
  findViewedRunning,
  INITIAL_STATE,
  isConversationalShown,
  isSeatBusy,
  isViewedReadOnly,
  isWorkspaceReadOnly,
  isWorkspaceShown,
  listTabs,
  listUnbatched,
  listWorkspaceAgents,
  markedEntry,
  reduce,
  type SessionsShown,
} from "../state/app";
import { listTabWorking } from "../state/conversation";
import {
  FLOW_3D_KEY,
  FLOW_WINDOW_KEY,
  type FlowDrawing,
  findFlowLook,
  startFlow,
} from "../state/flow";
import { drawFlow, isFlowMoving, isSameFlowAgents, listLandedCard } from "../state/flow-view";
import { findById } from "../state/ids";
import {
  chooseEvent,
  computeLostDelay,
  DISCONNECT,
  describeLinkPill,
  findLinkNotice,
  type Notice,
} from "../state/link";
import { NAV_RAIL_KEY, readNavMode } from "../state/navRail";
import { viewedName } from "../state/place";
import { listMoreActions, type RunAction } from "../state/running";
import type { TaskEditor as TaskEditorState } from "../state/taskEditor";
import { buildShownTaskList, countStages, countTabs, type TaskRowsState } from "../state/taskRows";
import { isFiring, listManualTriggers } from "../state/triggers";
import { type AgentsActions, AgentsPane } from "../ui/AgentsPane";
import { ApprovalModal } from "../ui/ApprovalModal";
import { Banners } from "../ui/Banners";
import { BatchStartDialog } from "../ui/BatchStartDialog";
import { BatchView } from "../ui/BatchView";
import { Conversation } from "../ui/Conversation";
import type { Decision } from "../ui/DecisionCard";
import { DisconnectedPage } from "../ui/DisconnectedPage";
import { ExplorerModal } from "../ui/Explorer";
import { Frame, LonePage, MenuButton } from "../ui/Frame";
import { type FlowActions, type FlowDrawn3d, FlowView } from "../ui/flow/FlowView";
import { LandedCard } from "../ui/flow/LandedCard";
import { browserThree } from "../ui/flow/three/browser";
import type { SceneWiring, ThreeWiring } from "../ui/flow/three/wiring";
import { HaltModal } from "../ui/HaltModal";
import { Inspector, type InspectorActions } from "../ui/Inspector";
import { Modal } from "../ui/Modal";
import { Nav } from "../ui/Nav";
import { PanelHead } from "../ui/PanelHead";
import { MergeHoldsPanel, PipelinePanel, UsagePanel, VerificationPanel } from "../ui/Panels";
import { type OpenMenu, Prompt } from "../ui/Prompt";
import { ReportsList, ReportsPage, ReportView } from "../ui/ReportsPage";
import { SessionPicker } from "../ui/SessionPicker";
import { SettingsPicker } from "../ui/SettingsPicker";
import { ShortcutSheet } from "../ui/ShortcutSheet";
import { SpendingModal } from "../ui/SpendingModal";
import { TaskEditor } from "../ui/TaskEditor";
import { TaskList, type TaskListActions } from "../ui/TaskList";
import { Toasts } from "../ui/Toasts";
import { TopBar } from "../ui/TopBar";
import { TriggerMenu } from "../ui/TriggerMenu";
import { useClockedDrawing } from "../ui/ticking";
import { WhyModal } from "../ui/WhyModal";
import { WorkspaceList } from "../ui/WorkspaceList";
import { WorkspacePicker } from "../ui/WorkspacePicker";
import { reviewLine } from "../view/agents";
import { askHeld, type HeldQueue, listHeldChoices, nameHeld, tellHeld } from "../view/approvals";
import { refuseAttaching } from "../view/attachments";
import {
  type BatchAction,
  confirmDeleteBatch,
  confirmStopNow,
  DELETE_BATCH_YES,
  STOP_NOW_YES,
} from "../view/batches";
import { type ChosenFile, readChosen } from "../view/batchStart";
import { noticeConfirm, TAKE_OVER_NOTICE, TAKE_OVER_YES } from "../view/confirm";
import {
  detailBody,
  detailTitle,
  findMaker,
  type Maker,
  readDetailDiff,
  readDetailHead,
  wordDetailMaker,
} from "../view/detail";
import { NARROWEST_QUERY } from "../view/nav";
import {
  findViewTab,
  listHoldLines,
  listPanelCards,
  listWaitingLines,
  type PanelCard,
  wordRunTitle,
} from "../view/panels";
import { promptPlaceholder, promptTitle } from "../view/prompt";
import {
  confirmDeleteReport,
  DELETE_REPORT_YES,
  reportMarkdown,
  reportTitle,
} from "../view/reports";
import {
  confirmDelete,
  DELETE_YES,
  describeListedRow,
  JUST_LOOK_CHOICE,
  labelNameBox,
  sessionsHint,
} from "../view/sessions";
import { filterShortcutGroups, listShortcutGroups } from "../view/shortcuts";
import { findShownTab } from "../view/tabs";
import {
  describeReason,
  subtitleTaskList,
  titleReason,
  titleTaskList,
  wordHoldPill,
  wordTaskListSub,
} from "../view/tasks";
import { describeTab, type TaskTab } from "../view/taskTabs";
import {
  pickTheme,
  readThemeChoice,
  SYSTEM_DARK_QUERY,
  stepThemeChoice,
  THEME_KEY,
  type Theme,
  type ThemeChoice,
} from "../view/theme";
import type { ToolCall } from "../view/toolCalls";
import { CANCEL_CHOICE, listRemoveChoices, REMOVE_MESSAGE, removeTitle } from "../view/workspaces";
import type { Link } from "./connect";
import { pressKey } from "./keys";
import { useNavActions, useNavLists } from "./nav";

type Dispatch = ActionDispatch<[event: AppEvent]>;

/** The windows below 1100px wide, where the right panel is a drawer, hidden as one loads. */
const NARROW_QUERY = "(width < 1100px)";

/** How often Flow runs on to now: on every tab while Live, and on Trace while a span is open. */
const TRACE_TICK_MS = 5_000;

/**
 * The app, linked to the control plane by a link `startLink` starts, anew on each reconnect,
 * timing how long it's down by `clock`, its commands sent under ids `newId` makes, copying to
 * `clipboard`, keeping the theme chosen, Flow's 2D or 3D and the nav's rail in `preferences`, following the
 * system's theme, the window's width and reduced motion through `media`, measuring how much of a
 * held request's card is in view through `inView`, and drawing Flow in 3D through `three` while
 * the browser has `webgl`, as a canvas says when it's left out.
 */
export function App({
  startLink,
  clock,
  newId,
  clipboard = browserClipboard,
  preferences = browserPreferences,
  media = browserMedia,
  inView = measureInBrowser,
  webgl,
  three = browserThree,
}: {
  readonly startLink: () => Link;
  readonly clock: Clock;
  readonly newId: () => string;
  readonly clipboard?: Clipboard;
  readonly preferences?: Preferences;
  readonly media?: Media;
  readonly inView?: MeasureInView;
  readonly webgl?: WebGLSupport;
  readonly three?: ThreeWiring;
}) {
  const [state, dispatch] = useReducer(reduce, INITIAL_STATE, (initial) => ({
    ...initial,
    flow: startFlow(
      preferences.read(FLOW_3D_KEY),
      webgl ?? checkWebGL(),
      preferences.read(FLOW_WINDOW_KEY),
    ),
    navMode: readNavMode(preferences.read(NAV_RAIL_KEY)),
  }));
  const theme = useTheme(preferences, media);
  useNarrowPanel(media, state.generation, dispatch);
  const narrow = useMatches(media, NARROWEST_QUERY);
  const link = useRef<Link | null>(null);
  const desk = useDesk(link, newId, state, dispatch);
  const [workspaces] = useState(() => new WorkspacePicking({ desk, dispatch }));
  const [sessions] = useState(() => new SessionPicking({ desk, dispatch }));
  const [browsing] = useState(() => new ConversationBrowsing({ desk, dispatch }));
  const [detail] = useState(() => new DetailPaneControl({ dispatch, clipboard, clock }));
  const [prompt] = useState(() => new PromptControl({ desk, dispatch }));
  const [tasks] = useState(() => new TaskListControl({ desk, dispatch, clipboard }));
  const [agents] = useState(() => new AgentsControl({ desk, dispatch }));
  const [editor] = useState(() => new TaskEditing({ desk, dispatch }));
  const [run] = useState(() => new RunControl({ desk, dispatch }));
  const [spending] = useState(() => new SpendingControl({ dispatch }));
  const [settings] = useState(() => new SettingsControl({ desk, dispatch }));
  const [triggers] = useState(() => new TriggerControl({ desk, dispatch }));
  const [approvals] = useState(() => new ApprovalControl({ desk, dispatch, inView }));
  const [halt] = useState(() => new HaltControl({ desk, dispatch }));
  const [takeover] = useState(() => new TakeoverControl({ desk, dispatch }));
  const [reports] = useState(() => new ReportsControl({ desk, dispatch, clipboard }));
  const [shortcuts] = useState(() => new ShortcutsControl({ dispatch }));
  const [flow] = useState(() => new FlowControl({ dispatch, preferences }));
  const [navRail] = useState(() => new NavRailControl({ dispatch, preferences, media }));
  const [scene] = useState<SceneWiring>(() => ({ ...three, media }));
  useLink(startLink, state.generation, { link, desk, dispatch, clock });
  useLostTimer(findLostSince(state), clock, dispatch);
  useWatch(isWatching(state), workspaces);
  useFillRoles(state, browsing);
  const notice = findLinkNotice(state.link, state.asking);
  const controllers = {
    workspaces,
    sessions,
    browsing,
    detail,
    prompt,
    tasks,
    agents,
    editor,
    run,
    spending,
    settings,
    triggers,
    approvals,
    halt,
    takeover,
    reports,
    shortcuts,
    flow,
    navRail,
    scene,
  };
  useKeys(listKeyLayers(state, dispatch, controllers));
  if (state.page === "disconnected") {
    return (
      <LonePage>
        <DisconnectedPage onReconnect={() => dispatch({ kind: "reconnected" })} />
      </LonePage>
    );
  }
  const choose = (choice: string) => {
    const event = chooseEvent(choice);
    if (event.kind === "disconnected") {
      link.current?.close();
    }
    dispatch(event);
  };
  return (
    <Live
      state={state}
      batch={findShownBatch(state)}
      clock={clock}
      notice={notice}
      onChoose={choose}
      theme={theme}
      narrow={narrow}
      controllers={controllers}
      dispatch={dispatch}
    />
  );
}

/**
 * The app while it's live in `state`, showing `notice`, if any, whose choices go to `onChoose`,
 * and the workspace picker or the session picker while one is open, picking workspaces and
 * sessions through `controllers`; a row clicked or focused takes the highlight, so `enter` picks
 * the same row; the conversation's clocks read `clock`, its tabs tell `dispatch` which the user
 * shows, and it, its detail pane and the prompt work through `controllers`, as does the sheet of
 * keyboard shortcuts while it shows; the nav shows the `theme` chosen, and its Disconnect picks `Disconnect` through
 * `onChoose`; it's a drawer while the window is `narrow`; the batch view shows `batch`, worked
 * out once per render.
 */
function Live({
  state,
  batch,
  clock,
  notice,
  onChoose,
  theme,
  narrow,
  controllers,
  dispatch,
}: {
  readonly state: AppState;
  readonly batch: ShownBatch | null;
  readonly clock: Clock;
  readonly notice: Notice | null;
  readonly onChoose: (choice: string) => void;
  readonly theme: ThemeStep;
  readonly narrow: boolean;
  readonly controllers: Controllers;
  readonly dispatch: Dispatch;
}) {
  const { workspaces, sessions } = controllers;
  const shown = findShownSessions(state);
  const dismissToast = useCallback(
    (id: number) => dispatch({ kind: "toastDismissed", id }),
    [dispatch],
  );
  return (
    <>
      <Shell
        state={state}
        batch={batch}
        clock={clock}
        controllers={controllers}
        dispatch={dispatch}
        nav={{ theme, narrow, onDisconnect: () => onChoose(DISCONNECT) }}
      />
      <Workspaces state={state} batch={batch} workspaces={workspaces} />
      <Explorer state={state} explorer={workspaces.explorer} />
      {shown === null ? null : <Sessions shown={shown} sessions={sessions} />}
      {state.editor === null ? null : (
        <EditorBox
          key={state.editor.opening}
          editor={state.editor}
          state={state}
          editing={controllers.editor}
        />
      )}
      {state.why === null ? null : (
        <WhyModal
          title={titleReason(state.why)}
          text={describeReason(state.why)}
          onPane={controllers.tasks.attach}
          onClose={() => dispatch({ kind: "whyClosed" })}
        />
      )}
      <Spending state={state} spending={controllers.spending} />
      <ReportAsking state={state} reports={controllers.reports} />
      {state.shortcuts.kind === "open" ? (
        <ShortcutSheet
          groups={filterShortcutGroups(listShortcutGroups(), state.shortcuts.filter)}
          filter={state.shortcuts.filter}
          onFilter={controllers.shortcuts.filter}
          onClose={controllers.shortcuts.close}
        />
      ) : null}
      {state.confirm === null ? null : (
        <Modal
          key={state.confirm.title}
          notice={noticeConfirm(state.confirm)}
          onChoose={(choice) => controllers.run.answer(state, choice === state.confirm?.yes)}
        />
      )}
      <Activation state={state} prompt={controllers.prompt} />
      <Takeover state={state} takeover={controllers.takeover} />
      <Held state={state} approvals={controllers.approvals} />
      <Halt state={state} halt={controllers.halt} />
      {notice === null ? null : <Modal key={notice.title} notice={notice} onChoose={onChoose} />}
      <Toasts shown={state.toasts.shown} clock={clock} onDismiss={dismissToast} />
    </>
  );
}

/** The theme chosen, the theme the page shows for it, and what steps it on to the next choice. */
interface ThemeStep {
  readonly choice: ThemeChoice;
  readonly shown: Theme;
  readonly onStep: () => void;
}

/**
 * What the nav needs beyond the state: the theme chosen and stepped, whether the window is narrow,
 * making it a drawer, and disconnecting.
 */
interface NavWiring {
  readonly theme: ThemeStep;
  readonly narrow: boolean;
  readonly onDisconnect: () => void;
}

/**
 * The page's columns in `state`: the nav, wired by `nav`, its Reports opening through
 * `controllers`, and a drawer on a narrow window until an item is picked; the window in the
 * centre, and the batch view, showing `batch`, or the reports filling it
 * while open; and the right panel, while neither page shows: the sidebar while a session's
 * workspace is open and `ctrl+b` leaves it shown, or the inspector, each working through
 * `controllers`, `clock` timing what runs and `dispatch` told what the user does.
 */
function Shell({
  state,
  batch,
  clock,
  controllers,
  dispatch,
  nav,
}: {
  readonly state: AppState;
  readonly batch: ShownBatch | null;
  readonly clock: Clock;
  readonly controllers: Controllers;
  readonly dispatch: Dispatch;
  readonly nav: NavWiring;
}) {
  const [open, setOpen] = useState(false);
  const lists = useNavLists(state);
  const closeDrawer = useCallback(() => setOpen(false), []);
  const listActions = useNavActions(
    state,
    controllers.workspaces,
    controllers.sessions,
    closeDrawer,
  );
  const picking = (act: () => void) => () => {
    setOpen(false);
    act();
  };
  const actions = {
    onReports: picking(() => controllers.reports.open(state)),
    onTheme: picking(nav.theme.onStep),
    onDisconnect: picking(nav.onDisconnect),
    onToggle: () => controllers.navRail.toggle(state),
  };
  const navMode = nav.narrow ? "full" : state.navMode;
  const drawer = {
    narrow: nav.narrow,
    open,
    onToggle: () => setOpen(!open),
    onClose: () => setOpen(false),
  };
  const panel = isRightPanelShown(state) ? (
    <RightPanel state={state} clock={clock} controllers={controllers} dispatch={dispatch} />
  ) : null;
  const top = isWorkspaceShown(state) ? (
    <TopBarBox
      state={state}
      lead={nav.narrow ? <MenuButton drawer={drawer} /> : null}
      controllers={controllers}
      dispatch={dispatch}
    />
  ) : null;
  return (
    <Frame
      navMode={navMode}
      top={top}
      page={<Page state={state} batch={batch} controllers={controllers} />}
      nav={
        <Nav
          mode={navMode}
          pill={describeLinkPill(state.link)}
          lists={lists}
          listActions={listActions}
          theme={nav.theme.choice}
          reportsEnabled={canOpenReports(state)}
          actions={actions}
          clock={clock}
        />
      }
      panel={panel}
      drawer={drawer}
    >
      <div className="desk">
        <Window
          state={state}
          clock={clock}
          theme={nav.theme.shown}
          controllers={controllers}
          dispatch={dispatch}
        />
      </div>
    </Frame>
  );
}

/**
 * The page filling the centre column in `state`, if one does: the batch view, showing `batch`,
 * or the reports, each working through `controllers`.
 */
function Page({
  state,
  batch,
  controllers,
}: {
  readonly state: AppState;
  readonly batch: ShownBatch | null;
  readonly controllers: Controllers;
}) {
  return (
    <>
      <Batch state={state} shown={batch} batch={controllers.workspaces.batch} />
      <Reports state={state} reports={controllers.reports} />
    </>
  );
}

/**
 * The right panel in `state`: the detail pane's inspector while it's open, even while `ctrl+b`
 * hides the sidebar, else the sidebar, each working through `controllers`, `clock` timing what
 * runs and `dispatch` told what the user does.
 */
function RightPanel({
  state,
  clock,
  controllers,
  dispatch,
}: {
  readonly state: AppState;
  readonly clock: Clock;
  readonly controllers: Controllers;
  readonly dispatch: Dispatch;
}) {
  const pane = state.detail;
  if (pane.kind === "open") {
    return <InspectorBox state={state} pane={pane} detail={controllers.detail} />;
  }
  return <Sidebar state={state} clock={clock} controllers={controllers} dispatch={dispatch} />;
}

/**
 * Whether the right panel shows in `state`: while the detail pane is open, or the sidebar shows,
 * and no page fills the centre, as the page takes the panel's width.
 */
function isRightPanelShown(state: AppState): boolean {
  return !isPageShown(state) && (state.detail.kind === "open" || isSidebarShown(state));
}

/** Whether a page fills the centre column in `state`: the batch view or the reports. */
function isPageShown(state: AppState): boolean {
  return isBatchShown(state) || state.reports.kind !== "closed";
}

/** Whether the sidebar shows in `state`: on a workspace, welcomed, while `ctrl+b` leaves it. */
function isSidebarShown(state: AppState): boolean {
  return isWorkspaceShown(state) && state.sidebar === "shown";
}

/**
 * The top bar of the session viewed in `state`, after `lead`: its name, the switch between the
 * conversation and Flow, whether it runs and why merges are held, then Stop run, the Triggers menu, the `⋯` menu and the sidebar toggle, working
 * through `controllers`, the toggle told to `dispatch` as `ctrl+b` is.
 */
function TopBarBox({
  state,
  lead,
  controllers,
  dispatch,
}: {
  readonly state: AppState;
  readonly lead: ReactNode;
  readonly controllers: Pick<Controllers, "run" | "triggers" | "flow">;
  readonly dispatch: Dispatch;
}) {
  const { run, triggers, flow } = controllers;
  const status = {
    name: viewedName(state.place, state.workspaces),
    running: findViewedRunning(state),
    held: wordHoldPill(state.mergeHolds),
  };
  const offered = run.offers(state);
  const actions = {
    offered,
    more: listMoreActions(state.mergeHolds, offered),
    onAct: (action: RunAction) => run.act(state, action),
    sidebarShown: isSidebarShown(state),
    onToggleSidebar: () => dispatch({ kind: "sidebarToggled" }),
  };
  return (
    <TopBar
      lead={lead}
      status={status}
      views={{ shown: state.flow.view, onView: flow.show }}
      actions={actions}
      triggers={
        <TriggerMenu
          triggers={listManualTriggers(state)}
          enabled={isFiring(state)}
          onFire={(trigger) => triggers.fire(state, trigger)}
        />
      }
    />
  );
}

/**
 * The workspace picker open in `state`, if it is, its rows highlighted, picked and removed through
 * `workspaces`, with the modal asking whether to stop serving a workspace while it asks; while the
 * batch view fills the centre in its place, showing `batch`, only the confirmation that asks.
 */
function Workspaces({
  state,
  batch,
  workspaces,
}: {
  readonly state: AppState;
  readonly batch: ShownBatch | null;
  readonly workspaces: WorkspacePicking;
}) {
  const picker = state.picker;
  if (picker.kind === "closed") {
    return null;
  }
  const removing = picker.removing;
  return (
    <>
      {batch !== null ? null : (
        <WorkspacePicker
          workspaces={listUnbatched(state)}
          cloning={state.cloning}
          batches={state.batches}
          agents={state.agents}
          highlighted={picker.highlighted}
          note={picker.note}
          onWorkspace={state.place.workspace !== null}
          onPick={(index) => workspaces.click(state, index)}
          onRemove={(index) => workspaces.clickRemove(state, index)}
          onHighlight={(index) => workspaces.highlight(index)}
        />
      )}
      {removing.kind === "asking" ? (
        <Modal
          key={removing.workspace.id}
          notice={{
            title: removeTitle(removing.workspace),
            message: REMOVE_MESSAGE,
            choices: listRemoveChoices(removing.workspace),
          }}
          escaping={CANCEL_CHOICE}
          onChoose={(choice) => workspaces.answer(state, choice)}
        />
      ) : null}
      <BatchAsking state={state} shown={batch} batch={workspaces.batch} />
      <BatchStart state={state} starting={workspaces.starting} />
    </>
  );
}

/**
 * The dialog starting a batch from files over the workspace picker in `state`, if it's open,
 * choosing, starting and going back through `starting`.
 */
function BatchStart({
  state,
  starting,
}: {
  readonly state: AppState;
  readonly starting: BatchStarting;
}) {
  const picker = state.picker;
  if (picker.kind === "closed" || picker.starting.kind === "closed") {
    return null;
  }
  return (
    <OpenBatchStart
      state={state}
      starting={starting}
      chosen={picker.starting.chosen}
      note={picker.starting.note}
    />
  );
}

/**
 * The open dialog starting a batch from `chosen`, saying `note`, the files read once per choice
 * rather than on every render, choosing, starting and going back through `starting`.
 */
function OpenBatchStart({
  state,
  starting,
  chosen,
  note,
}: {
  readonly state: AppState;
  readonly starting: BatchStarting;
  readonly chosen: readonly ChosenFile[];
  readonly note: string | null;
}) {
  const read = useMemo(() => readChosen(chosen), [chosen]);
  return (
    <BatchStartDialog
      chosen={read}
      note={note}
      actions={{
        onChoose: (files) => void starting.choose(files),
        onStart: () => starting.start(state),
        onBack: starting.back,
      }}
    />
  );
}

/**
 * The batch view open in `state`, `shown`, if it is, as a page filling the centre column, its
 * rows picked and its batch acted on through `batch`.
 */
function Batch({
  state,
  shown,
  batch,
}: {
  readonly state: AppState;
  readonly shown: ShownBatch | null;
  readonly batch: BatchControl;
}) {
  if (shown === null) {
    return null;
  }
  const { view, batch: summary, rows } = shown;
  const actions = {
    onPick: (index: number) => batch.click(state, index),
    onHighlight: batch.highlight,
    onChip: batch.pressChip,
    onFilter: batch.filterByText,
    onAct: (act: BatchAction) => batch.act(state, act),
    onBack: batch.back,
  };
  return (
    <BatchView
      batch={summary}
      rows={rows}
      filter={view.filter}
      workspaces={state.workspaces}
      highlighted={view.highlighted}
      note={view.note}
      actions={actions}
    />
  );
}

/**
 * The confirmation the batch view open in `state`, `shown`, asks, while it asks, answered through
 * `batch`.
 */
function BatchAsking({
  state,
  shown,
  batch,
}: {
  readonly state: AppState;
  readonly shown: ShownBatch | null;
  readonly batch: BatchControl;
}) {
  if (shown === null || shown.view.asking === "nothing") {
    return null;
  }
  return (
    <BatchConfirm
      key={shown.view.asking}
      asking={shown.view.asking}
      batch={shown.batch}
      onAnswer={(confirmed) => batch.answer(state, confirmed)}
    />
  );
}

/**
 * The modal asking whether to stop `batch` now or delete it, as `asking` says, `onAnswer` hearing
 * whether the user confirmed.
 */
function BatchConfirm({
  asking,
  batch,
  onAnswer,
}: {
  readonly asking: "stop_now" | "delete";
  readonly batch: BatchSummary;
  readonly onAnswer: (confirmed: boolean) => void;
}) {
  const deleting = asking === "delete";
  const yes = deleting ? DELETE_BATCH_YES : STOP_NOW_YES;
  const notice = deleting ? confirmDeleteBatch(batch.name) : confirmStopNow(batch);
  return <Modal notice={notice} onChoose={(choice) => onAnswer(choice === yes)} />;
}

/**
 * The modal asking about the request held first in `state`, while it shows over its card, decided
 * through `approvals`.
 */
function Held({
  state,
  approvals,
}: {
  readonly state: AppState;
  readonly approvals: ApprovalControl;
}) {
  const request = findHeld(state);
  if (request === null || findHeldShow(state) !== "card and modal") {
    return null;
  }
  return (
    <ApprovalModal
      key={tellHeld(request)}
      title={nameHeld(request)}
      question={askHeld(request)}
      choices={listHeldChoices(request)}
      onDecide={(decision) => approvals.decide(request, decision)}
    />
  );
}

/**
 * The offer to make the session viewed the active one in `state`, while it shows, answered
 * through the `prompt`; `esc` just looks.
 */
function Activation({
  state,
  prompt,
}: {
  readonly state: AppState;
  readonly prompt: PromptControl;
}) {
  const offer = state.activation;
  if (offer === null) {
    return null;
  }
  return (
    <Modal
      key={offer.session}
      notice={offer}
      escaping={JUST_LOOK_CHOICE}
      onChoose={(choice) => prompt.choose(state, choice)}
    />
  );
}

/**
 * The offer of the repository in `state`, while it asks, answered through `takeover`: staying
 * read-only first, so `esc` and a stray `enter` keep it so.
 */
function Takeover({
  state,
  takeover,
}: {
  readonly state: AppState;
  readonly takeover: TakeoverControl;
}) {
  if (state.takeover !== "asking") {
    return null;
  }
  return (
    <Modal
      notice={TAKE_OVER_NOTICE}
      onChoose={(choice) => takeover.answer(choice === TAKE_OVER_YES)}
    />
  );
}

/**
 * The storage halt's modal in `state`, while it's open, trying again, scrolled and closed by
 * `halt`.
 */
function Halt({ state, halt }: { readonly state: AppState; readonly halt: HaltControl }) {
  const explanation = findHaltExplanation(state);
  if (explanation === null) {
    return null;
  }
  return (
    <HaltModal
      explanation={explanation}
      onPane={halt.attach}
      onRetry={halt.retry}
      onClose={halt.close}
    />
  );
}

/** The breakdown of usage by role in `state`, while it shows, scrolled and closed by `spending`. */
function Spending({
  state,
  spending,
}: {
  readonly state: AppState;
  readonly spending: SpendingControl;
}) {
  if (state.spending === "closed") {
    return null;
  }
  return (
    <SpendingModal text={findSpending(state)} onPane={spending.attach} onClose={spending.close} />
  );
}

/**
 * The settings picker open in `state`, if one is, as a menu for its chip in the composer,
 * highlighted and picked by `settings`.
 */
function findOpenMenu(state: AppState, settings: SettingsControl): OpenMenu | null {
  const shown = findSettingsMenu(state);
  if (shown === null) {
    return null;
  }
  return {
    picker: shown.picker,
    node: (
      <SettingsPicker
        key={shown.menu.title}
        menu={shown.menu}
        highlighted={shown.highlighted}
        onPick={(index) => settings.pick(state, index)}
        onHighlight={settings.highlight}
        onClose={settings.close}
      />
    ),
  };
}

/**
 * The banners over the composer in `state`, the storage halt's trying again through `halt` and
 * the read-only view's making the session active through `prompt`.
 */
function BannerBox({
  state,
  halt,
  prompt,
}: {
  readonly state: AppState;
  readonly halt: HaltControl;
  readonly prompt: PromptControl;
}) {
  return (
    <Banners
      banners={findBanners(state)}
      onRetry={halt.retry}
      onActivate={() => prompt.submit(state)}
    />
  );
}

/**
 * The explorer open over the workspace picker in `state`, if it is, browsing, typed in and adding
 * through `explorer`.
 */
function Explorer({
  state,
  explorer,
}: {
  readonly state: AppState;
  readonly explorer: ExplorerControl;
}) {
  const picker = state.picker;
  if (picker.kind === "closed" || picker.explorer.kind === "closed") {
    return null;
  }
  return (
    <ExplorerModal
      explorer={picker.explorer}
      actions={{
        onChoose: (index) => explorer.click(state, index),
        onHighlight: explorer.highlight,
        onAdd: (index) => explorer.addAt(state, index),
        onUp: () => explorer.up(state),
        onHidden: explorer.toggleHidden,
        onBack: explorer.back,
        onType: explorer.type,
        onSubmit: (text) => explorer.submit(text),
        onFocus: explorer.focus,
      }}
    />
  );
}

/**
 * The workspace's reports open in `state`, if they are, as a page filling the centre column:
 * their list, with the report shown beside it, each working through `reports`.
 */
function Reports({
  state,
  reports,
}: {
  readonly state: AppState;
  readonly reports: ReportsControl;
}) {
  const shelf = state.reports;
  if (shelf.kind === "closed") {
    return null;
  }
  const box = shelf.box;
  const actions = {
    onShow: (index: number) => reports.show(state, index),
    onHighlight: reports.highlight,
    onDelete: reports.askDelete,
    onClose: reports.back,
  };
  return (
    <ReportsPage
      list={
        <ReportsList reports={shelf.reports} highlighted={shelf.highlighted} actions={actions} />
      }
      report={
        box.kind === "showing" ? (
          <ShownReport
            key={box.report.id}
            report={box.report}
            note={box.note}
            state={state}
            reports={reports}
          />
        ) : null
      }
    />
  );
}

/** The confirmation asked before deleting a report in `state`, while it asks, answered through `reports`. */
function ReportAsking({
  state,
  reports,
}: {
  readonly state: AppState;
  readonly reports: ReportsControl;
}) {
  const shelf = state.reports;
  if (shelf.kind === "closed" || shelf.box.kind !== "deleting") {
    return null;
  }
  const report = shelf.box.report;
  return (
    <Modal
      key={report.id}
      notice={confirmDeleteReport(report)}
      onChoose={(choice) => reports.answer(state, choice === DELETE_REPORT_YES)}
    />
  );
}

/**
 * The `report` shown beside the list, saying `note`, if any, copied and scrolled through `reports`
 * as `state`, the latest, has it; its title and markdown are worked out once per report, so the
 * report re-renders only when it or its note changes.
 */
function ShownReport({
  report,
  note,
  state,
  reports,
}: {
  readonly report: ReportShown;
  readonly note: string | null;
  readonly state: AppState;
  readonly reports: ReportsControl;
}) {
  const latest = useRef(state);
  latest.current = state;
  const title = useMemo(() => reportTitle(report), [report]);
  const markdown = useMemo(() => reportMarkdown(report), [report]);
  const copy = useCallback(() => reports.copy(latest.current), [reports]);
  return (
    <ReportView
      title={title}
      markdown={markdown}
      note={note}
      onPane={reports.attach}
      onCopy={copy}
      onBack={reports.back}
    />
  );
}

/**
 * The task `editor` open in `state`, headed with the task it edits as `state` holds it, typed in,
 * picked in and saved through `editing`.
 */
function EditorBox({
  editor,
  state,
  editing,
}: {
  readonly editor: TaskEditorState;
  readonly state: AppState;
  readonly editing: TaskEditing;
}) {
  const latest = useRef(state);
  latest.current = state;
  const actions = useMemo(
    () => ({
      onType: editing.type,
      onRole: editing.pickRole,
      onPick: editing.pick,
      onSave: () => editing.save(latest.current),
      onCancel: editing.cancel,
    }),
    [editing],
  );
  const offered = {
    agents: listWorkspaceAgents(state),
    choices: state.modelChoices,
    ids: state.modelIds,
  };
  const task = findById(state.conversation.tasks, editor.taskId);
  return <TaskEditor editor={editor} task={task} offered={offered} actions={actions} />;
}

/**
 * The session picker `shown`, its rows highlighted, picked, renamed and deleted, its name typed
 * and its sessions started through `sessions`, with the modal asking before a delete while it
 * asks.
 */
function Sessions({
  shown,
  sessions,
}: {
  readonly shown: SessionsShown;
  readonly sessions: SessionPicking;
}) {
  const picker = shown.picker;
  const box = picker.box;
  const actions = {
    onPick: (index: number) => sessions.click(shown, index),
    onHighlight: (index: number) => sessions.highlight(index),
    onRename: (index: number) => sessions.clickRename(shown, index),
    onRemove: (index: number) => sessions.clickRemove(shown, index),
    onName: (text: string) => sessions.name(text),
    onSubmit: (text: string) => sessions.submit(shown, text),
  };
  return (
    <>
      <SessionPicker
        rows={shown.rows.map(describeListedRow)}
        highlighted={picker.highlighted}
        note={picker.note}
        hint={sessionsHint(picker.startup, box.kind)}
        box={box}
        submitLabel={labelNameBox(box.kind)}
        actions={actions}
      />
      {box.kind === "deleting" ? (
        <Modal
          key={box.session}
          notice={confirmDelete(box.name)}
          onChoose={(choice) => sessions.answer(shown, choice === DELETE_YES)}
        />
      ) : null}
    </>
  );
}

/**
 * The window the centre shows in `state`: `Connecting…` until the control plane welcomes the app,
 * then the workspaces served until it's on one, each over the banners, then the conversation of
 * the session it views, as `ConversationBox` shows it, and the composer under it, with the
 * banners over it, or Flow in their place, over the banners, its 3D coloured for the `theme` the
 * page shows, each working through `controllers`.
 */
function Window({
  state,
  clock,
  theme,
  controllers,
  dispatch,
}: {
  readonly state: AppState;
  readonly clock: Clock;
  readonly theme: Theme;
  readonly controllers: Controllers;
  readonly dispatch: Dispatch;
}) {
  const { browsing, approvals, prompt, halt } = controllers;
  const banners = <BannerBox state={state} halt={halt} prompt={prompt} />;
  if (state.serverVersion === null) {
    return (
      <>
        <p className="status-text">Connecting…</p>
        <div className="banners">{banners}</div>
      </>
    );
  }
  if (!isWorkspaceShown(state)) {
    return (
      <>
        <WorkspaceList workspaces={state.workspaces} />
        <div className="banners">{banners}</div>
      </>
    );
  }
  if (state.flow.view === "flow") {
    return (
      <>
        <FlowBox
          state={state}
          clock={clock}
          flow={controllers.flow}
          drawn={{ scene: controllers.scene, theme }}
        />
        <div className="banners">{banners}</div>
      </>
    );
  }
  const readOnly = isViewedReadOnly(state);
  return (
    <>
      <ConversationBox
        state={state}
        readOnly={readOnly}
        clock={clock}
        browsing={browsing}
        approvals={approvals}
        dispatch={dispatch}
      />
      <PromptBox state={state} banners={banners} controllers={controllers} dispatch={dispatch} />
    </>
  );
}

/**
 * The Flow view of the session viewed in `state`, in the conversation's place, working through
 * `flow`: its drawing of the tasks its filter keeps worked out again only when they or what the
 * filter reads change, not on each transcript event or agent's call, and, on Trace while a span
 * is open, each tick of `clock`, as its waterfall runs to now; its drawing dimmed while the link
 * is down, and drawn in 3D through `drawn`'s `scene`, in the colours of its `theme`, while Flow's
 * dimension says so.
 */
function FlowBox({
  state,
  clock,
  flow,
  drawn: { scene, theme },
}: {
  readonly state: AppState;
  readonly clock: Clock;
  readonly flow: FlowControl;
  readonly drawn: Pick<FlowDrawn3d, "scene" | "theme">;
}) {
  const { flow: shown, waitingToMerge, mergeHolds, held } = state;
  const { tasks: listed } = state.conversation;
  const agents = useSteady(state.agentsPane.rows, isSameFlowAgents);
  const source = useMemo(
    () => ({ tasks: listed, flow: shown, waitingToMerge, mergeHolds, held, agents }),
    [listed, shown, waitingToMerge, mergeHolds, held, agents],
  );
  const draw = useCallback((now: number) => drawFlow(source, now), [source]);
  const isMoving = useCallback(
    (drawn: FlowDrawing) => isFlowMoving(drawn, shown.window, shown.dimension),
    [shown.window, shown.dimension],
  );
  const drawing = useClockedDrawing(clock, draw, isMoving, TRACE_TICK_MS);
  const actions = useMemo<FlowActions>(
    () => ({
      onTab: flow.pickTab,
      onFilter: flow.filter,
      onTask: flow.selectTask,
      onSelect: flow.selectWindow,
      onDimension: flow.chooseDimension,
      onWindow: flow.chooseWindow,
      onLost: flow.loseWebgl,
    }),
    [flow],
  );
  const drawn = useMemo(
    () => ({ dimension: shown.dimension, webgl: shown.webgl, scene, theme }),
    [shown.dimension, shown.webgl, scene, theme],
  );
  return (
    <FlowView
      tab={shown.tab}
      filter={shown.filter}
      window={shown.window}
      drawing={drawing}
      empty={listed.length === 0}
      chosen={findFlowItem(state)}
      selected={state.selected === "flow"}
      look={findFlowLook(state.link)}
      drawn={drawn}
      actions={actions}
    />
  );
}

/**
 * The sidebar, in the right panel's column: its header, switching between the Work, Reviews and
 * Checks tabs as told to `dispatch`, saying what the session viewed in `state` has spent and
 * running its tasks through `controllers`, then, in its body, which scrolls, the Landed card first
 * while the shown Flow tab's summary of earlier work is open, a click on one of its tasks selecting it, then the tab's cards in
 * order: the pipeline row on Work, counting its tasks by stage, the task list on Work or Reviews, the verification steps, headed with the run's title, a
 * running one timed by `clock`, selected by a click told to `dispatch`, the agents, the usage
 * limits once reported, whose head opens the breakdown by role where `u` does, and the holds on
 * merges with the work waiting to merge. Only the tab's cards are built, and the tab counts and
 * the holds' lines are worked out again only when the tasks, holds or waiting work change, not on
 * each transcript event.
 */
function Sidebar({
  state,
  clock,
  controllers,
  dispatch,
}: {
  readonly state: AppState;
  readonly clock: Clock;
  readonly controllers: Controllers;
  readonly dispatch: Dispatch;
}) {
  const { run, tasks, agents, spending, flow: flowControl } = controllers;
  const selectSteps = useCallback(
    () => dispatch({ kind: "windowSelected", window: "steps" }),
    [dispatch],
  );
  const { tasks: listed } = state.conversation;
  const stages = useMemo(
    () => countStages(listed, state.waitingToMerge),
    [listed, state.waitingToMerge],
  );
  const counts = useMemo(() => countTabs(listed), [listed]);
  const { flow, waitingToMerge, mergeHolds, held } = state;
  const agentRows = useSteady(state.agentsPane.rows, isSameFlowAgents);
  const landed = useMemo(
    () =>
      listLandedCard({ tasks: listed, flow, waitingToMerge, mergeHolds, held, agents: agentRows }),
    [listed, flow, waitingToMerge, mergeHolds, held, agentRows],
  );
  const holds = useMemo(() => listHoldLines(state.mergeHolds), [state.mergeHolds]);
  const waiting = useMemo(
    () => listWaitingLines(state.waitingToMerge, listed),
    [state.waitingToMerge, listed],
  );
  const cards: Readonly<Record<PanelCard, () => ReactNode>> = {
    pipeline: () => <PipelinePanel stages={stages} />,
    tasks: () => <TaskListBox state={state} tasks={tasks} />,
    steps: () => (
      <VerificationPanel
        verification={state.conversation.verification}
        run={wordRunTitle(state.conversation.verification, listed)}
        clock={clock}
        selected={state.selected === "steps"}
        onSelect={selectSteps}
      />
    ),
    usage: () => (
      <UsagePanel
        report={state.usage}
        clock={clock}
        onSpending={isConversationalShown(state) ? spending.open : null}
      />
    ),
    agents: () => <AgentsBox state={state} agents={agents} />,
    holds: () => <MergeHoldsPanel holds={holds} waiting={waiting} />,
  };
  return (
    <aside className="panel" aria-label="Sidebar">
      <PanelHead
        view={state.panelView}
        counts={counts}
        onView={(view) => dispatch({ kind: "panelViewShown", view })}
        spent={subtitleTaskList(state.conversation.spent)}
        runOffered={run.offers(state).has("run")}
        onRun={() => run.act(state, "run")}
      />
      <div className="panel-body">
        {landed === null ? null : <LandedCard tasks={landed} onTask={flowControl.selectTask} />}
        {listPanelCards(state.panelView).map((card) => (
          <Fragment key={card}>{cards[card]()}</Fragment>
        ))}
      </div>
    </aside>
  );
}

/**
 * The agents running in the session viewed in `state`, moved through and cancelled by `agents`,
 * subtitled with whether its review is paused, as the TUI's pane is.
 */
function AgentsBox({
  state,
  agents,
}: {
  readonly state: AppState;
  readonly agents: AgentsControl;
}) {
  const { rows, highlighted, focus } = state.agentsPane;
  const selected = state.selected === "agents";
  const actions = useMemo<AgentsActions>(
    () => ({ onSelect: agents.select, onRow: agents.click, onCancel: agents.cancel }),
    [agents],
  );
  return (
    <AgentsPane
      rows={rows}
      subtitle={reviewLine(state.review)}
      highlighted={highlighted}
      selected={selected}
      active={selected && focus === "active"}
      actions={actions}
    />
  );
}

/**
 * The task list of the session viewed in `state`, moved through by `tasks`, named as merges are
 * held and as it's held and narrowed, its head noting the task it follows, following the active
 * task while it isn't held, its rows grouped by review or origin on Reviews. Its rows are built again
 * only when the parts of `state` they come from change, the conversation's tasks but not its
 * transcript.
 */
function TaskListBox({
  state,
  tasks,
}: {
  readonly state: AppState;
  readonly tasks: TaskListControl;
}) {
  const { workspaces, place, triggers, taskList, waitingToMerge, panelView } = state;
  const { tasks: listed } = state.conversation;
  const rowsState = useMemo<TaskRowsState>(
    () => ({
      workspaces,
      place,
      triggers,
      conversation: { tasks: listed },
      taskList,
      waitingToMerge,
      panelView,
    }),
    [workspaces, place, triggers, listed, taskList, waitingToMerge, panelView],
  );
  const { rows, groups, follows } = useMemo(() => buildShownTaskList(rowsState), [rowsState]);
  const latest = useRef(state);
  latest.current = state;
  const actions = useMemo<TaskListActions>(
    () => ({
      onSelect: tasks.select,
      onRow: tasks.click,
      onPick: tasks.pick,
      onHold: tasks.hold,
      onWhy: tasks.why,
      onEdit: tasks.edit,
      onAccept: (id) => tasks.accept(latest.current, id),
      onRemove: (id) => tasks.remove(latest.current, id),
    }),
    [tasks],
  );
  const tab = findViewTab(panelView) as TaskTab;
  return (
    <TaskList
      tab={tab}
      title={titleTaskList(taskList.following, taskList.lane, state.mergeHolds)}
      sub={
        describeTab(tab).sub === "review"
          ? reviewLine(state.review)
          : wordTaskListSub(taskList.following, follows, taskList.lane)
      }
      rows={rows}
      groups={groups}
      note={taskList.note}
      marked={findMarkedTaskRow(state)}
      follows={follows}
      selected={state.selected === "tasks"}
      active={state.selected === "tasks" && taskList.focus === "active"}
      actions={actions}
    />
  );
}

/**
 * The conversation of the session viewed in `state`, while it's viewed `readOnly`, its working
 * row timed by `clock`, the tab the user clicks told to `dispatch`, moved through by `browsing`,
 * its card asking about the request held first decided and measured through `approvals`.
 * Its tabs, working row and callbacks keep their identity while the parts of `state` they come
 * from do, so the conversation, which renders again only when its props change, isn't laid out
 * again for each character typed in the prompt.
 */
function ConversationBox({
  state,
  readOnly,
  clock,
  browsing,
  approvals,
  dispatch,
}: {
  readonly state: AppState;
  readonly readOnly: boolean;
  readonly clock: Clock;
  readonly browsing: ConversationBrowsing;
  readonly approvals: ApprovalControl;
  readonly dispatch: Dispatch;
}) {
  const { workspaces, place, triggers, conversation, tabs } = state;
  const strip = useMemo(
    () => listTabs({ workspaces, place, triggers, conversation, tabs }),
    [workspaces, place, triggers, conversation, tabs],
  );
  const shown = findShownTab(strip, tabs.active).key;
  const working = useMemo(() => listTabWorking(conversation, shown), [conversation, shown]);
  const latest = useRef(state);
  latest.current = state;
  const showTab = useCallback(
    (key: string | null) => dispatch({ kind: "tabShown", key }),
    [dispatch],
  );
  const askEarlier = useCallback(() => browsing.earlier(latest.current, "scroll"), [browsing]);
  const decision = useDecision(state.held, approvals);
  return (
    <Conversation
      key={conversation.generation}
      name={viewedName(place, workspaces)}
      readOnly={readOnly}
      selected={state.selected === "conversation"}
      entries={conversation.entries}
      tasks={conversation.tasks}
      tabs={strip}
      active={tabs.active}
      thinking={tabs.thinking}
      browsing={state.browsing}
      note={findPagingNote(state)}
      onTab={showTab}
      onSelect={browsing.select}
      onMark={browsing.mark}
      onToggle={browsing.toggle}
      onToggleGroup={browsing.toggleGroup}
      onTop={askEarlier}
      working={working}
      roles={conversation.roles}
      clock={clock}
      corner={findCorner(state)}
      decision={decision}
    />
  );
}

/**
 * The card asking about the first of the requests `held`, if any, counting those waiting after
 * it, decided and measured through `approvals`; the very same while `held` is.
 */
function useDecision(held: HeldQueue, approvals: ApprovalControl): Decision | null {
  return useMemo(() => {
    const [request] = held;
    return request === undefined
      ? null
      : {
          request,
          waiting: held.length - 1,
          onDecide: approvals.decide,
          onPlace: approvals.place,
        };
  }, [held, approvals]);
}

/**
 * The composer in `state`, under `banners`, talking to the shown tab's conversational role, or
 * the planner, typed in and sent through the `controllers`' prompt, with that role's settings
 * chips, which open their pickers through its settings; its placeholder names that role, and its
 * recipient chip talks to the next one, as `alt+t` does, told to `dispatch`.
 */
function PromptBox({
  state,
  banners,
  controllers,
  dispatch,
}: {
  readonly state: AppState;
  readonly banners: ReactNode;
  readonly controllers: Controllers;
  readonly dispatch: Dispatch;
}) {
  const { prompt, settings } = controllers;
  const seat = findPromptSeat(state);
  return (
    <Prompt
      banners={banners}
      title={promptTitle(seat.name, isSeatBusy(state, seat), isWorkspaceReadOnly(state))}
      placeholder={promptPlaceholder(seat.label)}
      text={state.prompt.text}
      files={state.prompt.files}
      attachRefusal={refuseAttaching(seat.name)}
      note={state.prompt.note}
      selected={state.selected === "prompt"}
      seat={seat}
      settings={findSettingsLine(state)}
      menu={findOpenMenu(state, settings)}
      actions={{
        onRecipient: () => dispatch({ kind: "conversationsCycled" }),
        onSettings: settings.open,
        onSend: () => prompt.submit(state),
        onAttach: (files) => prompt.attachFiles(state, files),
        onRemove: prompt.removeFile,
      }}
      onBox={prompt.attach}
      onType={prompt.type}
      onSelect={prompt.select}
    />
  );
}

/**
 * The detail pane's inspector in `state`, the `pane` open, on the marked entry's call, saying
 * who made it, shown by `detail`, its Copy button copying as `y` does.
 */
function InspectorBox({
  state,
  pane,
  detail,
}: {
  readonly state: AppState;
  readonly pane: Extract<DetailPane, { kind: "open" }>;
  readonly detail: DetailPaneControl;
}) {
  const entry = markedEntry(state);
  const latest = useRef(state);
  latest.current = state;
  const actions = useMemo<InspectorActions>(
    () => ({
      onPane: detail.attach,
      onSelect: detail.select,
      onCopy: () => detail.copy(latest.current),
      onClose: detail.close,
    }),
    [detail],
  );
  const selected = state.selected === "detail";
  return (
    <OpenInspector
      call={entry?.call ?? null}
      maker={findMaker(state, entry)}
      note={pane.note}
      selected={selected}
      active={selected && pane.focus === "active"}
      actions={actions}
    />
  );
}

/**
 * The open inspector on `call`, made by `maker`, saying `note`, its head accented while `selected`
 * or `active`, what the user does told to `actions`; what it shows of the call is
 * built again only when the call changes, so events elsewhere don't rebuild a large diff.
 */
function OpenInspector({
  call,
  maker,
  note,
  selected,
  active,
  actions,
}: {
  readonly call: ToolCall | null;
  readonly maker: Maker;
  readonly note: string | null;
  readonly selected: boolean;
  readonly active: boolean;
  readonly actions: InspectorActions;
}) {
  const { agent, task, role } = maker;
  const label = useMemo(() => detailTitle(call), [call]);
  const head = useMemo(() => readDetailHead(call), [call]);
  const diff = useMemo(() => readDetailDiff(call), [call]);
  const rows = useMemo(() => detailBody(call), [call]);
  const shown = useMemo(
    () => ({ label, head, maker: wordDetailMaker(agent, task), role, diff, rows, note }),
    [label, head, agent, task, role, diff, rows, note],
  );
  return (
    <Inspector
      shown={shown}
      shows={call?.callId ?? null}
      selected={selected}
      active={active}
      actions={actions}
    />
  );
}

/** The controllers the app binds keys and works through. */
interface Controllers {
  readonly workspaces: WorkspacePicking;
  readonly sessions: SessionPicking;
  readonly browsing: ConversationBrowsing;
  readonly detail: DetailPaneControl;
  readonly prompt: PromptControl;
  readonly tasks: TaskListControl;
  readonly agents: AgentsControl;
  readonly editor: TaskEditing;
  readonly run: RunControl;
  readonly spending: SpendingControl;
  readonly settings: SettingsControl;
  readonly triggers: TriggerControl;
  readonly approvals: ApprovalControl;
  readonly halt: HaltControl;
  readonly takeover: TakeoverControl;
  readonly reports: ReportsControl;
  readonly shortcuts: ShortcutsControl;
  readonly flow: FlowControl;
  readonly navRail: NavRailControl;
  readonly scene: SceneWiring;
}

/**
 * The desk sending the app's commands through `link`, under ids `newId` makes, naming where
 * `state` is unless a command says where it goes; a refusal nothing awaits shows in the
 * conversation, as the TUI's does, or under the workspace list before a workspace is open.
 */
function useDesk(
  link: RefObject<Link | null>,
  newId: () => string,
  state: AppState,
  dispatch: Dispatch,
): CommandDesk {
  const place = useRef(state.place);
  place.current = state.place;
  const [desk] = useState(
    () =>
      new CommandDesk({
        send: (envelope) => link.current?.send(envelope),
        newId,
        spot: () => place.current,
        show: (refused) => dispatch({ kind: "refusalShown", message: refused.message }),
      }),
  );
  return desk;
}

/**
 * Where a link's events go: the ref holding it, the desk following outcomes, and the state, told
 * when each came by the clock.
 */
interface Linked {
  readonly link: RefObject<Link | null>;
  readonly desk: CommandDesk;
  readonly dispatch: Dispatch;
  readonly clock: Clock;
}

/**
 * `value`, or the value given before while `same` says the two are alike, so what's worked out
 * from it is worked out again only when it changes in a way that matters.
 */
function useSteady<T>(value: T, same: (before: T, after: T) => boolean): T {
  const kept = useRef(value);
  if (!same(kept.current, value)) {
    kept.current = value;
  }
  return kept.current;
}

/**
 * Start the link `startLink` starts for `generation`, held in `linked`'s ref, telling its state
 * what becomes of it and its events, timed, and its desk the outcomes of commands; closed when the
 * generation passes or the app goes.
 */
function useLink(startLink: () => Link, generation: number, linked: Linked): void {
  const { link: current, dispatch } = linked;
  // biome-ignore lint/correctness/useExhaustiveDependencies: each generation starts a new link.
  useEffect(() => {
    const link = startLink();
    current.current = link;
    link.watch((state) => dispatch({ kind: "linkChanged", state }));
    link.listen((envelope) => receiveEnvelope(linked, envelope));
    return () => link.close();
  }, [startLink, generation]);
}

/** Tell `dispatch` it's time to ask whether to keep trying, two minutes after `since`. */
function useLostTimer(since: number | null, clock: Clock, dispatch: Dispatch): void {
  useEffect(() => {
    if (since === null) {
      return;
    }
    const timer = clock.after(computeLostDelay(since, clock.now()), () =>
      dispatch({ kind: "lostDue" }),
    );
    return () => timer.cancel();
  }, [since, clock, dispatch]);
}

/**
 * The theme chosen, read from `preferences` at start, the theme the page shows for it, and what
 * steps it on, keeping the next choice there; the page's `data-theme` says the theme it shows,
 * following the system's through `media` while the choice is `system`.
 */
function useTheme(preferences: Preferences, media: Media): ThemeStep {
  const [choice, setChoice] = useState(() => readThemeChoice(preferences.read(THEME_KEY)));
  const [systemDark, setSystemDark] = useState(() => media.matches(SYSTEM_DARK_QUERY));
  const following = choice === "system";
  useEffect(
    () => (following ? media.watch(SYSTEM_DARK_QUERY, setSystemDark) : undefined),
    [following, media],
  );
  const shown = pickTheme(choice, systemDark);
  useLayoutEffect(() => {
    document.documentElement.dataset.theme = shown;
  }, [shown]);
  const step = () => {
    const next = stepThemeChoice(choice);
    preferences.write(THEME_KEY, next);
    setChoice(next);
  };
  return { choice, shown, onStep: step };
}

/**
 * Tell `dispatch` the window narrowed whenever `media` says it's narrow, as it loads or is resized
 * and again as each `generation` of link starts, so the sidebar hides as on a reload; `ctrl+b`
 * shows it again, as a drawer over the conversation.
 */
function useNarrowPanel(media: Media, generation: number, dispatch: Dispatch): void {
  // biome-ignore lint/correctness/useExhaustiveDependencies: each generation hears the match anew.
  useEffect(
    () =>
      media.watch(NARROW_QUERY, (narrow) => {
        if (narrow) {
          dispatch({ kind: "windowNarrowed" });
        }
      }),
    [media, generation, dispatch],
  );
}

/** Whether `query` matches, as `media` says, now and as it changes. */
function useMatches(media: Media, query: string): boolean {
  const [matches, setMatches] = useState(false);
  useEffect(() => media.watch(query, setMatches), [media, query]);
  return matches;
}

/** Watch the control-plane stream through `workspaces` while `watching`, and stop after. */
function useWatch(watching: boolean, workspaces: WorkspacePicking): void {
  useEffect(() => (watching ? workspaces.watch() : undefined), [watching, workspaces]);
}

/**
 * Fill through `browsing` each conversational role's tab that `state` shows empty, once per
 * Snapshot, as its conversation's generation says, and not again as live events come.
 */
function useFillRoles(state: AppState, browsing: ConversationBrowsing): void {
  const current = useRef(state);
  current.current = state;
  const { generation } = state.conversation;
  // biome-ignore lint/correctness/useExhaustiveDependencies: each Snapshot's generation fills anew.
  useEffect(() => browsing.fill(current.current), [generation, browsing]);
}

/** Run the bindings among `layers` on the keys pressed anywhere on the page. */
function useKeys(layers: Layers): void {
  const current = useRef(layers);
  current.current = layers;
  useEffect(() => {
    const pressed = (event: KeyboardEvent) => pressKey(event, current.current);
    document.addEventListener("keydown", pressed);
    return () => document.removeEventListener("keydown", pressed);
  }, []);
}
