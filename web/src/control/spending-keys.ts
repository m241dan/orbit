/** The breakdown of usage by role: `u` opening it on a conversational role's tab, and its keys. */

import { type AppEvent, type AppState, isConversationalShown } from "../state/app";
import type { Binding } from "./bindings";
import { bindMoves } from "./moves";
import { HeldScroller } from "./scroller";

/** The key opening the breakdown of usage by role. */
export const OPEN_SPENDING_KEY = "u";

/** What the breakdown's controller reaches: the app's state. */
export interface SpendingDeps {
  readonly dispatch: (event: AppEvent) => void;
}

/**
 * The breakdown of usage by role, opened by `u` on a conversational role's tab or the usage
 * panel's head's `Usage by role` button, scrolled through the scroller it's attached to, and
 * closed by `esc`.
 */
export class SpendingControl {
  readonly #dispatch: (event: AppEvent) => void;
  readonly #scroller = new HeldScroller();

  constructor(deps: SpendingDeps) {
    this.#dispatch = deps.dispatch;
  }

  /** Scroll the breakdown through `scroller` from now on; none for `null`, once it's gone. */
  readonly attach = this.#scroller.attach;

  /** Open the breakdown, as the usage panel's head's `Usage by role` button does. */
  readonly open = (): void => {
    this.#dispatch({ kind: "spendingOpened" });
  };

  /** Close the breakdown, as its close button does. */
  readonly close = (): void => {
    this.#dispatch({ kind: "spendingClosed" });
  };

  /**
   * The keys bound in `state`: `u` opens the breakdown while a conversational role's tab is
   * shown. The app binds them only while viewing a session with no picker open.
   */
  keys(state: AppState): Binding[] {
    if (!isConversationalShown(state)) {
      return [];
    }
    return [{ key: OPEN_SPENDING_KEY, run: this.open, description: "Usage" }];
  }

  /** The breakdown's keys while it shows: `j`/`k` scroll it, and `esc` closes it. */
  openKeys(): Binding[] {
    return [
      ...bindMoves(this.#scroller.scroll, "letters"),
      { key: "esc", run: this.close, description: "Close" },
    ];
  }
}
