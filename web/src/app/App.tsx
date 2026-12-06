import "./theme.css";
import {
  type ActionDispatch,
  type RefObject,
  useEffect,
  useReducer,
  useRef,
  useState,
} from "react";
import type { Binding } from "../control/bindings";
import { CommandDesk, type Spot } from "../control/desk";
import { isWatching, noteRefused, WorkspacePicking } from "../control/picker";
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
import { pressKey } from "./keys";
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
  const [workspaces] = useState(() => new WorkspacePicking({ desk, dispatch }));
  useLink(startLink, state.generation, { link, desk, dispatch });
  useLostTimer(lostSince(state), clock, dispatch);
  useWatch(isWatching(state), workspaces);
  const notice = linkNotice(state.link, state.asking);
  const live = state.page === "live" && notice === null;
  useKeys(live ? layersFor(state, picking, workspaces) : []);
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
      notice={notice}
      onChoose={choose}
      picking={picking}
      workspaces={workspaces}
    />
  );
}

/**
 * The app while it's live in `state`, showing `notice`, if any, whose choices go to `onChoose`,
 * and the workspace picker or the session picker while one is open, picking workspaces through
 * `workspaces` and sessions through `picking`; a row clicked or focused takes the highlight, so
 * `enter` picks the same row.
 */
function Live({
  state,
  notice,
  onChoose,
  picking,
  workspaces,
}: {
  readonly state: AppState;
  readonly notice: Notice | null;
  readonly onChoose: (choice: string) => void;
  readonly picking: Picking;
  readonly workspaces: WorkspacePicking;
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
          onPick={(index) => workspaces.click(state, index)}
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

/** The keys bound in `state`: the open picker's, then the app's. */
function layersFor(state: AppState, picking: Picking, workspaces: WorkspacePicking): Layers {
  const app = workspaces.appKeys(state);
  const shown = showSessions(state);
  if (shown !== null) {
    return [sessionKeys(shown, picking), app];
  }
  return [workspaces.keys(state), app];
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
        show: (refused) => dispatch(noteRefused(refused)),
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

/** Watch the control-plane stream through `workspaces` while `watching`, and stop after. */
function useWatch(watching: boolean, workspaces: WorkspacePicking): void {
  useEffect(() => (watching ? workspaces.watch() : undefined), [watching, workspaces]);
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
