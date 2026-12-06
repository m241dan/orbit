/** When each run action applies, as the TUI's `ctrl+r`, `ctrl+s`, `ctrl+x`, `alt+n` and `ctrl+f`. */

import { type AppState, isCovered, isPicking } from "./app";

/** The lane the task run works in, which `ctrl+s` stops. */
export const WORK_LANE = "work";

/** An action the keys and the toolbar take. */
export type RunAction = "run" | "stopRun" | "stopTurn" | "reset" | "release";

const RUN_ACTIONS: readonly RunAction[] = ["run", "stopRun", "stopTurn", "reset", "release"];

const NO_ACTIONS: ReadonlySet<RunAction> = new Set();

/**
 * The actions whose keys bind in `state`: none unless it views a session with no picker over it
 * and nothing covering the page; `release` only while merges are held.
 */
export function findBoundActions(state: AppState): ReadonlySet<RunAction> {
  if (state.place.session === null || isPicking(state) || isCovered(state)) {
    return NO_ACTIONS;
  }
  return new Set(RUN_ACTIONS.filter((action) => action !== "release" || isHeld(state)));
}

/**
 * The actions that act in `state`: those bound, but `run` not while the task run works, its key
 * then still bound but doing nothing, as the TUI's.
 */
export function findOfferedActions(state: AppState): ReadonlySet<RunAction> {
  const bound = [...findBoundActions(state)];
  return new Set(bound.filter((action) => action !== "run" || !isWorking(state)));
}

/** Whether merges are held in the session `state` views. */
function isHeld(state: AppState): boolean {
  return state.mergeHolds.length > 0;
}

/** Whether the task run works in `state`, its lane busy. */
function isWorking(state: AppState): boolean {
  return state.conversation.busy[WORK_LANE] === true;
}
