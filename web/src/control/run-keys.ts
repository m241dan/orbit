import type { CancelTurn, ReleaseHold, ResetConversation, RunTasks } from "../protocol";
import { type AppEvent, type AppState, findPromptSeat } from "../state/app";
import { findBoundActions, findOfferedActions, type RunAction, WORK_LANE } from "../state/running";
import {
  type ConfirmCommand,
  confirmRelease,
  confirmReset,
  type SessionDelete,
} from "../view/confirm";
import { changeBatch } from "./batch";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";
import { deleteReport } from "./report-keys";
import { changeSession } from "./sessions";

/** `whileTyping` where the prompt doesn't take the key itself. */
export interface ActionKey {
  readonly action: RunAction;
  readonly key: string;
  readonly label: string;
  readonly description: string;
  readonly whileTyping: boolean;
}

const KEY_OF: Readonly<Record<RunAction, ActionKey>> = {
  run: { action: "run", key: "ctrl+r", label: "Run", description: "Run tasks", whileTyping: true },
  release: {
    action: "release",
    key: "ctrl+f",
    label: "Release hold",
    description: "Release merges",
    whileTyping: true,
  },
  stopRun: {
    action: "stopRun",
    key: "ctrl+s",
    label: "Stop run",
    description: "Stop run",
    whileTyping: true,
  },
  stopTurn: {
    action: "stopTurn",
    key: "ctrl+x",
    label: "Stop turn",
    description: "Stop turn",
    whileTyping: false,
  },
  reset: {
    action: "reset",
    key: "alt+n",
    label: "Reset",
    description: "Reset conversation",
    whileTyping: true,
  },
};

/** `ctrl+x` cuts while typing, so it stops nothing there. */
export const ACTION_KEYS: readonly ActionKey[] = (
  ["run", "release", "stopRun", "stopTurn", "reset"] as const
).map((action) => KEY_OF[action]);

export function findActionKey(action: RunAction): ActionKey {
  return KEY_OF[action];
}

export interface RunDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
  readonly read: () => AppState;
}

export class RunControl {
  readonly #deps: RunDeps;

  constructor(deps: RunDeps) {
    this.#deps = deps;
  }

  keys(): Binding[] {
    const bound = findBoundActions(this.#deps.read());
    return ACTION_KEYS.filter(({ action }) => bound.has(action)).map(
      ({ action, key, description, whileTyping }) => ({
        key,
        description,
        whileTyping,
        run: () => this.act(action),
      }),
    );
  }

  confirmKeys(): Binding[] {
    const no = () => this.answer(false);
    return [
      { key: "y", run: () => this.answer(true), description: "Confirm" },
      { key: "n", run: no, description: "Cancel" },
      { key: "esc", run: no },
    ];
  }

  offers(): ReadonlySet<RunAction> {
    return findOfferedActions(this.#deps.read());
  }

  act(action: RunAction): void {
    const state = this.#deps.read();
    if (findOfferedActions(state).has(action)) {
      ACTS[action](this, state);
    }
  }

  answer(confirmed: boolean): void {
    const confirm = this.#deps.read().confirm;
    this.#deps.dispatch({ kind: "confirmClosed" });
    if (confirmed && confirm !== null) {
      this.#sendConfirmed(confirm.command);
    }
  }

  #sendConfirmed(command: ConfirmCommand): void {
    switch (command.type) {
      case "stop_batch":
      case "delete_batch":
        changeBatch(this.#deps, command);
        return;
      case "delete_report":
        deleteReport(this.#deps, command.id);
        return;
      case "delete_session":
        this.#deleteSession(command);
        return;
      default:
        this.send(command);
    }
  }

  #deleteSession({ from, ...command }: SessionDelete): void {
    changeSession(this.#deps, command, from);
  }

  ask(event: AppEvent): void {
    this.#deps.dispatch(event);
  }

  send(command: RunTasks | CancelTurn | ResetConversation | ReleaseHold): void {
    const dispatch = this.#deps.dispatch;
    this.#deps.desk.send(command, {
      why: (message) => dispatch({ kind: "refusalShown", message }),
    });
  }
}

const ACTS: Readonly<Record<RunAction, (control: RunControl, state: AppState) => void>> = {
  run: (control) => control.send({ type: "run_tasks" }),
  stopRun: (control) => control.send({ type: "cancel_turn", lane: WORK_LANE }),
  stopTurn: (control, state) =>
    control.send({ type: "cancel_turn", lane: findPromptSeat(state).lane }),
  reset: (control, state) =>
    control.ask({ kind: "confirmOpened", confirm: confirmReset(findPromptSeat(state).name) }),
  release: (control, state) =>
    control.ask({ kind: "confirmOpened", confirm: confirmRelease(state.mergeHolds) }),
};
