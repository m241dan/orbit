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
import { confirmDeleteSession, type SessionSpot } from "../view/confirm";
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
  readonly read: () => AppState;
}

type PickCommand = Attach | ActivateSession | NewSession;

type SessionChange = RenameSession | DeleteSession;

export function changeSession(
  deps: { readonly desk: Pick<CommandDesk, "send">; readonly dispatch: (event: AppEvent) => void },
  change: SessionChange,
  from: SessionSpot,
): void {
  const why = (message: string) =>
    deps.dispatch({ kind: "changeRefused", workspace: from.workspace, why: message });
  deps.desk.send(change, { why, spot: from });
}

interface PickSpot extends Spot {
  readonly workspace: string;
  readonly offers: boolean;
}

export class SessionPicking {
  readonly #deps: SessionPickingDeps;

  constructor(deps: SessionPickingDeps) {
    this.#deps = deps;
  }

  pick(index: number): void {
    this.#actOnShown((shown) => this.#pick(shown, index, this.#refusePick(shown)));
  }

  open(): void {
    const { workspace, session } = this.#deps.read().place;
    if (workspace !== null && session !== null) {
      this.#deps.dispatch({ kind: "sessionsOpened", workspace });
    }
  }

  startNew(): void {
    const state = this.#deps.read();
    const listed = findListedSessions(state);
    if (listed === null || state.place.session === null) {
      return;
    }
    this.open();
    const index = listed.rows.length - 1;
    this.highlight(index);
    this.#pick(listed, index, this.#refusePick(listed));
  }

  pickListed(session: string): void {
    const listed = findListedSessions(this.#deps.read());
    const index = findSessionIndex(listed, session);
    if (listed === null || index < 0) {
      return;
    }
    const dispatch = this.#deps.dispatch;
    dispatch({ kind: "navCleared" });
    this.#pick(listed, index, (why) => dispatch({ kind: "navRefused", why }));
  }

  renameListed(session: string): void {
    this.#changeListed(session, (listed, index) => this.#rename(listed, index));
  }

  removeListed(session: string): void {
    this.#changeListed(session, (listed, index) => this.#remove(listed, index));
  }

  #changeListed(session: string, change: (listed: SessionsShown, index: number) => void): void {
    const listed = findListedSessions(this.#deps.read());
    const index = findSessionIndex(listed, session);
    if (listed === null || index < 0) {
      return;
    }
    this.#deps.dispatch({ kind: "sessionsOpened", workspace: listed.picker.workspace });
    this.highlight(index);
    change(listed, index);
  }

  #actOnShown(act: (shown: SessionsShown) => void): void {
    const shown = findShownSessions(this.#deps.read());
    if (shown !== null) {
      act(shown);
    }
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

  click(index: number): void {
    this.#actOnShown((shown) => {
      this.highlight(index);
      this.#pick(shown, index, this.#refusePick(shown));
    });
  }

  name(text: string): void {
    this.#deps.dispatch({ kind: "nameTyped", text });
  }

  start(text: string): void {
    this.#actOnShown((shown) => this.#start(shown, text));
  }

  submit(text: string): void {
    this.#actOnShown((shown) => this.#submit(shown, text));
  }

  rename(index: number): void {
    this.#actOnShown((shown) => this.#rename(shown, index));
  }

  save(text: string): void {
    this.#actOnShown((shown) => this.#save(shown, text));
  }

  remove(index: number): void {
    this.#actOnShown((shown) => this.#remove(shown, index));
  }

  clickRename(index: number): void {
    this.#actOnShown((shown) => {
      this.highlight(index);
      this.#rename(shown, index);
    });
  }

  clickRemove(index: number): void {
    this.#actOnShown((shown) => {
      this.highlight(index);
      this.#remove(shown, index);
    });
  }

  keys(): Binding[] {
    const shown = findShownSessions(this.#deps.read());
    if (shown === null) {
      return [];
    }
    switch (shown.picker.box.kind) {
      case "naming":
      case "renaming":
        return this.#nameKeys();
      case "list":
        return this.#listKeys();
    }
  }

  #nameKeys(): Binding[] {
    return [
      { key: "enter", run: () => this.#pressEnter(), whileTyping: true },
      { key: "esc", run: () => this.#deps.dispatch({ kind: "sessionsBack" }), whileTyping: true },
    ];
  }

  #listKeys(): Binding[] {
    const dispatch = this.#deps.dispatch;
    return [
      ...bindMoves((by) => dispatch({ kind: "sessionsMoved", by })),
      { key: "enter", run: () => this.#pressEnter() },
      { key: "r", run: () => this.#actOnHighlighted((shown, index) => this.#rename(shown, index)) },
      { key: "x", run: () => this.#actOnHighlighted((shown, index) => this.#remove(shown, index)) },
      { key: "esc", run: () => dispatch({ kind: "sessionsBack" }) },
    ];
  }

  #actOnHighlighted(act: (shown: SessionsShown, index: number) => void): void {
    this.#actOnShown((shown) => act(shown, shown.picker.highlighted));
  }

  #pressEnter(): void {
    this.#actOnShown((shown) => {
      const box = shown.picker.box;
      if (box.kind === "list") {
        this.#pick(shown, shown.picker.highlighted, this.#refusePick(shown));
        return;
      }
      this.#submit(shown, box.text);
    });
  }

  #start(shown: SessionsShown, text: string): void {
    const name = text.trim();
    this.#send(shown, startingCommands(name || null, shown.viewing), this.#refusePick(shown));
  }

  #submit(shown: SessionsShown, text: string): void {
    if (shown.picker.box.kind === "renaming") {
      this.#save(shown, text);
      return;
    }
    this.#start(shown, text);
  }

  #rename(shown: SessionsShown, index: number): void {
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

  #save(shown: SessionsShown, text: string): void {
    const box = shown.picker.box;
    this.#deps.dispatch({ kind: "sessionsBack" });
    const name = text.trim();
    if (box.kind === "renaming" && name) {
      this.#change(shown, { type: "rename_session", session_id: box.session, name });
    }
  }

  #remove(shown: SessionsShown, index: number): void {
    const row = this.#sessionRow(shown, index);
    if (row === null) {
      return;
    }
    const { id, name } = row.summary;
    const why = findDeleteRefusal(row.summary, row.attached);
    const { workspace, attached } = shown.viewing;
    this.#deps.dispatch(
      why === null
        ? {
            kind: "confirmOpened",
            confirm: confirmDeleteSession(name, id, { workspace, session: attached }),
          }
        : { kind: "changeRefused", workspace: shown.picker.workspace, why },
    );
  }

  #sessionRow(shown: SessionsShown, index: number): SessionRow | null {
    const row = shown.rows[index];
    return row?.kind === "session" ? row : null;
  }

  #change(shown: SessionsShown, change: RenameSession): void {
    const { workspace, attached } = shown.viewing;
    changeSession(this.#deps, change, { workspace, session: attached });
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
