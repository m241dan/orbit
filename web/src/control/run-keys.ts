/**
 * Running, stopping and resetting, as the TUI's `ctrl+r`, `ctrl+s`, `ctrl+x`, `ctrl+n` and
 * `ctrl+f` do in `orbit.tui.view.frontend`: the keys bound, the toolbar's buttons, and the
 * confirmation asked before resetting a role or releasing the merge hold.
 */

import type { CancelTurn, ReleaseHold, ResetConversation, RunTasks } from "../protocol";
import { type AppEvent, type AppState, findPromptSeat, isPicking } from "../state/app";
import { findLinkNotice } from "../state/link";
import { confirmRelease, confirmReset } from "../view/confirm";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";

/** The lane the task run works in, which `ctrl+s` stops. */
const WORK_LANE = "work";

/** An action the keys and the toolbar take. */
export type RunAction = "run" | "stopRun" | "stopTurn" | "reset" | "release";

/**
 * An action's key, named as the TUI names it, the toolbar's `label` for its button, the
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

/**
 * The actions' keys, in the order the TUI's footer lists them; `ctrl+x` cuts while typing, so it
 * stops nothing there.
 */
export const ACTION_KEYS: readonly ActionKey[] = [
  { action: "run", key: "ctrl+r", label: "Run", description: "Run tasks", whileTyping: true },
  {
    action: "release",
    key: "ctrl+f",
    label: "Release hold",
    description: "Release merges",
    whileTyping: true,
  },
  {
    action: "stopRun",
    key: "ctrl+s",
    label: "Stop run",
    description: "Stop run",
    whileTyping: true,
  },
  {
    action: "stopTurn",
    key: "ctrl+x",
    label: "Stop turn",
    description: "Stop turn",
    whileTyping: false,
  },
  {
    action: "reset",
    key: "alt+n",
    label: "Reset",
    description: "Reset conversation",
    whileTyping: true,
  },
];

/** The order the toolbar's buttons come in. */
const TOOLBAR_ORDER: readonly RunAction[] = ["run", "stopRun", "stopTurn", "reset", "release"];

/** The actions' keys in the order the toolbar's buttons come in. */
export const TOOLBAR_KEYS: readonly ActionKey[] = TOOLBAR_ORDER.flatMap((action) =>
  ACTION_KEYS.filter((each) => each.action === action),
);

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
    const offered = isActing(state) ? ACTION_KEYS : [];
    return offered
      .filter(({ action }) => action !== "release" || isHeld(state))
      .map(({ action, key, description, whileTyping }) => ({
        key,
        description,
        whileTyping,
        run: () => this.act(state, action),
      }));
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

  /** The actions the toolbar offers in `state`: those whose key would act. */
  offers(state: AppState): ReadonlySet<RunAction> {
    if (!isActing(state)) {
      return new Set();
    }
    return new Set(
      ACTION_KEYS.map(({ action }) => action).filter(
        (action) =>
          (action !== "run" || !isWorking(state)) && (action !== "release" || isHeld(state)),
      ),
    );
  }

  /** Take `action` in `state`, as its key does. */
  act(state: AppState, action: RunAction): void {
    ACTS[action](this, state);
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
  run: (control, state) => {
    // As the TUI's, nothing while the task run already works.
    if (!isWorking(state)) {
      control.send({ type: "run_tasks" });
    }
  },
  stopRun: (control) => control.send({ type: "cancel_turn", lane: WORK_LANE }),
  stopTurn: (control, state) =>
    control.send({ type: "cancel_turn", lane: findPromptSeat(state).lane }),
  reset: (control, state) =>
    control.ask({ kind: "confirmOpened", confirm: confirmReset(findPromptSeat(state).name) }),
  release: (control, state) => {
    // The control plane refuses it if the holds lifted meanwhile.
    if (isHeld(state)) {
      control.ask({ kind: "confirmOpened", confirm: confirmRelease(state.mergeHolds) });
    }
  },
};

/** Whether `state` views a session with no picker, modal or editor over it, so the actions act. */
function isActing(state: AppState): boolean {
  return state.place.session !== null && !isPicking(state) && isUncovered(state);
}

/** Whether nothing covers the page in `state`: no modal, task editor or confirmation. */
function isUncovered(state: AppState): boolean {
  const covers = [findLinkNotice(state.link, state.asking), state.why, state.editor, state.confirm];
  return state.page === "live" && covers.every((cover) => cover === null);
}

/** Whether merges are held in the session `state` views. */
function isHeld(state: AppState): boolean {
  return state.mergeHolds.length > 0;
}

/** Whether the task run works in `state`, its lane busy. */
function isWorking(state: AppState): boolean {
  return state.conversation.busy[WORK_LANE] === true;
}
