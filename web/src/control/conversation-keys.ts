/**
 * Moving through the conversation, as the TUI's `EntryLog` and `HistoryPager` do: the keys it
 * binds while it's selected, what clicking it does, and asking for earlier entries.
 */

import {
  type AppEvent,
  type AppState,
  findPaging,
  findShownKey,
  findShownRole,
  listBrowsedEntries,
  listUnfilledRoles,
} from "../state/app";
import { isAtFirst } from "../view/browsing";
import { type AskedBy, requestEarlier } from "../view/history";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";
import { bindMoves } from "./moves";

/** What moving through the conversation reaches: the desk to send through, and the app's state. */
export interface BrowsingDeps {
  readonly desk: CommandDesk;
  readonly dispatch: (event: AppEvent) => void;
}

/**
 * Moves through the conversation through `deps`: `enter`, `esc` and `j`/`k` while it's selected,
 * a click marking an entry or collapsing it or a group of tool calls, and earlier entries asked for one page at a time.
 */
export class ConversationBrowsing {
  readonly #deps: BrowsingDeps;

  constructor(deps: BrowsingDeps) {
    this.#deps = deps;
  }

  /** Select the conversation window, as a click on it does. */
  readonly select = (): void => {
    this.#deps.dispatch({ kind: "windowSelected", window: "conversation" });
  };

  /** Mark the entry `id`, as a click on it does. */
  readonly mark = (id: number): void => {
    this.#deps.dispatch({ kind: "entryMarked", id });
  };

  /** Collapse or expand the entry `id`, as a click on its marker does. */
  readonly toggle = (id: number): void => {
    this.#deps.dispatch({ kind: "entryToggled", id });
  };

  /** Collapse or expand the group of tool calls `id`, as a click on its head does. */
  readonly toggleGroup = (id: number): void => {
    this.#deps.dispatch({ kind: "groupToggled", id });
  };

  /**
   * Ask for the page of events before those the tab shown in `state` shows, as the user asks
   * `by`, of its role's alone on a conversational role's tab, unless one loads or none remain.
   */
  earlier(state: AppState, by: AskedBy): void {
    this.#ask(state, findShownRole(state), by);
  }

  /**
   * Ask for a page of each conversational role's earlier events whose tab in `state` shows none,
   * as each Snapshot does, before the oldest event its transcript holds.
   */
  fill(state: AppState): void {
    for (const role of listUnfilledRoles(state)) {
      this.#ask(state, role, "key");
    }
  }

  /**
   * Ask for the page of events before those `role`'s tab in `state` shows, of `role`'s alone, or
   * unfiltered for `null`, as the user asks `by`, unless one loads or none remain; a refusal shows
   * why at the top of that tab. A newer page of the same paging asked while the conversation is
   * in the same generation supersedes it, and one of another role's paging, or asked after a
   * Snapshot, doesn't, so a refusal from before that Snapshot reaches the state.
   */
  #ask(state: AppState, role: string | null, by: AskedBy): void {
    const request = requestEarlier(findPaging(state, role), by, role);
    if (request === null) {
      return;
    }
    const dispatch = this.#deps.dispatch;
    const { generation } = state.conversation;
    dispatch({ kind: "earlierAsked", role });
    this.#deps.desk.send(request, {
      why: (why) => dispatch({ kind: "earlierRefused", role, why, generation }),
      supersedes: true,
      scope: `${generation}/${role ?? ""}`,
    });
  }

  /**
   * The keys the conversation binds in `state` while it's selected: `enter` activates it, or collapses or expands the marked entry, `esc` leaves,
   * holding the mark, or lets go of it, and while it's active `j`/`k` move the mark, `k` on the
   * first entry, or in a tab showing none, asking for earlier ones.
   */
  keys(state: AppState): Binding[] {
    if (state.selected !== "conversation") {
      return [];
    }
    const dispatch = this.#deps.dispatch;
    const always: Binding[] = [
      { key: "enter", run: () => dispatch({ kind: "conversationEntered" }), description: "Choose" },
      { key: "esc", run: () => dispatch({ kind: "conversationEscaped" }), description: "Leave" },
    ];
    if (state.browsing.focus !== "active") {
      return always;
    }
    const step = (by: 1 | -1) => (by === 1 ? dispatch({ kind: "markMoved", by }) : this.#up(state));
    return [...always, ...bindMoves(step)];
  }

  /** Move the mark up in `state`, or from the first entry, or in a tab showing none, ask for earlier ones. */
  #up(state: AppState): void {
    const shown = listBrowsedEntries(state);
    if (shown.length === 0 || isAtFirst(state.browsing, findShownKey(state), shown)) {
      this.earlier(state, "key");
    } else {
      this.#deps.dispatch({ kind: "markMoved", by: -1 });
    }
  }
}
