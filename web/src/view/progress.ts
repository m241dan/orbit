/**
 * Notes on a task's run, ported from `orbit_tui.view.progress`: its header, its verification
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
import { findById } from "../state/ids";
import { mergedEntry, type Shown, showNotice } from "./transcript";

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
 * A task's header, in bold and the accent colour: its id and prompt, titled by its prompt, or its
 * id alone, untitled, for a task the list doesn't hold.
 */
function taskStartedEntry(event: TaskStarted, tasks: readonly TaskState[]): Shown {
  const state = findById(tasks, event.task_id);
  if (state === null) {
    return { text: `Task ${event.task_id}`, kind: "user", parts: { part: "header", title: "" } };
  }
  const title = state.task.prompt;
  return { text: `Task ${state.id}: ${title}`, kind: "user", parts: { part: "header", title } };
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
      return showNotice("verify", `Verifying: ${stepName(steps, event.step)}…`, { glyph: "🔍" });
    case "verification_skipped":
      return showNotice("verify", `Verification skipped: ${SKIP_REASONS[event.reason]}`, {
        glyph: "⏩",
        status: "skipped",
      });
    case "verification_finished":
      return verificationFinishedEntry(event, steps);
  }
}

/**
 * A verification step's result, the step named as `steps` name it: reused, passed or failed; a
 * reused step never reads as a fresh pass.
 */
function verificationFinishedEntry(
  event: VerificationFinished,
  steps: readonly StepState[],
): Shown {
  const name = stepName(steps, event.step);
  switch (event.result) {
    case "reused":
      return showNotice("verify", `Verification reused: ${name}`, {
        glyph: "🔁",
        status: "reused",
      });
    case "passed":
      return showNotice("verify", `Verification passed: ${name}`, {
        glyph: "✅",
        status: "passed",
      });
    case "failed":
      return showNotice("error", `Verification failed: ${name}`, { glyph: "❌", status: "failed" });
  }
}
