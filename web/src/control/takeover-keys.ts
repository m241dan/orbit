/**
 * The modal offering a freed repository, as `orbit.tui.takeover.TakeoverHost` and
 * `orbit.tui.view.takeover.TakeoverOffer` drive it: taking the repository over or staying
 * read-only, with `TakeOwnership`.
 */

import type { AppEvent } from "../state/app";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";

/** What the offer's controller reaches: the desk sending `TakeOwnership`, and the app's state. */
export interface TakeoverDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
}

/**
 * The offer of the repository: `y` or its take over button takes it, `n`, `esc` or its stay
 * read-only button declines it; a refused answer asks again while the offer is still open, and
 * `OwnershipTaken` or `OwnershipDeclined` settles it.
 */
export class TakeoverControl {
  readonly #deps: TakeoverDeps;

  constructor(deps: TakeoverDeps) {
    this.#deps = deps;
  }

  /** Answer the offer: take the repository over if `take`, else stay read-only. */
  readonly answer = (take: boolean): void => {
    const dispatch = this.#deps.dispatch;
    dispatch({ kind: "takeoverAnswered" });
    this.#deps.desk.send(
      { type: "take_ownership", take },
      { why: () => dispatch({ kind: "takeoverRefused" }) },
    );
  };

  /** The keys bound while the offer shows: `y` takes the repository over, `n` and `esc` don't. */
  keys(): Binding[] {
    const stay = () => this.answer(false);
    return [
      { key: "y", run: () => this.answer(true), description: "Take over" },
      { key: "n", run: stay, description: "Stay read-only" },
      { key: "esc", run: stay },
    ];
  }
}
