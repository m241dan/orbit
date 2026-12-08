/**
 * The storage halt's modal, as `orbit.tui.storage_halt.StorageHaltScreen` and
 * `orbit.tui.view.storage.StorageHalt` drive it: trying again with `ResumeStorage`, scrolling a
 * long explanation, and closing it.
 */

import type { AppEvent } from "../state/app";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";
import { bindMoves } from "./moves";
import { HeldScroller } from "./scroller";

/** What the halt's controller reaches: the desk sending `ResumeStorage`, and the app's state. */
export interface HaltDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
}

/** A refusal of trying again is quiet here, as the halt's modal shows its explanation. */
function ignoreRefusal(): void {}

/**
 * The storage halt's modal: `enter` or its Try again button sends `ResumeStorage`, the latest
 * try accepted lifting the halt; `j`/`k` or the arrows scroll it through the scroller it's
 * attached to, and `esc` or its Close button closes it, leaving its banner over
 * the composer.
 */
export class HaltControl {
  readonly #deps: HaltDeps;
  readonly #scroller = new HeldScroller();

  constructor(deps: HaltDeps) {
    this.#deps = deps;
  }

  /** Scroll the explanation through `scroller` from now on; none for `null`, once it's gone. */
  readonly attach = this.#scroller.attach;

  /** Try the writes again, lifting the halt once the latest try is accepted. */
  readonly retry = (): void => {
    this.#deps.desk.send(
      { type: "resume_storage" },
      {
        accepted: () => this.#deps.dispatch({ kind: "haltLifted" }),
        why: ignoreRefusal,
        supersedes: true,
      },
    );
  };

  /** Close the halt's modal, the session still halted. */
  readonly close = (): void => {
    this.#deps.dispatch({ kind: "haltClosed" });
  };

  /** The keys bound while the modal shows: `enter` tries again, `j`/`k` scroll, `esc` closes. */
  keys(): Binding[] {
    return [
      { key: "enter", run: this.retry, description: "Try again" },
      ...bindMoves(this.#scroller.scroll),
      { key: "esc", run: this.close, description: "Close" },
    ];
  }
}
