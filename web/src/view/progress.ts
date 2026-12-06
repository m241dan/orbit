/**
 * Notes on a task's run, ported from `orbit.tui.view.progress`: its header, its verification
 * results and its merge.
 */

import type {
  StepState,
  TaskMerged,
  TaskStarted,
  TaskState,
  VerificationFinished,
  VerificationSkipped,
  VerificationStarted,
} from "../protocol";
import { mergedEntry, type Shown } from "./transcript";

/** Events noted as a task runs: its header, verification results and merge. */
export type TaskProgress =
  | TaskStarted
  | VerificationStarted
  | VerificationSkipped
  | VerificationFinished
  | TaskMerged;

const SKIP_REASONS: Readonly<Record<VerificationSkipped["reason"], string>> = {
  tools_off: "tools were off",
  no_changes: "no files changed",
  unchanged: "unchanged since the last failed check",
  no_steps: "no verification steps configured",
  no_matching_steps: "no step checks the files changed",
};

/** The name of step `step` of `steps`, or its number when `steps` don't hold it. */
function stepName(steps: readonly StepState[], step: number): string {
  return steps[step]?.name ?? `step ${step + 1}`;
}

/**
 * A task's header, in bold and the accent colour: its id and prompt, or its id alone for a
 * task the list doesn't hold.
 */
function taskStartedEntry(event: TaskStarted, tasks: readonly TaskState[]): Shown {
  const state = tasks.find((each) => each.id === event.task_id);
  if (state === undefined) {
    return [`Task ${event.task_id}`, "user"];
  }
  return [`Task ${state.id}: ${state.task.prompt}`, "user"];
}

/** `event` as its entry, the task named as `tasks` list it, the step as `steps` name it. */
export function progressEntry(
  event: TaskProgress,
  tasks: readonly TaskState[],
  steps: readonly StepState[],
): Shown {
  switch (event.type) {
    case "task_started":
      return taskStartedEntry(event, tasks);
    case "task_merged":
      return mergedEntry(event);
    case "verification_started":
      return [`🔍 Verifying: ${stepName(steps, event.step)}…`, "verify"];
    case "verification_skipped":
      return [`⏩ Verification skipped: ${SKIP_REASONS[event.reason]}`, "verify"];
    case "verification_finished":
      return verificationFinishedEntry(event, steps);
  }
}

/** A verification step's result, the step named as `steps` name it. */
function verificationFinishedEntry(
  event: VerificationFinished,
  steps: readonly StepState[],
): Shown {
  const name = stepName(steps, event.step);
  return event.passed
    ? [`✅ Verification passed: ${name}`, "verify"]
    : [`❌ Verification failed: ${name}`, "error"];
}
