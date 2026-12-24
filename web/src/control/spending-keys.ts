import { type AppEvent, type AppState, isConversationalShown } from "../state/app";
import type { Binding } from "./bindings";
import { bindMoves } from "./moves";
import { HeldScroller } from "./scroller";

export const OPEN_SPENDING_KEY = "u";

export interface SpendingDeps {
  readonly dispatch: (event: AppEvent) => void;
  readonly read: () => AppState;
}

export class SpendingControl {
  readonly #dispatch: (event: AppEvent) => void;
  readonly #read: () => AppState;
  readonly #scroller = new HeldScroller();

  constructor(deps: SpendingDeps) {
    this.#dispatch = deps.dispatch;
    this.#read = deps.read;
  }

  readonly attach = this.#scroller.attach;

  readonly open = (): void => {
    this.#dispatch({ kind: "spendingOpened" });
  };

  readonly close = (): void => {
    this.#dispatch({ kind: "spendingClosed" });
  };

  keys(): Binding[] {
    if (!isConversationalShown(this.#read())) {
      return [];
    }
    return [{ key: OPEN_SPENDING_KEY, run: this.open, description: "Usage" }];
  }

  openKeys(): Binding[] {
    return [
      ...bindMoves(this.#scroller.scroll, "letters"),
      { key: "esc", run: this.close, description: "Close" },
    ];
  }
}
