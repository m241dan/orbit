/**
 * The session picker's workflow, as `orbit.tui.view.session_picker` and `orbit.tui.view.place`
 * run it: what it shows of the app's state, what picking a row, starting a session, renaming or
 * deleting one sends, and the keys it binds.
 */

import type {
  ActivateSession,
  Attach,
  DeleteSession,
  NewSession,
  RenameSession,
} from "../protocol";
import {
  type AppEvent,
  type AppState,
  listSessionRows,
  type OpenSessionsPicker,
  SESSIONS_LIST,
  type SessionRows,
} from "../state/app";
import {
  canOpen,
  findDeleteRefusal,
  findRenameRefusal,
  isViewedOnly,
  pickedCommands,
  type SessionRow,
  startingCommands,
} from "../view/sessions";
import type { Binding } from "./bindings";
import type { CommandDesk, Spot } from "./desk";
import { bindMoves } from "./moves";

/** What the session picker shows: the picker open, its workspace's sessions, and its rows. */
export interface SessionsShown extends SessionRows {
  readonly picker: OpenSessionsPicker;
}

/** What the session picker of `state` shows; none while it's closed. */
export function findShownSessions(state: AppState): SessionsShown | null {
  const picker = state.sessions;
  if (picker.kind === "closed") {
    return null;
  }
  return { picker, ...listSessionRows(state, picker) };
}

/**
 * What the nav lists of `state`'s sessions: those of the workspace it's on, as the session
 * picker opened there would list them, with the note under its Sessions heading; none before a
 * workspace is open.
 */
export function findListedSessions(state: AppState): SessionsShown | null {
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

/** The index of the session `session`'s row among those `listed`; -1 if it isn't listed. */
function findSessionIndex(listed: SessionsShown | null, session: string): number {
  return (listed?.rows ?? []).findIndex(
    (row) => row.kind === "session" && row.summary.id === session,
  );
}

/** What the session picker reaches: the desk to send through, and the app's state to tell. */
export interface SessionPickingDeps {
  readonly desk: CommandDesk;
  readonly dispatch: (event: AppEvent) => void;
}

/** A command a pick sends. */
type PickCommand = Attach | ActivateSession | NewSession;

/** A change to a saved session, made while the picker stays open. */
type SessionChange = RenameSession | DeleteSession;

/**
 * Where a pick's commands go: the picker's workspace, and the session it views there; and
 * whether, once its `Attach` is accepted, the app `offers` to make the session it views the
 * active one.
 */
interface PickSpot extends Spot {
  readonly workspace: string;
  readonly offers: boolean;
}

/**
 * Picks sessions through `deps`: picking a session's row sends what opening it sends, at the
 * picker's workspace, until one fails to send; `New session` names a new session to start.
 * Renaming asks for a saved session's new name, and deleting deletes one once the user confirms;
 * either is refused here where the backend would refuse it, and a refusal shows under the list.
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
    this.#pick(shown, index, this.#refusePick(shown));
  }

  /**
   * Open the session picker of the session `state` views, once there's one, as `ctrl+p` does.
   */
  open(state: AppState): void {
    const { workspace, session } = state.place;
    if (workspace !== null && session !== null) {
      this.#deps.dispatch({ kind: "sessionsOpened", workspace });
    }
  }

  /**
   * Open the session picker of the session `state` views, once there's one, on its name box,
   * naming a new session, as `enter` on its `New session` row does.
   */
  startNew(state: AppState): void {
    const listed = findListedSessions(state);
    if (listed === null || state.place.session === null) {
      return;
    }
    this.open(state);
    this.click(listed, listed.rows.length - 1);
  }

  /**
   * Pick the session `session` the nav lists in `state`, as picking its row in the session
   * picker does, but a refusal shows under the nav's Sessions heading.
   */
  pickListed(state: AppState, session: string): void {
    const listed = findListedSessions(state);
    const index = findSessionIndex(listed, session);
    if (listed === null || index < 0) {
      return;
    }
    const dispatch = this.#deps.dispatch;
    dispatch({ kind: "navCleared" });
    this.#pick(listed, index, (why) => dispatch({ kind: "navRefused", why }));
  }

  /**
   * Open the session picker of the workspace `state` is on, renaming the session `session` the
   * nav lists there, as its row's Rename in the picker does.
   */
  renameListed(state: AppState, session: string): void {
    this.#changeListed(state, session, (listed, index) => this.clickRename(listed, index));
  }

  /**
   * Open the session picker of the workspace `state` is on, asking whether to delete the session
   * `session` the nav lists there, as its row's Delete in the picker does.
   */
  removeListed(state: AppState, session: string): void {
    this.#changeListed(state, session, (listed, index) => this.clickRemove(listed, index));
  }

  /**
   * Open the session picker of the workspace `state` is on and `change` the row of the session
   * `session` the nav lists there, unless it doesn't list it.
   */
  #changeListed(
    state: AppState,
    session: string,
    change: (listed: SessionsShown, index: number) => void,
  ): void {
    const listed = findListedSessions(state);
    const index = findSessionIndex(listed, session);
    if (listed === null || index < 0) {
      return;
    }
    this.#deps.dispatch({ kind: "sessionsOpened", workspace: listed.picker.workspace });
    change(listed, index);
  }

  /** What takes why a pick in the session picker `shown` is refused: it opens again, saying why. */
  #refusePick(shown: SessionsShown): (why: string) => void {
    const { workspace } = shown.viewing;
    const startup = shown.picker.startup;
    return (why) => this.#deps.dispatch({ kind: "pickRefused", workspace, startup, why });
  }

  /**
   * Pick row `index` of the session picker `shown`, as `pick` does, `refused` taking why a
   * command sent is refused.
   */
  #pick(shown: SessionsShown, index: number, refused: (why: string) => void): void {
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
    const commands = pickedCommands(row.summary, sessions, attached, viewing.workspace);
    this.#send(shown, commands, refused);
  }

  /** Highlight row `index` of the session picker, as a row clicked or focused does. */
  highlight(index: number): void {
    this.#deps.dispatch({ kind: "sessionsHighlighted", index });
  }

  /** Highlight row `index` of the session picker `shown`, as a click does, and pick it. */
  click(shown: SessionsShown, index: number): void {
    this.highlight(index);
    this.pick(shown, index);
  }

  /** Type `text` into the session picker's name box. */
  name(text: string): void {
    this.#deps.dispatch({ kind: "nameTyped", text });
  }

  /**
   * Start a new session from the session picker `shown`, named `text`, trimmed, or for the date
   * and time if that's empty.
   */
  start(shown: SessionsShown, text: string): void {
    const name = text.trim();
    this.#send(shown, startingCommands(name || null, shown.viewing), this.#refusePick(shown));
  }

  /**
   * Submit the name `text` in the session picker `shown`'s name box: save it while renaming a
   * session, else start a new session named so.
   */
  submit(shown: SessionsShown, text: string): void {
    if (shown.picker.box.kind === "renaming") {
      this.save(shown, text);
      return;
    }
    this.start(shown, text);
  }

  /**
   * Ask for the new name of the session on row `index` of the session picker `shown`, starting
   * from its name, unless it's `New session` or can't be renamed, which says why.
   */
  rename(shown: SessionsShown, index: number): void {
    const row = this.#sessionRow(shown, index);
    if (row === null) {
      return;
    }
    const { id, name } = row.summary;
    const why = findRenameRefusal(row.summary);
    this.#deps.dispatch(
      why === null
        ? { kind: "renameStarted", session: id, name }
        : { kind: "changeRefused", workspace: shown.picker.workspace, why },
    );
  }

  /**
   * Save the name `text`, trimmed, of the session the session picker `shown` renames, going back
   * to the list; an empty name keeps the old one, sending nothing.
   */
  save(shown: SessionsShown, text: string): void {
    const box = shown.picker.box;
    this.#deps.dispatch({ kind: "sessionsBack" });
    const name = text.trim();
    if (box.kind === "renaming" && name) {
      this.#change(shown, { type: "rename_session", session_id: box.session, name });
    }
  }

  /**
   * Ask whether to delete the session on row `index` of the session picker `shown`, unless it's
   * `New session` or can't be deleted, which says why.
   */
  remove(shown: SessionsShown, index: number): void {
    const row = this.#sessionRow(shown, index);
    if (row === null) {
      return;
    }
    const { id, name } = row.summary;
    const why = findDeleteRefusal(row.summary, row.attached);
    this.#deps.dispatch(
      why === null
        ? { kind: "deleteAsked", session: id, name }
        : { kind: "changeRefused", workspace: shown.picker.workspace, why },
    );
  }

  /** Answer whether to delete the session the session picker `shown` asks of: delete it if `confirmed`. */
  answer(shown: SessionsShown, confirmed: boolean): void {
    const box = shown.picker.box;
    this.#deps.dispatch({ kind: "deleteAnswered" });
    if (confirmed && box.kind === "deleting") {
      this.#change(shown, { type: "delete_session", session_id: box.session });
    }
  }

  /** Highlight row `index` of the session picker `shown`, as a click does, and rename its session. */
  clickRename(shown: SessionsShown, index: number): void {
    this.highlight(index);
    this.rename(shown, index);
  }

  /** Highlight row `index` of the session picker `shown`, as a click does, and delete its session. */
  clickRemove(shown: SessionsShown, index: number): void {
    this.highlight(index);
    this.remove(shown, index);
  }

  /**
   * The keys the session picker `shown` binds: the delete confirmation's while it asks, the name
   * box's while it's shown, else the list's.
   */
  keys(shown: SessionsShown): Binding[] {
    const box = shown.picker.box;
    switch (box.kind) {
      case "deleting":
        return this.#confirmKeys(shown);
      case "naming":
      case "renaming":
        return this.#nameKeys(shown, box.text);
      case "list":
        return this.#listKeys(shown);
    }
  }

  /** The delete confirmation's keys in the session picker `shown`: `y` deletes, `n` and `esc` don't. */
  #confirmKeys(shown: SessionsShown): Binding[] {
    const no = () => this.answer(shown, false);
    return [
      { key: "y", run: () => this.answer(shown, true), description: "Confirm" },
      { key: "n", run: no, description: "Cancel" },
      { key: "esc", run: no },
    ];
  }

  /**
   * The name box's keys in the session picker `shown`, showing `text`: `enter` saves the new
   * name, or starts the new session, and `esc` goes back, even while typing.
   */
  #nameKeys(shown: SessionsShown, text: string): Binding[] {
    return [
      { key: "enter", run: () => this.submit(shown, text), whileTyping: true },
      { key: "esc", run: () => this.#deps.dispatch({ kind: "sessionsBack" }), whileTyping: true },
    ];
  }

  /** The list's keys in the session picker `shown`: moving, `enter`, `r`, `x` and `esc`. */
  #listKeys(shown: SessionsShown): Binding[] {
    const dispatch = this.#deps.dispatch;
    const highlighted = shown.picker.highlighted;
    return [
      ...bindMoves((by) => dispatch({ kind: "sessionsMoved", by })),
      { key: "enter", run: () => this.pick(shown, highlighted) },
      { key: "r", run: () => this.rename(shown, highlighted) },
      { key: "x", run: () => this.remove(shown, highlighted) },
      { key: "esc", run: () => dispatch({ kind: "sessionsBack" }) },
    ];
  }

  /** The session's row at `index` of the session picker `shown`; none on `New session` or past it. */
  #sessionRow(shown: SessionsShown, index: number): SessionRow | null {
    const row = shown.rows[index];
    return row?.kind === "session" ? row : null;
  }

  /**
   * Send `change` to a saved session of the session picker `shown`'s workspace, at the session it
   * views there; a refusal shows under its list.
   */
  #change(shown: SessionsShown, change: SessionChange): void {
    const { workspace, attached } = shown.viewing;
    const why = (message: string) =>
      this.#deps.dispatch({ kind: "changeRefused", workspace, why: message });
    this.#deps.desk.send(change, { why, spot: { workspace, session: attached } });
  }

  /**
   * Close the session picker `shown` and send `commands` at the session it views, until one
   * fails to send, `why` taking why one is refused.
   */
  #send(
    shown: SessionsShown,
    commands: readonly PickCommand[],
    why: (message: string) => void,
  ): void {
    const { workspace, attached } = shown.viewing;
    this.#deps.dispatch({ kind: "sessionsClosed" });
    const offers = isViewedOnly(commands, shown.sessions);
    const spot: PickSpot = { workspace, session: attached, offers };
    commands.every((command) => this.#sendOne(command, spot, why));
  }

  /**
   * Whether `command` was sent at `spot`, `why` taking why it's refused; an `Attach` awaits its
   * view, offering to make the session it views the active one once it's accepted if `spot`
   * says so, and a `NewSession` the view of the session it starts.
   */
  #sendOne(command: PickCommand, spot: PickSpot, why: (message: string) => void): boolean {
    const { desk, dispatch } = this.#deps;
    switch (command.type) {
      case "attach": {
        dispatch({ kind: "attachSent", attach: command });
        const accepted = () => {
          if (spot.offers) {
            dispatch({ kind: "pickViewed" });
          }
        };
        return desk.send(command, { why, supersedes: true, spot, accepted });
      }
      case "new_session":
        dispatch({ kind: "startSent", workspace: spot.workspace });
        return desk.send(command, { why, spot });
      default:
        return desk.send(command, { why, spot });
    }
  }
}
