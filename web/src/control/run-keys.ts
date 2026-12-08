/**
 * Running, stopping and resetting, as the TUI's `ctrl+r`, `ctrl+s`, `ctrl+x`, `ctrl+n` and
 * `ctrl+f` do in `orbit.tui.view.frontend`: the keys bound, the buttons of the top bar and the
 * panel header, and the confirmation asked before resetting a role or releasing the merge hold.
 */

import type { CancelTurn, ReleaseHold, ResetConversation, RunTasks } from "../protocol";
import { type AppEvent, type AppState, findPromptSeat } from "../state/app";
import { findBoundActions, findOfferedActions, type RunAction, WORK_LANE } from "../state/running";
import { confirmRelease, confirmReset } from "../view/confirm";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";

/**
 * An action's key, named as the TUI names it, the `label` of its button or menu item, the
 * `description` the footer shows it by, and whether it works while typing in the prompt, as the
 * TUI's does where its prompt doesn't take the key itself.
 */
export interface ActionKey {
  readonly action: RunAction;
  readonly key: string;
  readonly label: string;
  readonly description: string;
  readonly whileTyping: boolean;
}

/** Each action's key. */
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

/**
 * The actions' keys, in the order the TUI's footer lists them; `ctrl+x` cuts while typing, so it
 * stops nothing there.
 */
export const ACTION_KEYS: readonly ActionKey[] = (
  ["run", "release", "stopRun", "stopTurn", "reset"] as const
).map((action) => KEY_OF[action]);

/** The actions the top bar's `⋯` menu holds, in order; Release hold only while merges are held. */
export const MORE_ACTIONS: readonly RunAction[] = ["stopTurn", "reset", "release"];

/** The key of `action`, as `ACTION_KEYS` lists it. */
export function findActionKey(action: RunAction): ActionKey {
  return KEY_OF[action];
}

/** What the actions reach: the desk to send through, and the app's state to tell. */
export interface RunDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
}

/**
 * Runs, stops and resets through `deps`, a refusal of what it sends showing in the conversation,
 * as the TUI's does.
 */
export class RunControl {
  readonly #deps: RunDeps;

  constructor(deps: RunDeps) {
    this.#deps = deps;
  }

  /**
   * The keys bound in `state`, while it views a session with nothing over it: each action's,
   * `ctrl+f` only while merges are held.
   */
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

  /** The confirmation's keys in `state`: `y` goes ahead, `n` and `esc` cancel. */
  confirmKeys(state: AppState): Binding[] {
    const no = () => this.answer(state, false);
    return [
      { key: "y", run: () => this.answer(state, true), description: "Confirm" },
      { key: "n", run: no, description: "Cancel" },
      { key: "esc", run: no },
    ];
  }

  /** The actions the buttons and menu items offer in `state`: those whose key would act. */
  offers(state: AppState): ReadonlySet<RunAction> {
    return findOfferedActions(state);
  }

  /**
   * Take `action` in `state`, as its key does: nothing unless `state` offers it, so `ctrl+r` does
   * nothing while the task run works, as the TUI's.
   */
  act(state: AppState, action: RunAction): void {
    if (findOfferedActions(state).has(action)) {
      ACTS[action](this, state);
    }
  }

  /** Close the confirmation open in `state`, sending its command if `confirmed`. */
  answer(state: AppState, confirmed: boolean): void {
    this.#deps.dispatch({ kind: "confirmClosed" });
    if (confirmed && state.confirm !== null) {
      this.send(state.confirm.command);
    }
  }

  /** Ask for `event`'s confirmation first. */
  ask(event: AppEvent): void {
    this.#deps.dispatch(event);
  }

  /** Send `command`, the conversation saying why if it's refused. */
  send(command: RunTasks | CancelTurn | ResetConversation | ReleaseHold): void {
    const dispatch = this.#deps.dispatch;
    this.#deps.desk.send(command, {
      why: (message) => dispatch({ kind: "refusalShown", message }),
    });
  }
}

/** What each action does in a state, through the control. */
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
