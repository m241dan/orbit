import "./theme.css";
import {
  type ActionDispatch,
  type RefObject,
  useEffect,
  useReducer,
  useRef,
  useState,
} from "react";
import { CommandDesk, type Spot } from "../control/desk";
import type { Clock } from "../link/clock";
import {
  type AppEvent,
  type AppState,
  INITIAL_STATE,
  lostSince,
  reduce,
  sessionsOf,
} from "../state/app";
import { DISCONNECT, KEEP_TRYING, linkNotice, lostDelay, type Notice } from "../state/link";
import { viewedName } from "../state/place";
import { Conversation } from "../ui/Conversation";
import { DisconnectedPage } from "../ui/DisconnectedPage";
import { Frame } from "../ui/Frame";
import { Modal } from "../ui/Modal";
import { SessionPicker } from "../ui/SessionPicker";
import { StatusLine } from "../ui/StatusLine";
import { WorkspaceList } from "../ui/WorkspaceList";
import { WorkspacePicker } from "../ui/WorkspacePicker";
import { canOpen, isReadOnly, sessionLabel, sessionsHint } from "../view/sessions";
import type { Link } from "./connect";
import { type Binding, pressKey } from "./keys";
import {
  type Picking,
  pickSession,
  type SessionsShown,
  sessionKeys,
  showSessions,
  startSession,
} from "./sessions";

type Dispatch = ActionDispatch<[event: AppEvent]>;

/** The keys the app binds, the focused window's first; none while a modal asks about the link. */
type Layers = readonly (readonly Binding[])[];

/**
 * The app, linked to the control plane by a link `startLink` starts, anew on each reconnect,
 * timing how long it's down by `clock`, its commands sent under ids `newId` makes.
 */
export function App({
  startLink,
  clock,
  newId,
}: {
  readonly startLink: () => Link;
  readonly clock: Clock;
  readonly newId: () => string;
}) {
  const [state, dispatch] = useReducer(reduce, INITIAL_STATE);
  const link = useRef<Link | null>(null);
  const picking = useDesk(link, newId, state, dispatch);
  const desk = picking.desk;
  useLink(startLink, state.generation, { link, desk, dispatch });
  useLostTimer(lostSince(state), clock, dispatch);
  useWatch(state.picker.kind === "open" || state.sessions.kind === "open", desk);
  const notice = linkNotice(state.link, state.asking);
  useKeys(state.page === "live" && notice === null ? layersFor(state, picking) : []);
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
  return <Live state={state} notice={notice} onChoose={choose} picking={picking} />;
}

/**
 * The app while it's live in `state`, showing `notice`, if any, whose choices go to `onChoose`,
 * and the workspace picker or the session picker while one is open, picking through `picking`;
 * a row clicked or focused takes the highlight, so `enter` picks the same row.
 */
function Live({
  state,
  notice,
  onChoose,
  picking,
}: {
  readonly state: AppState;
  readonly notice: Notice | null;
  readonly onChoose: (choice: string) => void;
  readonly picking: Picking;
}) {
  const picker = state.picker;
  const shown = showSessions(state);
  return (
    <Frame>
      <Window state={state} />
      <StatusLine link={state.link} />
      {picker.kind === "closed" ? null : (
        <WorkspacePicker
          workspaces={state.workspaces}
          agents={state.agents}
          highlighted={picker.highlighted}
          note={picker.note}
          onWorkspace={state.place.workspace !== null}
          onPick={(index) => {
            picking.dispatch({ kind: "pickerHighlighted", index });
            openWorkspace(state, index, picking.dispatch);
          }}
          onHighlight={(index) => picking.dispatch({ kind: "pickerHighlighted", index })}
        />
      )}
      {shown === null ? null : <Sessions shown={shown} picking={picking} />}
      {notice === null ? null : <Modal key={notice.title} notice={notice} onChoose={onChoose} />}
    </Frame>
  );
}

/** The session picker `shown`, its rows picked and its sessions started through `picking`. */
function Sessions({
  shown,
  picking,
}: {
  readonly shown: SessionsShown;
  readonly picking: Picking;
}) {
  const { picker, rows } = shown;
  const listed = rows.map((row) => ({
    key: row.summary.id,
    label: sessionLabel(row),
    openable: canOpen(row.summary),
  }));
  return (
    <SessionPicker
      rows={listed}
      highlighted={picker.highlighted}
      note={picker.note}
      hint={sessionsHint(picker.startup, picker.naming !== null)}
      naming={picker.naming}
      onPick={(index) => {
        picking.dispatch({ kind: "sessionsHighlighted", index });
        pickSession(shown, index, picking);
      }}
      onHighlight={(index) => picking.dispatch({ kind: "sessionsHighlighted", index })}
      onName={(text) => picking.dispatch({ kind: "nameTyped", text })}
      onStart={(text) => startSession(shown, text, picking)}
    />
  );
}

/**
 * The window the frame shows in `state`: `Connecting…` until the control plane welcomes the app,
 * then the workspaces served until it's on one, then the conversation.
 */
function Window({ state }: { readonly state: AppState }) {
  if (state.serverVersion === null) {
    return <p className="status">Connecting…</p>;
  }
  const { place, workspaces } = state;
  if (place.workspace === null) {
    return <WorkspaceList workspaces={workspaces} />;
  }
  const readOnly = isReadOnly(sessionsOf(workspaces, place.workspace), place.session);
  return <Conversation name={viewedName(place, workspaces)} readOnly={readOnly} />;
}

/** Open the session picker of the workspace at `index` of those `state` lists, if there's one. */
function openWorkspace(state: AppState, index: number, dispatch: Dispatch): void {
  const workspace = state.workspaces[index];
  if (workspace !== undefined) {
    dispatch({ kind: "sessionsOpened", workspace: workspace.id });
  }
}

/** The app's own keys in `state`: the workspace picker, and the session picker once on one. */
function appKeys(state: AppState, dispatch: Dispatch): Binding[] {
  const { workspace, session } = state.place;
  const sessions = () => {
    if (workspace !== null && session !== null) {
      dispatch({ kind: "sessionsOpened", workspace });
    }
  };
  return [
    { key: "alt+w", run: () => dispatch({ kind: "pickerOpened" }) },
    { key: "ctrl+p", run: sessions },
  ];
}

/** The keys bound in `state`: the open picker's, then the app's. */
function layersFor(state: AppState, picking: Picking): Layers {
  const dispatch = picking.dispatch;
  const app = appKeys(state, dispatch);
  const shown = showSessions(state);
  if (shown !== null) {
    return [sessionKeys(shown, picking), app];
  }
  const picker = state.picker;
  if (picker.kind === "closed") {
    return [app];
  }
  const move = (by: number) => () => dispatch({ kind: "pickerMoved", by });
  const pickerKeys: Binding[] = [
    { key: "j", run: move(1) },
    { key: "down", run: move(1) },
    { key: "k", run: move(-1) },
    { key: "up", run: move(-1) },
    { key: "enter", run: () => openWorkspace(state, picker.highlighted, dispatch) },
    { key: "esc", run: () => dispatch({ kind: "pickerClosed" }) },
  ];
  return [pickerKeys, app];
}

/**
 * What picking reaches: the desk sending the app's commands through `link`, under ids `newId`
 * makes, naming where `state` is, or where it's aimed until the next render; a refusal nothing
 * awaits shows under the picker's list.
 */
function useDesk(
  link: RefObject<Link | null>,
  newId: () => string,
  state: AppState,
  dispatch: Dispatch,
): Picking {
  const spot = useRef<Spot>(state.place);
  spot.current = state.place;
  const [desk] = useState(
    () =>
      new CommandDesk({
        send: (envelope) => link.current?.send(envelope),
        newId,
        spot: () => spot.current,
        show: (refused) => dispatch({ kind: "pickerNoted", note: refused.message }),
      }),
  );
  const aim = (aimed: Spot) => {
    spot.current = aimed;
  };
  return { desk, dispatch, aim };
}

/** Where a link's events go: the ref holding it, the desk following outcomes, and the state. */
interface Linked {
  readonly link: RefObject<Link | null>;
  readonly desk: CommandDesk;
  readonly dispatch: Dispatch;
}

/**
 * Start the link `startLink` starts for `generation`, held in `linked`'s ref, telling its state
 * what becomes of it and its events, and its desk the outcomes of commands; closed when the
 * generation passes or the app goes.
 */
function useLink(startLink: () => Link, generation: number, linked: Linked): void {
  const { link: current, desk, dispatch } = linked;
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
      dispatch({ kind: "received", envelope });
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

/** Watch the control-plane stream through `desk` while the picker is `open`, and stop after. */
function useWatch(open: boolean, desk: CommandDesk): void {
  useEffect(() => {
    if (!open) {
      return;
    }
    desk.send({ type: "watch", streams: ["control_plane"] });
    return () => {
      desk.send({ type: "watch", streams: [] });
    };
  }, [open, desk]);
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
