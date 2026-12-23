import type { AppEvent, AppState } from "../state/app";
import {
  type Explorer,
  findEntryAt,
  findHighlightedEntry,
  type NotePlace,
  type ShownEntry,
} from "../state/explorer";
import { findCompletionParent, joinEntryPath, resolveAddedPath } from "../view/explorer";
import { type Added, addCommand, readTyped } from "../view/workspaces";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";
import { bindMoves } from "./moves";

export interface ExplorerDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
}

function findExplorer(state: AppState): Explorer {
  return state.picker.kind === "open" ? state.picker.explorer : { kind: "closed" };
}

export class ExplorerControl {
  readonly #deps: ExplorerDeps;
  #listingsAskedToCompleteFrom = 0;

  constructor(deps: ExplorerDeps) {
    this.#deps = deps;
  }

  open(): void {
    this.#deps.dispatch({ kind: "explorerOpened" });
    this.#list(null);
  }

  readonly highlight = (index: number): void => {
    this.#deps.dispatch({ kind: "explorerHighlighted", index });
  };

  readonly back = (): void => {
    this.#deps.dispatch({ kind: "explorerClosed" });
  };

  readonly toggleHidden = (): void => {
    this.#deps.dispatch({ kind: "explorerHiddenToggled" });
  };

  readonly type = (text: string): void => {
    this.#deps.dispatch({ kind: "explorerTyped", text });
  };

  readonly focus = (focus: "list" | "field"): void => {
    this.#deps.dispatch({ kind: "explorerFocused", focus });
  };

  choose(state: AppState, index: number | null): void {
    const shown = findEntryAt(findExplorer(state), index);
    if (shown === null) {
      return;
    }
    const workspace = shown.entry.workspace ?? null;
    if (workspace !== null) {
      this.#deps.dispatch({ kind: "sessionsOpened", workspace });
      return;
    }
    this.#list(joinEntryPath(shown.listing, shown.entry));
  }

  click(state: AppState, index: number): void {
    this.highlight(index);
    this.choose(state, index);
  }

  into(state: AppState): void {
    const shown = findHighlightedEntry(findExplorer(state));
    if (shown !== null) {
      this.#list(joinEntryPath(shown.listing, shown.entry));
    }
  }

  up(state: AppState): void {
    const explorer = findExplorer(state);
    const parent = explorer.kind === "open" ? (explorer.listing?.parent ?? null) : null;
    if (parent !== null) {
      this.#list(parent);
    }
  }

  add(state: AppState): void {
    this.#addEntry(findHighlightedEntry(findExplorer(state)));
  }

  addAt(state: AppState, index: number): void {
    this.#addEntry(findEntryAt(findExplorer(state), index));
  }

  submit(text: string): void {
    const typed = text.trim();
    if (typed !== "") {
      this.#add(readTyped(typed), "field");
    }
  }

  /** A listing asked for to complete from isn't shown. */
  complete(state: AppState): void {
    const explorer = findExplorer(state);
    const parent = explorer.kind === "open" ? findCompletionParent(explorer.field) : null;
    if (explorer.kind === "closed" || parent === null) {
      return;
    }
    const dispatch = this.#deps.dispatch;
    dispatch({ kind: "explorerNoted", place: "field", note: null });
    if (explorer.listing?.path === parent) {
      dispatch({ kind: "explorerCompleted", listing: explorer.listing, parent });
      return;
    }
    this.#listingsAskedToCompleteFrom += 1;
    const request = this.#listingsAskedToCompleteFrom;
    dispatch({ kind: "explorerCompletionAsked", parent, request });
    this.#deps.desk.send(
      { type: "list_directory", path: parent },
      {
        accepted: () => dispatch({ kind: "explorerCompletionAccepted", request }),
        why: (why) => dispatch({ kind: "explorerCompletionRefused", request, why }),
      },
    );
  }

  keys(state: AppState): Binding[] {
    const explorer = findExplorer(state);
    if (explorer.kind === "closed") {
      return [];
    }
    const completing = explorer.focus === "field" ? [this.#completeKey(state)] : [];
    return [
      ...this.#listKeys(state, explorer.highlighted),
      ...this.#fieldKeys(explorer.field),
      ...completing,
    ];
  }

  #completeKey(state: AppState): Binding {
    return {
      key: "tab",
      run: () => this.complete(state),
      whileTyping: true,
      description: "Complete",
    };
  }

  #listKeys(state: AppState, index: number | null): Binding[] {
    const dispatch = this.#deps.dispatch;
    return [
      ...bindMoves((by) => dispatch({ kind: "explorerMoved", by })),
      { key: "enter", run: () => this.choose(state, index), description: "Open" },
      { key: "l", run: () => this.into(state) },
      { key: "h", run: () => this.up(state), description: "Up" },
      { key: "a", run: () => this.add(state), description: "Add" },
      { key: ".", run: this.toggleHidden, description: "Hidden" },
      { key: "/", run: () => this.focus("field"), description: "Type" },
      { key: "esc", run: this.back, description: "Back" },
    ];
  }

  #fieldKeys(text: string): Binding[] {
    return [
      { key: "enter", run: () => this.submit(text), whileTyping: true, description: "Add" },
      { key: "esc", run: () => this.focus("list"), whileTyping: true, description: "Back" },
    ];
  }

  #list(path: string | null): void {
    const dispatch = this.#deps.dispatch;
    dispatch({ kind: "explorerAsked", path });
    this.#deps.desk.send(
      { type: "list_directory", path },
      {
        supersedes: true,
        accepted: () => dispatch({ kind: "explorerListed" }),
        why: (why) => dispatch({ kind: "explorerRefused", why }),
      },
    );
  }

  #addEntry(shown: ShownEntry | null): void {
    if (shown !== null) {
      this.#add({ kind: "path", path: resolveAddedPath(shown.listing, shown.entry) }, "list");
    }
  }

  #add(added: Added, place: NotePlace): void {
    const dispatch = this.#deps.dispatch;
    dispatch({ kind: "explorerNoted", place, note: null });
    this.#deps.desk.send(addCommand(added), {
      accepted: () => dispatch({ kind: "explorerAdded", added }),
      why: (note) => dispatch({ kind: "explorerNoted", place, note }),
    });
  }
}
