import type { AppEvent } from "../state/app";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";
import { bindMoves } from "./moves";
import { HeldScroller } from "./scroller";

export interface HaltDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
}

/** Quiet, as the halt's modal shows its explanation. */
function ignoreRefusal(): void {}

export class HaltControl {
  readonly #deps: HaltDeps;
  readonly #scroller = new HeldScroller();

  constructor(deps: HaltDeps) {
    this.#deps = deps;
  }

  readonly attach = this.#scroller.attach;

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

  /** The session stays halted. */
  readonly close = (): void => {
    this.#deps.dispatch({ kind: "haltClosed" });
  };

  keys(): Binding[] {
    return [
      { key: "enter", run: this.retry, description: "Try again" },
      ...bindMoves(this.#scroller.scroll),
      { key: "esc", run: this.close, description: "Close" },
    ];
  }
}
