import type { AppEvent, AppState } from "../state/app";
import { findTriggerKeys, isFiring } from "../state/triggers";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";

export interface TriggerDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
  readonly read: () => AppState;
}

export class TriggerControl {
  readonly #deps: TriggerDeps;

  constructor(deps: TriggerDeps) {
    this.#deps = deps;
  }

  keys(): Binding[] {
    return findTriggerKeys(this.#deps.read()).map(({ key, trigger, label, whileTyping }) => ({
      key,
      description: label,
      whileTyping,
      run: () => this.fire(trigger),
    }));
  }

  fire(trigger: string): void {
    if (!isFiring(this.#deps.read())) {
      return;
    }
    const dispatch = this.#deps.dispatch;
    this.#deps.desk.send(
      { type: "fire_trigger", trigger },
      { why: (message) => dispatch({ kind: "refusalShown", message }) },
    );
  }
}
