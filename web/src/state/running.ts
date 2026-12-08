/** When each run action applies, as the TUI's `ctrl+r`, `ctrl+s`, `ctrl+x`, `alt+n` and `ctrl+f`. */

import type { MergeHold } from "../protocol";
import { type AppState, isPageOpen } from "./app";

/** The lane the task run works in, which `ctrl+s` stops. */
export const WORK_LANE = "work";

/** An action the keys and the buttons of the top bar, its `⋯` menu and the panel header take. */
export type RunAction = "run" | "stopRun" | "stopTurn" | "reset" | "release";

const RUN_ACTIONS: readonly RunAction[] = ["run", "stopRun", "stopTurn", "reset", "release"];

const NO_ACTIONS: ReadonlySet<RunAction> = new Set();

/** The actions the top bar's `⋯` menu may hold, in order; Release hold only while merges are held. */
export const MORE_ACTIONS: readonly RunAction[] = ["stopTurn", "reset", "release"];

/** What the `⋯` menu lists: its `actions`, in order, and whether its button is `enabled`. */
export interface MoreActions {
  readonly actions: readonly RunAction[];
  readonly enabled: boolean;
}

/**
 * The actions whose keys bind in `state`: none unless the page takes actions; `release` only
 * while merges are held.
 */
export function findBoundActions(state: AppState): ReadonlySet<RunAction> {
  if (!isPageOpen(state)) {
    return NO_ACTIONS;
  }
  return new Set(RUN_ACTIONS.filter((action) => action !== "release" || isHeld(state.mergeHolds)));
}

/**
 * The actions that act in `state`: those bound, but `run` not while the task run works, its key
 * then still bound but doing nothing, as the TUI's.
 */
export function findOfferedActions(state: AppState): ReadonlySet<RunAction> {
  const bound = [...findBoundActions(state)];
  return new Set(bound.filter((action) => action !== "run" || !isWorking(state)));
}

/**
 * What the `⋯` menu lists while merges are held as `holds` says and `offered` acts: Stop turn,
 * Reset and, only while merges are held, Release hold, the button enabled while any is offered.
 */
export function listMoreActions(
  holds: readonly MergeHold[],
  offered: ReadonlySet<RunAction>,
): MoreActions {
  const actions = MORE_ACTIONS.filter((action) => action !== "release" || isHeld(holds));
  return { actions, enabled: actions.some((action) => offered.has(action)) };
}

/** Whether merges are held, as `holds` says. */
function isHeld(holds: readonly MergeHold[]): boolean {
  return holds.length > 0;
}

/** Whether the task run works in `state`, its lane busy. */
function isWorking(state: AppState): boolean {
  return state.conversation.busy[WORK_LANE] === true;
}
