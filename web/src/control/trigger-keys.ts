/**
 * Firing triggers by hand, as the TUI's `ctrl+g`, `ctrl+d`, `ctrl+u` and `ctrl+a` do in
 * `orbit.tui.view.frontend`: the keys bound, and what the top bar's Triggers menu fires.
 */

import type { AppEvent, AppState } from "../state/app";
import { findTriggerKeys, isFiring } from "../state/triggers";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";

/** What firing reaches: the desk to send through, and the app's state to tell. */
export interface TriggerDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
}

/**
 * Fires triggers through `deps` with `FireTrigger`, a refusal showing in the conversation, as the
 * TUI's does.
 */
export class TriggerControl {
  readonly #deps: TriggerDeps;

  constructor(deps: TriggerDeps) {
    this.#deps = deps;
  }

  /** The trigger keys bound in `state`, each shown in the footer by its trigger's label. */
  keys(state: AppState): Binding[] {
    return findTriggerKeys(state).map(({ key, trigger, label, whileTyping }) => ({
      key,
      description: label,
      whileTyping,
      run: () => this.fire(state, trigger),
    }));
  }

  /** Fire the trigger named `trigger`, as its key or its menu item does; nothing unless `state` fires. */
  fire(state: AppState, trigger: string): void {
    if (!isFiring(state)) {
      return;
    }
    const dispatch = this.#deps.dispatch;
    this.#deps.desk.send(
      { type: "fire_trigger", trigger },
      { why: (message) => dispatch({ kind: "refusalShown", message }) },
    );
  }
}
