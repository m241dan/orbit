/** The breakdown of usage by role: `u` opening it on a conversational role's tab, and its keys. */

import { type AppEvent, type AppState, isConversationalShown, isPicking } from "../state/app";
import type { Binding } from "./bindings";
import type { PaneScroller } from "./detail-keys";

/** What the breakdown's controller reaches: the app's state. */
export interface SpendingDeps {
  readonly dispatch: (event: AppEvent) => void;
}

/**
 * The breakdown of usage by role, opened by `u` on a conversational role's tab or the usage
 * panel's button, scrolled through the scroller it's attached to, and closed by `esc`.
 */
export class SpendingControl {
  readonly #dispatch: (event: AppEvent) => void;
  #scroller: PaneScroller | null = null;

  constructor(deps: SpendingDeps) {
    this.#dispatch = deps.dispatch;
  }

  /** Scroll the breakdown through `scroller` from now on; none for `null`, once it's gone. */
  readonly attach = (scroller: PaneScroller | null): void => {
    this.#scroller = scroller;
  };

  /** Open the breakdown, as the usage panel's button does. */
  readonly open = (): void => {
    this.#dispatch({ kind: "spendingOpened" });
  };

  /** Close the breakdown, as its close button does. */
  readonly close = (): void => {
    this.#dispatch({ kind: "spendingClosed" });
  };

  /**
   * The keys bound in `state`, viewing a session with no picker open: `u` opens the breakdown
   * while a conversational role's tab is shown.
   */
  keys(state: AppState): Binding[] {
    if (isPicking(state) || state.place.session === null || !isConversationalShown(state)) {
      return [];
    }
    return [{ key: "u", run: this.open, description: "Usage" }];
  }

  /** The breakdown's keys while it shows: `j`/`k` scroll it, and `esc` closes it. */
  openKeys(): Binding[] {
    return [
      { key: "j", run: () => this.#scroller?.scrollBy(1) },
      { key: "k", run: () => this.#scroller?.scrollBy(-1) },
      { key: "esc", run: this.close, description: "Close" },
    ];
  }
}
