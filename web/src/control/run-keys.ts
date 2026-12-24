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
}

export class RunControl {
  readonly #deps: RunDeps;

  constructor(deps: RunDeps) {
    this.#deps = deps;
  }

  keys(state: AppState): Binding[] {
    const bound = findBoundActions(state);
    return ACTION_KEYS.filter(({ action }) => bound.has(action)).map(
      ({ action, key, description, whileTyping }) => ({
        key,
        description,
        whileTyping,
        run: () => this.act(state, action),
      }),
    );
  }

  confirmKeys(state: AppState): Binding[] {
    const no = () => this.answer(state, false);
    return [
      { key: "y", run: () => this.answer(state, true), description: "Confirm" },
      { key: "n", run: no, description: "Cancel" },
      { key: "esc", run: no },
    ];
  }

  offers(state: AppState): ReadonlySet<RunAction> {
    return findOfferedActions(state);
  }

  act(state: AppState, action: RunAction): void {
    if (findOfferedActions(state).has(action)) {
      ACTS[action](this, state);
    }
  }

  answer(state: AppState, confirmed: boolean): void {
    this.#deps.dispatch({ kind: "confirmClosed" });
    if (confirmed && state.confirm !== null) {
      this.#sendConfirmed(state.confirm.command);
    }
  }

  #sendConfirmed(command: ConfirmCommand): void {
    switch (command.type) {
      case "stop_batch":
      case "delete_batch":
        changeBatch(this.#deps, command);
        return;
      case "delete_report":
        this.#deleteReport(command.id);
        return;
      case "delete_session":
        this.#deleteSession(command);
        return;
      default:
        this.send(command);
    }
  }

  #deleteReport(id: number): void {
    const dispatch = this.#deps.dispatch;
    this.#deps.desk.send(
      { type: "delete_report", id },
      {
        accepted: () => dispatch({ kind: "reportDeleted", id }),
        why: (message) => dispatch({ kind: "refusalShown", message }),
      },
    );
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
