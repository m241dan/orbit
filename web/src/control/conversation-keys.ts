/**
 * Moving through the conversation, as the TUI's `EntryLog` and `HistoryPager` do: the keys it
 * binds while it's selected, what clicking it does, and asking for earlier entries.
 */

import {
  type AppEvent,
  type AppState,
  findShownKey,
  isPicking,
  listShownEntries,
} from "../state/app";
import { isAtFirst } from "../view/browsing";
import { type AskedBy, requestEarlier } from "../view/history";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";

/** What moving through the conversation reaches: the desk to send through, and the app's state. */
export interface BrowsingDeps {
  readonly desk: CommandDesk;
  readonly dispatch: (event: AppEvent) => void;
}

/**
 * Moves through the conversation through `deps`: `enter`, `esc` and `j`/`k` while it's selected,
 * a click marking an entry or collapsing it, and earlier entries asked for one page at a time.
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

  /**
   * Ask for the page of events before those `state` shows, as the user asks `by`, unless one
   * loads or none remain; a refusal shows why at the top of the conversation.
   */
  earlier(state: AppState, by: AskedBy): void {
    const request = requestEarlier(state.paging, by);
    if (request === null) {
      return;
    }
    const dispatch = this.#deps.dispatch;
    dispatch({ kind: "earlierAsked" });
    this.#deps.desk.send(request, {
      why: (why) => dispatch({ kind: "earlierRefused", why }),
      supersedes: true,
    });
  }

  /**
   * The keys the conversation binds in `state` while it's selected, viewing a session, and no
   * picker is open: `enter` activates it, or collapses or expands the marked entry, `esc` leaves,
   * holding the mark, or lets go of it, and while it's active `j`/`k` move the mark, `k` on the
   * first entry asking for earlier ones.
   */
  keys(state: AppState): Binding[] {
    if (isPicking(state) || state.place.session === null || state.selected !== "conversation") {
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
    const down = () => dispatch({ kind: "markMoved", by: 1 });
    const up = () => this.#up(state);
    return [
      ...always,
      { key: "j", run: down },
      { key: "down", run: down },
      { key: "k", run: up },
      { key: "up", run: up },
    ];
  }

  /** Move the mark up in `state`, or from the first entry, ask for earlier ones. */
  #up(state: AppState): void {
    if (isAtFirst(state.browsing, findShownKey(state), listShownEntries(state))) {
      this.earlier(state, "key");
    } else {
      this.#deps.dispatch({ kind: "markMoved", by: -1 });
    }
  }
}
