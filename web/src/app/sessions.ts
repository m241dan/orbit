/**
 * The session picker's workflow, as `orbit.tui.view.session_picker` and `orbit.tui.view.place`
 * run it: what it shows of the app's state, what picking a row or starting a session sends, and
 * the keys it binds.
 */

import type { Binding } from "../control/bindings";
import type { CommandDesk, Spot } from "../control/desk";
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

/** What picking reaches: the desk to send through, the app's state to tell, and where to aim. */
export interface Picking {
  readonly desk: CommandDesk;
  readonly dispatch: (event: AppEvent) => void;
  /** Points the commands sent next at `spot`, ahead of the app's state catching up. */
  readonly aim: (spot: Spot) => void;
}

/**
 * Pick row `index` of the session picker `shown`: name a new session on `New session`, else
 * send what opening the session there sends, unless it can't be opened.
 */
export function pickSession(shown: SessionsShown, index: number, picking: Picking): void {
  const row = shown.rows[index];
  if (row === undefined) {
    picking.dispatch({ kind: "namingStarted" });
    return;
  }
  if (!canOpen(row.summary)) {
    return;
  }
  const { viewing, sessions } = shown;
  const attached = viewing.joined ? viewing.attached : null;
  sendChoice(pickedCommands(row.summary, sessions, attached, viewing.workspace), shown, picking);
}

/**
 * Start a new session from the session picker `shown`, named `text`, trimmed, or for the date
 * and time if that's empty.
 */
export function startSession(shown: SessionsShown, text: string, picking: Picking): void {
  const name = text.trim();
  sendChoice(startingCommands(name || null, shown.viewing), shown, picking);
}

/**
 * Close the session picker `shown` and send `commands`, until one fails to send, at its
 * workspace; a refusal opens it again, saying why.
 */
function sendChoice(
  commands: readonly (Attach | ActivateSession | NewSession)[],
  shown: SessionsShown,
  picking: Picking,
): void {
  const { workspace, attached } = shown.viewing;
  const startup = shown.picker.startup;
  const why = (message: string) =>
    picking.dispatch({ kind: "pickRefused", workspace, startup, why: message });
  picking.dispatch({ kind: "sessionsClosed" });
  picking.aim({ workspace, session: attached });
  commands.every((command) => sendOne(command, workspace, why, picking));
}

/**
 * Whether `command` was sent at the workspace `workspace`, `why` taking why it's refused; an
 * `Attach` awaits its view, and a `NewSession` the view of the session it starts.
 */
function sendOne(
  command: Attach | ActivateSession | NewSession,
  workspace: string,
  why: (message: string) => void,
  { desk, dispatch }: Picking,
): boolean {
  switch (command.type) {
    case "attach":
      dispatch({ kind: "attachSent", attach: command });
      return desk.send(command, { why, supersedes: true });
    case "new_session":
      dispatch({ kind: "startSent", workspace });
      return desk.send(command, { why });
    default:
      return desk.send(command, { why });
  }
}

/** The keys the session picker `shown` binds: the name box's while it's shown, else the list's. */
export function sessionKeys(shown: SessionsShown, picking: Picking): Binding[] {
  const back = () => picking.dispatch({ kind: "sessionsBack" });
  const naming = shown.picker.naming;
  if (naming !== null) {
    return [
      { key: "enter", run: () => startSession(shown, naming, picking), whileTyping: true },
      { key: "esc", run: back, whileTyping: true },
    ];
  }
  const move = (by: number) => () => picking.dispatch({ kind: "sessionsMoved", by });
  return [
    { key: "j", run: move(1) },
    { key: "down", run: move(1) },
    { key: "k", run: move(-1) },
    { key: "up", run: move(-1) },
    { key: "enter", run: () => pickSession(shown, shown.picker.highlighted, picking) },
    { key: "esc", run: back },
  ];
}
