/**
 * Notes on a task's run, ported from `orbit.tui.view.progress`: its header, its verification
 * results and its merge, and the numbers the task list gives tasks, which headers name.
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

/**
 * The outline number of each of `tasks`, by id: `1`, `2`, … for tasks, and `2.1`, `2.2`, …
 * for the fixes under task 2, a fix of a fix too; a fix whose task isn't listed is a task.
 */
export function taskNumbers(tasks: readonly TaskState[]): Readonly<Record<string, string>> {
  return tasks.reduce(numbered, NO_NUMBERS).numbers;
}

/**
 * The tasks numbered so far: their `numbers` and the top-level task each belongs to, `topOf`,
 * by id, the fixes numbered under each top-level task, and how many top-level tasks there are.
 */
interface Numbering {
  readonly numbers: Readonly<Record<string, string>>;
  readonly topOf: Readonly<Record<string, string>>;
  readonly fixes: Readonly<Record<string, number>>;
  readonly tops: number;
}

const NO_NUMBERS: Numbering = { numbers: {}, topOf: {}, fixes: {}, tops: 0 };

/** `numbering` with `state` numbered after the tasks before it, which its task comes among. */
function numbered(numbering: Numbering, state: TaskState): Numbering {
  const { numbers, topOf, fixes, tops } = numbering;
  const fixed = state.fixes ?? "";
  const top = Object.hasOwn(topOf, fixed) ? topOf[fixed] : undefined;
  if (top === undefined) {
    return {
      numbers: { ...numbers, [state.id]: String(tops + 1) },
      topOf: { ...topOf, [state.id]: state.id },
      fixes,
      tops: tops + 1,
    };
  }
  const fix = (fixes[top] ?? 0) + 1;
  return {
    numbers: { ...numbers, [state.id]: `${numbers[top]}.${fix}` },
    topOf: { ...topOf, [state.id]: top },
    fixes: { ...fixes, [top]: fix },
    tops,
  };
}

/** The name of step `step` of `steps`, or its number when `steps` don't hold it. */
function stepName(steps: readonly StepState[], step: number): string {
  return steps[step]?.name ?? `step ${step + 1}`;
}

/**
 * A task's header, in bold and the accent colour: its number and prompt, or its id alone for
 * a task the list doesn't hold.
 */
function taskStartedEntry(event: TaskStarted, tasks: readonly TaskState[]): Shown {
  const state = tasks.find((each) => each.id === event.task_id);
  if (state === undefined) {
    return [`Task ${event.task_id}`, "user"];
  }
  return [`Task ${taskNumbers(tasks)[state.id]}: ${state.task.prompt}`, "user"];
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
