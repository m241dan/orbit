/**
 * The explorer's workflow, as `orbit.tui.view.explorer.Explorer` runs it: listing the server
 * host's directories, moving in and out of them, adding one or the path or URL typed, completing
 * the path typed, and the keys it binds.
 */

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

/** What the explorer reaches: the desk to send through, and the app's state to tell. */
export interface ExplorerDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
}

/** The explorer over the workspace picker in `state`; closed while either is. */
function findExplorer(state: AppState): Explorer {
  return state.picker.kind === "open" ? state.picker.explorer : { kind: "closed" };
}

/**
 * Explores the server's directories through `deps`: it starts where the server starts, shows
 * only the listing last asked for, and adds a directory, or the path or URL typed, closing once
 * the add is accepted; a refusal shows under the listing, or in the field's hint for what was
 * typed. `tab` completes the path typed from the listing shown when it's that directory's, else
 * from a listing asked for alone, which isn't shown.
 */
export class ExplorerControl {
  readonly #deps: ExplorerDeps;
  #completions = 0; // How many listings have been asked for to complete from.

  constructor(deps: ExplorerDeps) {
    this.#deps = deps;
  }

  /** Open the explorer and list the directory the server starts at. */
  open(): void {
    this.#deps.dispatch({ kind: "explorerOpened" });
    this.#list(null);
  }

  /** Highlight row `index`, as a click or focus does. */
  readonly highlight = (index: number): void => {
    this.#deps.dispatch({ kind: "explorerHighlighted", index });
  };

  /** Go back to the workspace picker. */
  readonly back = (): void => {
    this.#deps.dispatch({ kind: "explorerClosed" });
  };

  /** Show hidden directories, or hide them. */
  readonly toggleHidden = (): void => {
    this.#deps.dispatch({ kind: "explorerHiddenToggled" });
  };

  /** Take `text`, typed in the field. */
  readonly type = (text: string): void => {
    this.#deps.dispatch({ kind: "explorerTyped", text });
  };

  /** Send the keys to the listing or the field, `focus`, as focus moving there does. */
  readonly focus = (focus: "list" | "field"): void => {
    this.#deps.dispatch({ kind: "explorerFocused", focus });
  };

  /**
   * Open the workspace served at row `index` of `state`'s explorer, else list its directory;
   * nothing for no row, `null`.
   */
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

  /** Highlight row `index`, as a click does, and choose it. */
  click(state: AppState, index: number): void {
    this.highlight(index);
    this.choose(state, index);
  }

  /** List the directory highlighted in `state`'s explorer, if any. */
  into(state: AppState): void {
    const shown = findHighlightedEntry(findExplorer(state));
    if (shown !== null) {
      this.#list(joinEntryPath(shown.listing, shown.entry));
    }
  }

  /** List the directory above the one `state`'s explorer shows, if there's one. */
  up(state: AppState): void {
    const explorer = findExplorer(state);
    const parent = explorer.kind === "open" ? (explorer.listing?.parent ?? null) : null;
    if (parent !== null) {
      this.#list(parent);
    }
  }

  /** Add the directory highlighted in `state`'s explorer, if any, at its target if it's a symlink. */
  add(state: AppState): void {
    this.#addEntry(findHighlightedEntry(findExplorer(state)));
  }

  /** Add the directory on row `index` of `state`'s explorer, at its target if it's a symlink. */
  addAt(state: AppState, index: number): void {
    this.#addEntry(findEntryAt(findExplorer(state), index));
  }

  /** Add the path or URL typed, `text`, if any. */
  submit(text: string): void {
    const typed = text.trim();
    if (typed !== "") {
      this.#add(readTyped(typed), "field");
    }
  }

  /**
   * Complete the last name of the path typed in `state`'s explorer, from the listing shown when
   * it's that directory's, else from that directory's listing, asked for alone, once it comes;
   * nothing for no path, such as a URL.
   */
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
    this.#completions += 1;
    const request = this.#completions;
    dispatch({ kind: "explorerCompletionAsked", parent, request });
    this.#deps.desk.send(
      { type: "list_directory", path: parent },
      {
        accepted: () => dispatch({ kind: "explorerCompletionAccepted", request }),
        why: (why) => dispatch({ kind: "explorerCompletionRefused", request, why }),
      },
    );
  }

  /**
   * The keys of `state`'s explorer: the field's `enter` and `esc`, which work while typing in it,
   * and its `tab` while it has focus, and the listing's, which don't; none while it's closed.
   */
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

  /** The field's `tab`, completing the path typed in `state`'s explorer, kept in the field. */
  #completeKey(state: AppState): Binding {
    return {
      key: "tab",
      run: () => this.complete(state),
      whileTyping: true,
      description: "Complete",
    };
  }

  /**
   * The listing's keys in `state`, row `index` highlighted, if any: moving, opening, going up,
   * adding, hidden, typing, back.
   */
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

  /** The field's keys, showing `text`: `enter` adds it and `esc` goes back to the listing. */
  #fieldKeys(text: string): Binding[] {
    return [
      { key: "enter", run: () => this.submit(text), whileTyping: true, description: "Add" },
      { key: "esc", run: () => this.focus("list"), whileTyping: true, description: "Back" },
    ];
  }

  /** Ask for the listing of the directory at `path`, or the starting one for `null`. */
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

  /** Add the directory `shown`, if any, at its target if it's a symlink. */
  #addEntry(shown: ShownEntry | null): void {
    if (shown !== null) {
      this.#add({ kind: "path", path: resolveAddedPath(shown.listing, shown.entry) }, "list");
    }
  }

  /** Send adding `added`, from the listing or the field, `place`, where a refusal shows. */
  #add(added: Added, place: NotePlace): void {
    const dispatch = this.#deps.dispatch;
    dispatch({ kind: "explorerNoted", place, note: null });
    this.#deps.desk.send(addCommand(added), {
      accepted: () => dispatch({ kind: "explorerAdded", added }),
      why: (note) => dispatch({ kind: "explorerNoted", place, note }),
    });
  }
}
