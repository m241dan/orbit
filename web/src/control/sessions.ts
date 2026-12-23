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
  findListedSessions,
  listSessionRows,
  type SessionsShown,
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

export function findShownSessions(state: AppState): SessionsShown | null {
  const picker = state.sessions;
  if (picker.kind === "closed") {
    return null;
  }
  return { picker, ...listSessionRows(state, picker) };
}

function findSessionIndex(listed: SessionsShown | null, session: string): number {
  return (listed?.rows ?? []).findIndex(
    (row) => row.kind === "session" && row.summary.id === session,
  );
}

export interface SessionPickingDeps {
  readonly desk: CommandDesk;
  readonly dispatch: (event: AppEvent) => void;
}

type PickCommand = Attach | ActivateSession | NewSession;

type SessionChange = RenameSession | DeleteSession;

interface PickSpot extends Spot {
  readonly workspace: string;
  readonly offers: boolean;
}

export class SessionPicking {
  readonly #deps: SessionPickingDeps;

  constructor(deps: SessionPickingDeps) {
    this.#deps = deps;
  }

  pick(shown: SessionsShown, index: number): void {
    this.#pick(shown, index, this.#refusePick(shown));
  }

  open(state: AppState): void {
    const { workspace, session } = state.place;
    if (workspace !== null && session !== null) {
      this.#deps.dispatch({ kind: "sessionsOpened", workspace });
    }
  }

  startNew(state: AppState): void {
    const listed = findListedSessions(state);
    if (listed === null || state.place.session === null) {
      return;
    }
    this.open(state);
    this.click(listed, listed.rows.length - 1);
  }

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

  renameListed(state: AppState, session: string): void {
    this.#changeListed(state, session, (listed, index) => this.clickRename(listed, index));
  }

  removeListed(state: AppState, session: string): void {
    this.#changeListed(state, session, (listed, index) => this.clickRemove(listed, index));
  }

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

  #refusePick(shown: SessionsShown): (why: string) => void {
    const { workspace } = shown.viewing;
    const startup = shown.picker.startup;
    return (why) => this.#deps.dispatch({ kind: "pickRefused", workspace, startup, why });
  }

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

  highlight(index: number): void {
    this.#deps.dispatch({ kind: "sessionsHighlighted", index });
  }

  click(shown: SessionsShown, index: number): void {
    this.highlight(index);
    this.pick(shown, index);
  }

  name(text: string): void {
    this.#deps.dispatch({ kind: "nameTyped", text });
  }

  start(shown: SessionsShown, text: string): void {
    const name = text.trim();
    this.#send(shown, startingCommands(name || null, shown.viewing), this.#refusePick(shown));
  }

  submit(shown: SessionsShown, text: string): void {
    if (shown.picker.box.kind === "renaming") {
      this.save(shown, text);
      return;
    }
    this.start(shown, text);
  }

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

  save(shown: SessionsShown, text: string): void {
    const box = shown.picker.box;
    this.#deps.dispatch({ kind: "sessionsBack" });
    const name = text.trim();
    if (box.kind === "renaming" && name) {
      this.#change(shown, { type: "rename_session", session_id: box.session, name });
    }
  }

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

  answer(shown: SessionsShown, confirmed: boolean): void {
    const box = shown.picker.box;
    this.#deps.dispatch({ kind: "deleteAnswered" });
    if (confirmed && box.kind === "deleting") {
      this.#change(shown, { type: "delete_session", session_id: box.session });
    }
  }

  clickRename(shown: SessionsShown, index: number): void {
    this.highlight(index);
    this.rename(shown, index);
  }

  clickRemove(shown: SessionsShown, index: number): void {
    this.highlight(index);
    this.remove(shown, index);
  }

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

  #confirmKeys(shown: SessionsShown): Binding[] {
    const no = () => this.answer(shown, false);
    return [
      { key: "y", run: () => this.answer(shown, true), description: "Confirm" },
      { key: "n", run: no, description: "Cancel" },
      { key: "esc", run: no },
    ];
  }

  #nameKeys(shown: SessionsShown, text: string): Binding[] {
    return [
      { key: "enter", run: () => this.submit(shown, text), whileTyping: true },
      { key: "esc", run: () => this.#deps.dispatch({ kind: "sessionsBack" }), whileTyping: true },
    ];
  }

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

  #sessionRow(shown: SessionsShown, index: number): SessionRow | null {
    const row = shown.rows[index];
    return row?.kind === "session" ? row : null;
  }

  #change(shown: SessionsShown, change: SessionChange): void {
    const { workspace, attached } = shown.viewing;
    const why = (message: string) =>
      this.#deps.dispatch({ kind: "changeRefused", workspace, why: message });
    this.#deps.desk.send(change, { why, spot: { workspace, session: attached } });
  }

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
        return desk.send(command, { why, spot: { ...spot, session: command.session } });
    }
  }
}
