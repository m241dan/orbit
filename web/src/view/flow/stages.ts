/**
 * The stage a Work task reached on its way through orbit, as Metro's stations and Orbital's rings
 * both read it: one rule, so the two tabs never disagree on where a task stands.
 */

import type { TaskState } from "../../protocol";
import { FAIL_LOOK_STATUSES, type LensLook, type LensStrip } from "../lensStrip";
import { findStatus, isWaitingToMerge } from "../tasks";

/** A stage a task can reach: Draft, Code, Checks, Land, Lenses, Merge pass or Done. */
export type FlowStation = "draft" | "code" | "checks" | "land" | "lenses" | "merge" | "done";

/**
 * How a task reached its stage: `passed` it, done; stands there `here` now; `failed` there; or
 * `held` there, waiting to merge.
 */
export type FlowReach = "passed" | "here" | "failed" | "held";

/** Where a task stands: its `station`, and how it reached it. */
export interface FlowPlace {
  readonly station: FlowStation;
  readonly reach: FlowReach;
}

/** Where a task at each status that neither failed nor completed stands. */
const PLACES: Readonly<Partial<Record<NonNullable<TaskState["status"]>, FlowPlace>>> = {
  draft: { station: "draft", reach: "here" },
  pending: { station: "draft", reach: "here" },
  running: { station: "code", reach: "here" },
  verifying: { station: "checks", reach: "here" },
};

/** A landed task at Done. */
const DONE: FlowPlace = { station: "done", reach: "passed" };

/** A task standing at the merge pass. */
const AT_MERGE: FlowPlace = { station: "merge", reach: "here" };

/** Where a task stands by its merge pass's look: Done once done, failed there, else there. */
const MERGE_PLACES: Readonly<Record<LensLook, FlowPlace>> = {
  ok: DONE,
  find: AT_MERGE,
  block: AT_MERGE,
  run: AT_MERGE,
  wait: AT_MERGE,
  fail: { station: "merge", reach: "failed" },
};

/**
 * Where a reviewed, landed task with no merge pass stands by its `strip`: at Merge pass when its
 * lenses reported findings, as one is queued for them; else failed at Lenses when a lens failed;
 * else Done.
 */
function placeUnmerged(strip: LensStrip): FlowPlace {
  if (strip.count > 0) {
    return AT_MERGE;
  }
  return strip.squares.some((square) => square.look === "fail")
    ? { station: "lenses", reach: "failed" }
    : DONE;
}

/**
 * Where a reviewed, landed task stands by its `strip`: at Lenses while a lens runs or waits; as
 * its merge pass has it when it has one; else as `placeUnmerged` has it.
 */
function placeReviewed(strip: LensStrip): FlowPlace {
  if (strip.squares.some((square) => square.look === "run" || square.look === "wait")) {
    return { station: "lenses", reach: "here" };
  }
  return strip.merge === null ? placeUnmerged(strip) : MERGE_PLACES[strip.merge.look];
}

/**
 * Where a completed `task` stands: held at Land while `waiting` to merge, else Done once landed
 * with no review, else as its review's `strip` has it.
 */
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

/**
 * Where `task` stands, its review's `strip` and the tasks `waiting` to merge read: a failed task
 * at Code if it ended before verifying, else at Checks.
 */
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
