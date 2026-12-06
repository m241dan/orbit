/**
 * The session picker's workflow, as `orbit.tui.view.session_picker` and `orbit.tui.view.place`
 * run it: what it shows of the app's state, what picking a row or starting a session sends, and
 * the keys it binds.
 */

import type { ActivateSession, Attach, NewSession, SessionSummary } from "../protocol";
import { type AppEvent, type AppState, type SessionsPicker, sessionsOf } from "../state/app";
import {
  canOpen,
  type PickerRow,
  pickedCommands,
  pickerRows,
  startingCommands,
  type Viewing,
  viewingOf,
} from "../view/sessions";
import type { Binding } from "./bindings";
import type { CommandDesk, Spot } from "./desk";

/** What the session picker shows: the picker open, its workspace's sessions, and its rows. */
export interface SessionsShown {
  readonly picker: Extract<SessionsPicker, { kind: "open" }>;
  readonly sessions: readonly SessionSummary[];
  readonly viewing: Viewing;
  readonly rows: readonly PickerRow[];
}

/** What the session picker of `state` shows; none while it's closed. */
export function showSessions(state: AppState): SessionsShown | null {
  const picker = state.sessions;
  if (picker.kind === "closed") {
    return null;
  }
  const sessions = sessionsOf(state.workspaces, picker.workspace);
  const viewing = viewingOf(picker.workspace, sessions, state.place);
  return { picker, sessions, viewing, rows: pickerRows(sessions, viewing, picker.startup) };
}

/** What the session picker reaches: the desk to send through, and the app's state to tell. */
export interface SessionPickingDeps {
  readonly desk: CommandDesk;
  readonly dispatch: (event: AppEvent) => void;
}

/** A command a pick sends. */
type PickCommand = Attach | ActivateSession | NewSession;

/** Where a pick's commands go: the picker's workspace, and the session it views there. */
interface PickSpot extends Spot {
  readonly workspace: string;
}

/**
 * Picks sessions through `deps`: picking a session's row sends what opening it sends, at the
 * picker's workspace, until one fails to send; `New session` names a new session to start.
 */
export class SessionPicking {
  readonly #deps: SessionPickingDeps;

  constructor(deps: SessionPickingDeps) {
    this.#deps = deps;
  }

  /**
   * Pick row `index` of the session picker `shown`: name a new session on `New session`, else
   * send what opening the session there sends, unless it can't be opened.
   */
  pick(shown: SessionsShown, index: number): void {
    const row = shown.rows[index];
    if (row === undefined) {
      return;
    }
    if (row.kind === "new") {
      this.#deps.dispatch({ kind: "namingStarted" });
      return;
    }
    if (!canOpen(row.summary)) {
      return;
    }
    const { viewing, sessions } = shown;
    const attached = viewing.joined ? viewing.attached : null;
    this.#send(shown, pickedCommands(row.summary, sessions, attached, viewing.workspace));
  }

  /** Highlight row `index` of the session picker `shown`, as a click does, and pick it. */
  click(shown: SessionsShown, index: number): void {
    this.#deps.dispatch({ kind: "sessionsHighlighted", index });
    this.pick(shown, index);
  }

  /**
   * Start a new session from the session picker `shown`, named `text`, trimmed, or for the date
   * and time if that's empty.
   */
  start(shown: SessionsShown, text: string): void {
    const name = text.trim();
    this.#send(shown, startingCommands(name || null, shown.viewing));
  }

  /** The keys the session picker `shown` binds: the name box's while it's shown, else the list's. */
  keys(shown: SessionsShown): Binding[] {
    const dispatch = this.#deps.dispatch;
    const back = () => dispatch({ kind: "sessionsBack" });
    const naming = shown.picker.naming;
    if (naming !== null) {
      return [
        { key: "enter", run: () => this.start(shown, naming), whileTyping: true },
        { key: "esc", run: back, whileTyping: true },
      ];
    }
    const move = (by: number) => () => dispatch({ kind: "sessionsMoved", by });
    return [
      { key: "j", run: move(1) },
      { key: "down", run: move(1) },
      { key: "k", run: move(-1) },
      { key: "up", run: move(-1) },
      { key: "enter", run: () => this.pick(shown, shown.picker.highlighted) },
      { key: "esc", run: back },
    ];
  }

  /**
   * Close the session picker `shown` and send `commands` at the session it views, until one
   * fails to send; a refusal opens it again, saying why.
   */
  #send(shown: SessionsShown, commands: readonly PickCommand[]): void {
    const { workspace, attached } = shown.viewing;
    const startup = shown.picker.startup;
    const dispatch = this.#deps.dispatch;
    const why = (message: string) =>
      dispatch({ kind: "pickRefused", workspace, startup, why: message });
    dispatch({ kind: "sessionsClosed" });
    const spot: PickSpot = { workspace, session: attached };
    commands.every((command) => this.#sendOne(command, spot, why));
  }

  /**
   * Whether `command` was sent at `spot`, `why` taking why it's refused; an `Attach` awaits its
   * view, and a `NewSession` the view of the session it starts.
   */
  #sendOne(command: PickCommand, spot: PickSpot, why: (message: string) => void): boolean {
    const { desk, dispatch } = this.#deps;
    switch (command.type) {
      case "attach":
        dispatch({ kind: "attachSent", attach: command });
        return desk.send(command, { why, supersedes: true, spot });
      case "new_session":
        dispatch({ kind: "startSent", workspace: spot.workspace });
        return desk.send(command, { why, spot });
      default:
        return desk.send(command, { why, spot });
    }
  }
}
