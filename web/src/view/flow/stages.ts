import type { TaskState } from "../../protocol";
import { FAIL_LOOK_STATUSES, type LensLook, type LensSquare, type LensStrip } from "../lensStrip";
import { findStatus, isWaitingToMerge } from "../tasks";
import type { FlowContext } from "./filters";
import { findTaskScenarios, type ScenarioGate } from "./scenarioGate";

export type FlowStation =
  | "draft"
  | "code"
  | "checks"
  | "land"
  | "lenses"
  | "prove"
  | "merge"
  | "scenarios"
  | "done";

export type FlowReach = "passed" | "here" | "failed" | "held";

export interface FlowPlace {
  readonly station: FlowStation;
  readonly reach: FlowReach;
}

const PLACES: Readonly<Partial<Record<NonNullable<TaskState["status"]>, FlowPlace>>> = {
  draft: { station: "draft", reach: "here" },
  pending: { station: "draft", reach: "here" },
  running: { station: "code", reach: "here" },
  verifying: { station: "checks", reach: "here" },
};

const DONE: FlowPlace = { station: "done", reach: "passed" };

const AT_MERGE: FlowPlace = { station: "merge", reach: "here" };

const MERGE_PLACES: Readonly<Record<LensLook, FlowPlace>> = {
  ok: DONE,
  find: AT_MERGE,
  block: AT_MERGE,
  run: AT_MERGE,
  wait: AT_MERGE,
  fail: { station: "merge", reach: "failed" },
};

function placeUnmerged(strip: LensStrip): FlowPlace {
  if (strip.count > 0) {
    return AT_MERGE;
  }
  return strip.squares.some((square) => square.look === "fail")
    ? { station: "lenses", reach: "failed" }
    : DONE;
}

function isUnderway(square: LensSquare | null): boolean {
  return square?.look === "run" || square?.look === "wait";
}

function isProving(strip: LensStrip): boolean {
  return isUnderway(strip.provers) && (strip.merge === null || strip.merge.look === "wait");
}

function placeReviewed(strip: LensStrip): FlowPlace {
  if (strip.squares.some(isUnderway)) {
    return { station: "lenses", reach: "here" };
  }
  if (isProving(strip)) {
    return { station: "prove", reach: "here" };
  }
  return strip.merge === null ? placeUnmerged(strip) : MERGE_PLACES[strip.merge.look];
}

const SCENARIO_PLACES: Readonly<Record<ScenarioGate, FlowPlace>> = {
  none: DONE,
  passing: DONE,
  waiting: { station: "scenarios", reach: "here" },
  failing: { station: "scenarios", reach: "failed" },
};

function placeCompleted(task: TaskState, strip: LensStrip | null, context: FlowContext): FlowPlace {
  if (isWaitingToMerge(task, context.waitingToMerge)) {
    return { station: "land", reach: "held" };
  }
  const place = strip === null ? DONE : placeReviewed(strip);
  return place === DONE
    ? SCENARIO_PLACES[findTaskScenarios(context.scenarios, task.id).gate]
    : place;
}

/** A task that would stand at Done stands at Scenarios while a scenario it needs waits or fails. */
export function placeTask(
  task: TaskState,
  strip: LensStrip | null,
  context: FlowContext,
): FlowPlace {
  const status = findStatus(task);
  if (status === "completed") {
    return placeCompleted(task, strip, context);
  }
  if (FAIL_LOOK_STATUSES.has(status)) {
    return { station: task.verify_started_at ? "checks" : "code", reach: "failed" };
  }
  return PLACES[status] as FlowPlace;
}
