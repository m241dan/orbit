/** The sheet of keyboard shortcuts `?` opens: closing it, and its keys while it shows. */

import type { AppEvent } from "../state/app";
import type { Binding } from "./bindings";

/** What the sheet's controller reaches: the app's state. */
export interface ShortcutsDeps {
  readonly dispatch: (event: AppEvent) => void;
}

/**
 * The sheet of keyboard shortcuts, which the app's `?` opens: `esc` or its Close button closes
 * it, even while typing in its filter box.
 */
export class ShortcutsControl {
  readonly #dispatch: (event: AppEvent) => void;

  constructor(deps: ShortcutsDeps) {
    this.#dispatch = deps.dispatch;
  }

  /** Close the sheet, as its Close button does. */
  readonly close = (): void => {
    this.#dispatch({ kind: "shortcutsClosed" });
  };

  /** The sheet's keys while it shows: `esc` closes it, even while typing in its filter box. */
  keys(): Binding[] {
    return [{ key: "esc", run: this.close, whileTyping: true, description: "Close" }];
  }
}
