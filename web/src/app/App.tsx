import "./theme.css";
import { type ActionDispatch, type RefObject, useEffect, useReducer, useRef } from "react";
import type { Clock } from "../link/clock";
import { type AppEvent, type AppState, INITIAL_STATE, lostSince, reduce } from "../state/app";
import { DISCONNECT, KEEP_TRYING, linkNotice, lostDelay } from "../state/link";
import { DisconnectedPage } from "../ui/DisconnectedPage";
import { Frame } from "../ui/Frame";
import { Modal } from "../ui/Modal";
import { StatusLine } from "../ui/StatusLine";
import { WorkspaceList } from "../ui/WorkspaceList";
import type { Link } from "./connect";

type Dispatch = ActionDispatch<[event: AppEvent]>;

/**
 * The app, linked to the control plane by a link `startLink` starts, anew on each reconnect,
 * timing how long it's down by `clock`.
 */
export function App({
  startLink,
  clock,
}: {
  readonly startLink: () => Link;
  readonly clock: Clock;
}) {
  const [state, dispatch] = useReducer(reduce, INITIAL_STATE);
  const link = useLink(startLink, state.generation, dispatch);
  useLostTimer(lostSince(state), clock, dispatch);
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
  return <Live state={state} onChoose={choose} />;
}

/** The app while it's live in `state`, its modal's choices going to `onChoose`. */
function Live({
  state,
  onChoose,
}: {
  readonly state: AppState;
  readonly onChoose: (choice: string) => void;
}) {
  const notice = linkNotice(state.link, state.asking);
  return (
    <Frame>
      {state.serverVersion === null ? (
        <p className="status">Connecting…</p>
      ) : (
        <WorkspaceList workspaces={state.workspaces} />
      )}
      <StatusLine link={state.link} />
      {notice === null ? null : <Modal key={notice.title} notice={notice} onChoose={onChoose} />}
    </Frame>
  );
}

/**
 * The link `startLink` starts for `generation`, telling `dispatch` what becomes of it and its
 * events, closed when the generation passes or the app goes.
 */
function useLink(
  startLink: () => Link,
  generation: number,
  dispatch: Dispatch,
): RefObject<Link | null> {
  const current = useRef<Link | null>(null);
  // biome-ignore lint/correctness/useExhaustiveDependencies: each generation starts a new link.
  useEffect(() => {
    const link = startLink();
    current.current = link;
    link.watch((state) => dispatch({ kind: "linkChanged", state }));
    link.listen((envelope) => dispatch({ kind: "received", envelope }));
    return () => link.close();
  }, [startLink, generation]);
  return current;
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
