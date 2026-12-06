import "./theme.css";
import {
  type ActionDispatch,
  type RefObject,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
} from "react";
import { appKeys, isWatching } from "../control/app-keys";
import type { Binding } from "../control/bindings";
import { ConversationBrowsing } from "../control/conversation-keys";
import { CommandDesk } from "../control/desk";
import { DetailPaneControl } from "../control/detail-keys";
import { noteRefused, WorkspacePicking } from "../control/picker";
import { PromptControl } from "../control/prompt-keys";
import { SessionPicking, type SessionsShown, showSessions } from "../control/sessions";
import { tabKeys } from "../control/tab-keys";
import { windowKeys } from "../control/window-keys";
import { browserClipboard, type Clipboard } from "../link/clipboard";
import type { Clock } from "../link/clock";
import {
  type AppEvent,
  type AppState,
  detailCall,
  INITIAL_STATE,
  isSeatBusy,
  isViewedReadOnly,
  isWorkspaceReadOnly,
  lostSince,
  promptSeat,
  reduce,
  tabsOf,
} from "../state/app";
import { workingIn } from "../state/conversation";
import { DISCONNECT, KEEP_TRYING, linkNotice, lostDelay, type Notice } from "../state/link";
import { viewedName } from "../state/place";
import { Conversation } from "../ui/Conversation";
import { DetailPane } from "../ui/DetailPane";
import { DisconnectedPage } from "../ui/DisconnectedPage";
import { Frame } from "../ui/Frame";
import { KeyFooter } from "../ui/KeyFooter";
import { Modal } from "../ui/Modal";
import { Prompt } from "../ui/Prompt";
import { SessionPicker, type SessionRow } from "../ui/SessionPicker";
import { StatusLine } from "../ui/StatusLine";
import { WorkspaceList } from "../ui/WorkspaceList";
import { WorkspacePicker } from "../ui/WorkspacePicker";
import { detailBody, detailTitle } from "../view/detail";
import { type FooterKey, footerKeys } from "../view/footer";
import { pagingNote } from "../view/history";
import { promptPlaceholder, promptTitle } from "../view/prompt";
import {
  canOpen,
  NEW_SESSION_LABEL,
  type PickerRow,
  sessionLabel,
  sessionsHint,
} from "../view/sessions";
import type { ToolCall } from "../view/toolCalls";
import type { Link } from "./connect";
import { isTyping, pressKey } from "./keys";

type Dispatch = ActionDispatch<[event: AppEvent]>;

/** The keys the app binds, the focused window's first; none while a modal asks about the link. */
type Layers = readonly (readonly Binding[])[];

/**
 * The app, linked to the control plane by a link `startLink` starts, anew on each reconnect,
 * timing how long it's down by `clock`, its commands sent under ids `newId` makes, copying to
 * `clipboard`.
 */
export function App({
  startLink,
  clock,
  newId,
  clipboard = browserClipboard,
}: {
  readonly startLink: () => Link;
  readonly clock: Clock;
  readonly newId: () => string;
  readonly clipboard?: Clipboard;
}) {
  const [state, dispatch] = useReducer(reduce, INITIAL_STATE);
  const link = useRef<Link | null>(null);
  const desk = useDesk(link, newId, state, dispatch);
  const [workspaces] = useState(() => new WorkspacePicking({ desk, dispatch }));
  const [sessions] = useState(() => new SessionPicking({ desk, dispatch }));
  const [browsing] = useState(() => new ConversationBrowsing({ desk, dispatch }));
  const [detail] = useState(() => new DetailPaneControl({ dispatch, clipboard, clock }));
  const [prompt] = useState(() => new PromptControl({ desk, dispatch }));
  useLink(startLink, state.generation, { link, desk, dispatch, clock });
  useLostTimer(lostSince(state), clock, dispatch);
  useWatch(isWatching(state), workspaces);
  const notice = linkNotice(state.link, state.asking);
  const live = state.page === "live" && notice === null;
  const controllers = { workspaces, sessions, browsing, detail, prompt };
  const layers = live ? layersFor(state, dispatch, controllers) : [];
  useKeys(layers);
  const typing = useTyping();
  const reconnect = () => dispatch({ kind: "reconnected" });
  if (state.page === "disconnected") {
    return (
      <Frame>
        <DisconnectedPage onReconnect={reconnect} />
      </Frame>
    );
  }
  const choose = (choice: string) => {
    if (choice === KEEP_TRYING) {
      dispatch({ kind: "keptTrying" });
    } else if (choice === DISCONNECT) {
      link.current?.close();
      dispatch({ kind: "disconnected" });
    } else {
      reconnect();
    }
  };
  return (
    <Live
      state={state}
      clock={clock}
      notice={notice}
      onChoose={choose}
      controllers={controllers}
      keys={footerKeys(layers, typing)}
      dispatch={dispatch}
    />
  );
}

/**
 * The app while it's live in `state`, showing `notice`, if any, whose choices go to `onChoose`,
 * and the workspace picker or the session picker while one is open, picking workspaces and
 * sessions through `controllers`; a row clicked or focused takes the highlight, so `enter` picks
 * the same row; the conversation's clocks read `clock`, its tabs tell `dispatch` which the user
 * shows, and it, its detail pane and the prompt work through `controllers`; the footer lists
 * `keys`.
 */
function Live({
  state,
  clock,
  notice,
  onChoose,
  controllers,
  keys,
  dispatch,
}: {
  readonly state: AppState;
  readonly clock: Clock;
  readonly notice: Notice | null;
  readonly onChoose: (choice: string) => void;
  readonly controllers: Controllers;
  readonly keys: readonly FooterKey[];
  readonly dispatch: Dispatch;
}) {
  const { workspaces, sessions } = controllers;
  const picker = state.picker;
  const shown = showSessions(state);
  return (
    <Frame>
      <Window state={state} clock={clock} controllers={controllers} dispatch={dispatch} />
      <StatusLine link={state.link} />
      <KeyFooter keys={keys} />
      {picker.kind === "closed" ? null : (
        <WorkspacePicker
          workspaces={state.workspaces}
          agents={state.agents}
          highlighted={picker.highlighted}
          note={picker.note}
          onWorkspace={state.place.workspace !== null}
          onPick={(index) => workspaces.click(state, index)}
          onHighlight={(index) => workspaces.highlight(index)}
        />
      )}
      {shown === null ? null : <Sessions shown={shown} sessions={sessions} />}
      {notice === null ? null : <Modal key={notice.title} notice={notice} onChoose={onChoose} />}
    </Frame>
  );
}

/**
 * The session picker `shown`, its rows highlighted and picked, its name typed and its sessions
 * started through `sessions`.
 */
function Sessions({
  shown,
  sessions,
}: {
  readonly shown: SessionsShown;
  readonly sessions: SessionPicking;
}) {
  const picker = shown.picker;
  return (
    <SessionPicker
      rows={shown.rows.map(listedRow)}
      highlighted={picker.highlighted}
      note={picker.note}
      hint={sessionsHint(picker.startup, picker.naming !== null)}
      naming={picker.naming}
      onPick={(index) => sessions.click(shown, index)}
      onHighlight={(index) => sessions.highlight(index)}
      onName={(text) => sessions.name(text)}
      onStart={(text) => sessions.start(shown, text)}
    />
  );
}

/** What the session picker's `row` lists: its key, what it says, and whether it can be opened. */
function listedRow(row: PickerRow): SessionRow {
  if (row.kind === "new") {
    return { key: "", label: NEW_SESSION_LABEL, openable: true };
  }
  return { key: row.summary.id, label: sessionLabel(row), openable: canOpen(row.summary) };
}

/**
 * The window the frame shows in `state`: `Connecting…` until the control plane welcomes the app,
 * then the workspaces served until it's on one, then the conversation of the session it views,
 * as `ConversationBox` shows it, with its detail pane below it while it's open and the prompt under
 * them, each working through `controllers`.
 */
function Window({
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
  if (state.serverVersion === null) {
    return <p className="status">Connecting…</p>;
  }
  const { place, workspaces } = state;
  if (place.workspace === null) {
    return <WorkspaceList workspaces={workspaces} />;
  }
  const { browsing, detail, prompt } = controllers;
  const readOnly = isViewedReadOnly(state);
  return (
    <>
      <ConversationBox
        state={state}
        readOnly={readOnly}
        clock={clock}
        browsing={browsing}
        dispatch={dispatch}
      />
      <Detail state={state} detail={detail} />
      <PromptBox state={state} prompt={prompt} readOnly={readOnly} />
    </>
  );
}

/**
 * The conversation of the session viewed in `state`, while it's viewed `readOnly`, its working
 * row timed by `clock`, the tab the user clicks told to `dispatch`, moved through by `browsing`.
 * Its tabs, working row and callbacks keep their identity while the parts of `state` they come
 * from do, so the conversation, which renders again only when its props change, isn't laid out
 * again for each character typed in the prompt.
 */
function ConversationBox({
  state,
  readOnly,
  clock,
  browsing,
  dispatch,
}: {
  readonly state: AppState;
  readonly readOnly: boolean;
  readonly clock: Clock;
  readonly browsing: ConversationBrowsing;
  readonly dispatch: Dispatch;
}) {
  const { workspaces, place, triggers, conversation, tabs } = state;
  const strip = useMemo(
    () => tabsOf({ workspaces, place, triggers, conversation, tabs }),
    [workspaces, place, triggers, conversation, tabs],
  );
  const working = useMemo(() => workingIn(conversation), [conversation]);
  const latest = useRef(state);
  latest.current = state;
  const showTab = useCallback(
    (key: string | null) => dispatch({ kind: "tabShown", key }),
    [dispatch],
  );
  const askEarlier = useCallback(() => browsing.earlier(latest.current, "scroll"), [browsing]);
  return (
    <Conversation
      key={conversation.generation}
      name={viewedName(place, workspaces)}
      readOnly={readOnly}
      selected={state.selected === "conversation"}
      entries={conversation.entries}
      tabs={strip}
      active={tabs.active}
      thinking={tabs.thinking}
      browsing={state.browsing}
      note={pagingNote(state.paging)}
      onTab={showTab}
      onSelect={browsing.select}
      onMark={browsing.mark}
      onToggle={browsing.toggle}
      onTop={askEarlier}
      working={working}
      roles={conversation.roles}
      clock={clock}
    />
  );
}

/**
 * The prompt in `state`, talking to the shown tab's conversational role, or the planner, typed in
 * and sent through `prompt`; its placeholder says so while the session's viewed `readOnly`.
 */
function PromptBox({
  state,
  prompt,
  readOnly,
}: {
  readonly state: AppState;
  readonly prompt: PromptControl;
  readonly readOnly: boolean;
}) {
  const seat = promptSeat(state);
  return (
    <Prompt
      title={promptTitle(seat.name, isSeatBusy(state, seat), isWorkspaceReadOnly(state))}
      placeholder={promptPlaceholder(seat.label, readOnly)}
      text={state.prompt.text}
      note={state.prompt.note}
      selected={state.selected === "prompt"}
      onBox={prompt.attach}
      onType={prompt.type}
      onSelect={prompt.select}
    />
  );
}

/** The conversation's detail pane in `state`, while it's open, shown by `detail`. */
function Detail({
  state,
  detail,
}: {
  readonly state: AppState;
  readonly detail: DetailPaneControl;
}) {
  const pane = state.detail;
  if (pane.kind === "closed") {
    return null;
  }
  return (
    <OpenDetail
      call={detailCall(state)}
      note={pane.note}
      selected={state.selected === "detail"}
      active={state.selected === "detail" && pane.focus === "active"}
      detail={detail}
    />
  );
}

/**
 * The open detail pane on `call`, saying `note`, outlined while `selected` and more so while
 * `active`, shown by `detail`; its title and rows are built again only when the call changes,
 * so events elsewhere don't rebuild a large diff.
 */
function OpenDetail({
  call,
  note,
  selected,
  active,
  detail,
}: {
  readonly call: ToolCall | null;
  readonly note: string | null;
  readonly selected: boolean;
  readonly active: boolean;
  readonly detail: DetailPaneControl;
}) {
  const title = useMemo(() => detailTitle(call), [call]);
  const rows = useMemo(() => detailBody(call), [call]);
  return (
    <DetailPane
      title={title}
      note={note}
      rows={rows}
      shows={call?.callId ?? null}
      selected={selected}
      active={active}
      onPane={detail.attach}
      onSelect={detail.select}
      onClose={detail.close}
    />
  );
}

/** The controllers whose keys the app binds. */
interface Controllers {
  readonly workspaces: WorkspacePicking;
  readonly sessions: SessionPicking;
  readonly browsing: ConversationBrowsing;
  readonly detail: DetailPaneControl;
  readonly prompt: PromptControl;
}

/**
 * The keys bound in `state`: the open picker's, through `controllers`, or else the detail
 * pane's, the conversation's, the prompt's, the tabs', moving between windows, then the app's,
 * told to `dispatch`.
 */
function layersFor(state: AppState, dispatch: Dispatch, controllers: Controllers): Layers {
  const app = appKeys(state, dispatch);
  const shown = showSessions(state);
  if (shown !== null) {
    return [controllers.sessions.keys(shown), app];
  }
  return [
    controllers.workspaces.keys(state),
    controllers.detail.keys(state),
    controllers.browsing.keys(state),
    controllers.prompt.keys(state),
    tabKeys(state, dispatch),
    windowKeys(state, dispatch),
    app,
  ];
}

/**
 * The desk sending the app's commands through `link`, under ids `newId` makes, naming where
 * `state` is unless a command says where it goes; a refusal nothing awaits shows under the
 * picker's list.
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
        show: (refused) => dispatch(noteRefused(refused)),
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
 * Start the link `startLink` starts for `generation`, held in `linked`'s ref, telling its state
 * what becomes of it and its events, timed, and its desk the outcomes of commands; closed when the
 * generation passes or the app goes.
 */
function useLink(startLink: () => Link, generation: number, linked: Linked): void {
  const { link: current, desk, dispatch, clock } = linked;
  // biome-ignore lint/correctness/useExhaustiveDependencies: each generation starts a new link.
  useEffect(() => {
    const link = startLink();
    current.current = link;
    link.watch((state) => dispatch({ kind: "linkChanged", state }));
    link.listen((envelope) => {
      const payload = envelope.payload;
      if (payload.type === "command_accepted" || payload.type === "command_refused") {
        desk.answer(payload);
      }
      dispatch({ kind: "received", envelope, at: clock.now() });
    });
    return () => link.close();
  }, [startLink, generation]);
}

/** Tell `dispatch` it's time to ask whether to keep trying, two minutes after `since`. */
function useLostTimer(since: number | null, clock: Clock, dispatch: Dispatch): void {
  useEffect(() => {
    if (since === null) {
      return;
    }
    const timer = clock.after(lostDelay(since, clock.now()), () => dispatch({ kind: "lostDue" }));
    return () => timer.cancel();
  }, [since, clock, dispatch]);
}

/** Watch the control-plane stream through `workspaces` while `watching`, and stop after. */
function useWatch(watching: boolean, workspaces: WorkspacePicking): void {
  useEffect(() => (watching ? workspaces.watch() : undefined), [watching, workspaces]);
}

/**
 * Whether the user is typing: whether focus is on an input, a text area or editable text. Focus
 * events tell when focus moves, and each render asks again, since an input removed while focused
 * drops focus without a `focusout`.
 */
function useTyping(): boolean {
  const [typing, setTyping] = useState(() => isTyping(document.activeElement));
  useLayoutEffect(() => setTyping(isTyping(document.activeElement)));
  useEffect(() => {
    const focused = (event: FocusEvent) => setTyping(isTyping(event.target));
    const blurred = (event: FocusEvent) => setTyping(isTyping(event.relatedTarget));
    document.addEventListener("focusin", focused);
    document.addEventListener("focusout", blurred);
    return () => {
      document.removeEventListener("focusin", focused);
      document.removeEventListener("focusout", blurred);
    };
  }, []);
  return typing;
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
