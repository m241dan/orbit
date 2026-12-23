import type { MergeHold } from "../protocol";
import { type AppState, isPageOpen } from "./app";

export const WORK_LANE = "work";

export type RunAction = "run" | "stopRun" | "stopTurn" | "reset" | "release";

const RUN_ACTIONS: readonly RunAction[] = ["run", "stopRun", "stopTurn", "reset", "release"];

const NO_ACTIONS: ReadonlySet<RunAction> = new Set();

export const MORE_ACTIONS: readonly RunAction[] = ["stopTurn", "reset", "release"];

export interface MoreActions {
  readonly actions: readonly RunAction[];
  readonly enabled: boolean;
}

export function findBoundActions(state: AppState): ReadonlySet<RunAction> {
  if (!isPageOpen(state)) {
    return NO_ACTIONS;
  }
  return new Set(RUN_ACTIONS.filter((action) => action !== "release" || isHeld(state.mergeHolds)));
}

export function findOfferedActions(state: AppState): ReadonlySet<RunAction> {
  const bound = [...findBoundActions(state)];
  return new Set(bound.filter((action) => action !== "run" || !isWorking(state)));
}

export function listMoreActions(
  holds: readonly MergeHold[],
  offered: ReadonlySet<RunAction>,
): MoreActions {
  const actions = MORE_ACTIONS.filter((action) => action !== "release" || isHeld(holds));
  return { actions, enabled: actions.some((action) => offered.has(action)) };
}

function isHeld(holds: readonly MergeHold[]): boolean {
  return holds.length > 0;
}

function isWorking(state: AppState): boolean {
  return state.conversation.busy[WORK_LANE] === true;
}
