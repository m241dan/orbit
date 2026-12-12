/** Notes on a task's run: the status, tone and title each carries beside its text. */

import type { StepState, TaskState } from "../protocol";
import { progressEntry, type TaskProgress } from "./progress";
import type { Shown } from "./transcript";

const TASKS = [{ id: "8", status: "running", task: { prompt: "Wire it" } } as TaskState];

const STEPS = [{ name: "Lint" } as StepState];

/** `event` as its entry, the task and step named as `TASKS` and `STEPS` list them. */
function noted(event: TaskProgress): Shown {
  return progressEntry(event, TASKS, STEPS);
}

test("a listed task's header reads its id and prompt, titled by its prompt", () => {
  expect(noted({ type: "task_started", task_id: "8" })).toEqual({
    text: "Task 8: Wire it",
    kind: "user",
    parts: { part: "header", title: "Wire it" },
  });
});

test("a header of a task the list doesn't hold reads its id alone, untitled", () => {
  expect(noted({ type: "task_started", task_id: "9" })).toEqual({
    text: "Task 9",
    kind: "user",
    parts: { part: "header", title: "" },
  });
});

test.each([
  [
    { type: "verification_finished", task_id: "8", step: 0, passed: true },
    "✅ Verification passed: Lint",
    "verify",
    { words: "Verification passed: Lint", status: "passed", tone: "plain" },
  ],
  [
    { type: "verification_finished", task_id: "8", step: 0, passed: true, run: "reused" },
    "🔁 Verification reused: Lint",
    "verify",
    { words: "Verification reused: Lint", status: "reused", tone: "plain" },
  ],
  [
    { type: "verification_finished", task_id: "8", step: 1, passed: false },
    "❌ Verification failed: step 2",
    "error",
    { words: "Verification failed: step 2", status: "failed", tone: "error" },
  ],
  [
    { type: "verification_skipped", task_id: "8", reason: "no_changes" },
    "⏩ Verification skipped: no files changed",
    "verify",
    { words: "Verification skipped: no files changed", status: "skipped", tone: "plain" },
  ],
  [
    { type: "verification_started", task_id: "8", step: 0 },
    "🔍 Verifying: Lint…",
    "verify",
    { words: "Verifying: Lint…", status: null, tone: "plain" },
  ],
  [
    { type: "task_merged", task_id: "8", result: "merged" },
    "⇢ Merged into the base branch.",
    "verify",
    { words: "Merged into the base branch.", status: "completed", tone: "plain" },
  ],
  [
    { type: "task_merged", task_id: "8", result: "conflict", detail: "a.py" },
    "⚠ Not merged (conflict): a.py",
    "verify",
    { words: "Not merged (conflict): a.py", status: null, tone: "warn" },
  ],
] as const)("%j reads %j as a %s notice", (event, text, kind, notice) => {
  expect(noted(event)).toEqual({ text, kind, parts: { part: "notice", ...notice } });
});
