/**
 * How a status looks wherever it's drawn as an icon: a task's or a verification step's, by one of
 * `orbit.css`'s `.status` classes and the word naming it, so status never relies on colour alone.
 */

import type { StepState, TaskState } from "../protocol";

/** A status a task or a verification step stands at. */
export type ShownStatus = NonNullable<TaskState["status"]> | NonNullable<StepState["status"]>;

/** The look of a status icon: its `.status` class in `orbit.css`. */
export type StatusLook =
  | "done"
  | "failed"
  | "pending"
  | "running"
  | "stopped"
  | "skipped"
  | "draft";

/** A status as an icon draws it: its `look`, and the `word` naming it. */
export interface StatusShown {
  readonly look: StatusLook;
  readonly word: string;
}

/** Each status's look, and its word where that isn't the look's name. */
const LOOKS: Readonly<Record<ShownStatus, readonly [StatusLook, string?]>> = {
  completed: ["done"],
  passed: ["done"],
  error: ["failed"],
  failed: ["failed"],
  gave_up: ["failed", "gave up"],
  pending: ["pending"],
  running: ["running"],
  verifying: ["running", "verifying"],
  cancelled: ["stopped"],
  skipped: ["skipped"],
  reused: ["done", "reused"],
  unverified: ["failed", "unverified"],
  draft: ["draft"],
};

/** How `status` looks as an icon, and the word naming it. */
export function findStatusLook(status: ShownStatus): StatusShown {
  const [look, word = look] = LOOKS[status];
  return { look, word };
}
