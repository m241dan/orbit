import type { AppEvent } from "../state/app";
import type { Binding } from "./bindings";

export interface ShortcutsDeps {
  readonly dispatch: (event: AppEvent) => void;
}

export class ShortcutsControl {
  readonly #dispatch: (event: AppEvent) => void;

  constructor(deps: ShortcutsDeps) {
    this.#dispatch = deps.dispatch;
  }

  readonly close = (): void => {
    this.#dispatch({ kind: "shortcutsClosed" });
  };

  readonly filter = (text: string): void => {
    this.#dispatch({ kind: "shortcutsFiltered", filter: text });
  };

  keys(): Binding[] {
    return [{ key: "esc", run: this.close, whileTyping: true, description: "Close" }];
  }
}
