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
import { type AppEvent, type AppState, INITIAL_STATE, lostSince, reduce } from "../state/app";
import { DISCONNECT, KEEP_TRYING, linkNotice, lostDelay, type Notice } from "../state/link";
import { attachActive, viewedName } from "../state/place";
import { Conversation } from "../ui/Conversation";
import { DisconnectedPage } from "../ui/DisconnectedPage";
import { Frame } from "../ui/Frame";
import { Modal } from "../ui/Modal";
import { StatusLine } from "../ui/StatusLine";
import { WorkspaceList } from "../ui/WorkspaceList";
import { WorkspacePicker } from "../ui/WorkspacePicker";
import { noSessionNote } from "../view/workspaces";
import type { Link } from "./connect";
import { type Binding, pressKey } from "./keys";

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
  const desk = useDesk(link, newId, state, dispatch);
  useLink(startLink, state.generation, { link, desk, dispatch });
  useLostTimer(lostSince(state), clock, dispatch);
  useWatch(state.picker.kind === "open", desk);
  const notice = linkNotice(state.link, state.asking);
  useKeys(state.page === "live" && notice === null ? layersFor(state, desk, dispatch) : []);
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
      onPick={(index) => pick(state, index, { desk, dispatch })}
    />
  );
}

/**
 * The app while it's live in `state`, showing `notice`, if any, whose choices go to `onChoose`,
 * and the workspace picker while it's open, whose rows picked go to `onPick`.
 */
function Live({
  state,
  notice,
  onChoose,
  onPick,
}: {
  readonly state: AppState;
  readonly notice: Notice | null;
  readonly onChoose: (choice: string) => void;
  readonly onPick: (index: number) => void;
}) {
  const picker = state.picker;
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
          onPick={onPick}
        />
      )}
      {notice === null ? null : <Modal key={notice.title} notice={notice} onChoose={onChoose} />}
    </Frame>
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
  if (state.place.workspace === null) {
    return <WorkspaceList workspaces={state.workspaces} />;
  }
  return <Conversation name={viewedName(state.place, state.workspaces)} />;
}

/** What picking a workspace reaches: the desk to send through, and the app's state to tell. */
interface Picking {
  readonly desk: CommandDesk;
  readonly dispatch: Dispatch;
}

/**
 * Attach to the active session of the workspace at `index` of those `state` lists, the picker
 * showing why if it's refused, or that it has none; nothing for a row there's none of.
 */
function pick(state: AppState, index: number, { desk, dispatch }: Picking): void {
  const workspace = state.workspaces[index];
  if (workspace === undefined) {
    return;
  }
  const attach = attachActive(workspace);
  if (attach === null) {
    dispatch({ kind: "pickerNoted", note: noSessionNote(workspace.label) });
    return;
  }
  dispatch({ kind: "attachSent", attach });
  desk.send(attach, { why: (why) => dispatch({ kind: "attachRefused", why }), supersedes: true });
}

/** The keys bound in `state`: the picker's while it's open, then the app's. */
function layersFor(state: AppState, desk: CommandDesk, dispatch: Dispatch): Layers {
  const app: Binding[] = [{ key: "alt+w", run: () => dispatch({ kind: "pickerOpened" }) }];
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
    { key: "enter", run: () => pick(state, picker.highlighted, { desk, dispatch }) },
    { key: "esc", run: () => dispatch({ kind: "pickerClosed" }) },
  ];
  return [pickerKeys, app];
}

/**
 * The desk sending the app's commands through `link`, under ids `newId` makes, naming where
 * `state` is; a refusal nothing awaits shows under the picker's list.
 */
function useDesk(
  link: RefObject<Link | null>,
  newId: () => string,
  state: AppState,
  dispatch: Dispatch,
): CommandDesk {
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
  return desk;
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
