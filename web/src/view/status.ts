import type { StepState, TaskState } from "../protocol";

export type ShownStatus = NonNullable<TaskState["status"]> | NonNullable<StepState["status"]>;

export type StatusLook =
  | "done"
  | "failed"
  | "pending"
  | "running"
  | "stopped"
  | "skipped"
  | "draft";

export interface StatusShown {
  readonly look: StatusLook;
  readonly word: string;
}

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

export function findStatusLook(status: ShownStatus): StatusShown {
  const [look, word = look] = LOOKS[status];
  return { look, word };
}
