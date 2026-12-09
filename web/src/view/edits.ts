/**
 * The rule of which tasks can be edited: not while a task runs, and never a review orbit queued
 * itself. It mirrors `orbit.protocol.edits`, which the backend refuses by, so keep the two in
 * step: the same checks, in the same order, with the same codes and messages.
 */

import type { TaskState } from "../protocol";
import { findStatus, RUNNING_STATUSES } from "./tasks";

/** The refusal code of a task that runs, as `orbit.protocol.codes.BUSY` has it. */
export const BUSY = "busy";

/** The refusal code of a review orbit queued, as `orbit.protocol.codes.INVALID` has it. */
export const INVALID = "invalid";

/** Why a task can't be edited: the refusal `code` the backend answers with, and its `message`. */
export interface EditRefusal {
  readonly code: string;
  readonly message: string;
}

/**
 * Whether `state` is a review orbit queued itself, booked into its review lane, rather than one
 * the user or the planner added, which the task says by being queued as a review.
 */
export function isOrbitReview(state: TaskState): boolean {
  return state.queued_as === "review";
}

/**
 * Why `state` can't be edited; `null` if it can. A running or verifying task can't change under
 * its agent, and a review orbit queued has a batch that's spent.
 */
export function findEditRefusal(state: TaskState): EditRefusal | null {
  if (RUNNING_STATUSES.has(findStatus(state))) {
    return { code: BUSY, message: `Task ${quoteId(state.id)} can't be edited while it runs.` };
  }
  if (isOrbitReview(state)) {
    return { code: INVALID, message: "Reviews can't be edited; remove it instead." };
  }
  return null;
}

/** `id` quoted as Python's `repr` quotes a string, which the backend's message uses. */
function quoteId(id: string): string {
  const escaped = id.replaceAll("\\", "\\\\");
  if (id.includes("'") && !id.includes('"')) {
    return `"${escaped}"`;
  }
  return `'${escaped.replaceAll("'", "\\'")}'`;
}
