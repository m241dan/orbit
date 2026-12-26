import type { TaskState } from "../../protocol";
import { FAIL_LOOK_STATUSES, type LensLook, type LensSquare, type LensStrip } from "../lensStrip";
import { findStatus, isWaitingToMerge } from "../tasks";

export type FlowStation =
  | "draft"
  | "code"
  | "checks"
  | "land"
  | "lenses"
  | "prove"
  | "merge"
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

function placeCompleted(
  task: TaskState,
  strip: LensStrip | null,
  waiting: readonly string[],
): FlowPlace {
  if (isWaitingToMerge(task, waiting)) {
    return { station: "land", reach: "held" };
  }
  return strip === null ? DONE : placeReviewed(strip);
}

export function placeTask(
  task: TaskState,
  strip: LensStrip | null,
  waiting: readonly string[],
): FlowPlace {
  const status = findStatus(task);
  if (status === "completed") {
    return placeCompleted(task, strip, waiting);
  }
  if (FAIL_LOOK_STATUSES.has(status)) {
    return { station: task.verify_started_at ? "checks" : "code", reach: "failed" };
  }
  return PLACES[status] as FlowPlace;
}
