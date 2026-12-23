import type { AppEvent } from "../state/app";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";

export interface TakeoverDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
}

/**
 * A refused answer asks again while the offer is still open; `OwnershipTaken` or
 * `OwnershipDeclined` settles it.
 */
export class TakeoverControl {
  readonly #deps: TakeoverDeps;

  constructor(deps: TakeoverDeps) {
    this.#deps = deps;
  }

  readonly answer = (take: boolean): void => {
    const dispatch = this.#deps.dispatch;
    dispatch({ kind: "takeoverAnswered" });
    this.#deps.desk.send(
      { type: "take_ownership", take },
      { why: () => dispatch({ kind: "takeoverRefused" }) },
    );
  };

  keys(): Binding[] {
    const stay = () => this.answer(false);
    return [
      { key: "y", run: () => this.answer(true), description: "Take over" },
      { key: "n", run: stay, description: "Stay read-only" },
      { key: "esc", run: stay },
    ];
  }
}
