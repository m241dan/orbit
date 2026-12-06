/** The sidebar panels' rules: the verification steps, the review line and the merge holds. */

import type { StepState } from "../protocol";
import {
  followVerification,
  listMergeHoldLines,
  listStepLines,
  NO_VERIFICATION,
  OUTPUT_TAIL_LINES,
  outputTail,
  reviewLine,
  type StepStatus,
  type Verification,
} from "./panels";

/** Steps named `Unit tests`, `Lint`, … in order, each of the `statuses` given. */
function report(...statuses: StepStatus[]): StepState[] {
  const names = ["Unit tests", "Lint", "Types", "Docs", "Build", "Size"];
  return statuses.map((status, index) => ({ name: names[index] ?? "", status }));
}

/** The verification once `steps` come at `now`, after `previous`. */
function reported(
  steps: StepState[],
  now: number,
  previous: Verification = NO_VERIFICATION,
): Verification {
  return followVerification(previous, { steps }, now);
}

/** The text of each of `verification`'s step lines at `now`, a running one after `◜ `. */
function shown(verification: Verification, now: number): string[] {
  return listStepLines(verification, now).map(({ kind, text }) =>
    kind === "running" ? `◜ ${text}` : text,
  );
}

test("the steps show with their status, the running one with how long it has run", () => {
  const steps = reported(
    report("pending", "running", "passed", "failed", "cancelled", "skipped"),
    5_000,
  );

  expect(shown(steps, 5_000)).toEqual([
    "⏳ Unit tests",
    "◜ Lint · 0s",
    "✅ Types",
    "❌ Docs",
    "🛑 Build",
    "⏩ Size",
  ]);
});

test("a step saying nothing of its status is pending", () => {
  expect(shown(reported([{ name: "Lint" }], 0), 0)).toEqual(["⏳ Lint"]);
});

test("a running step is timed like a turn from when it started running", () => {
  const started = reported(report("running", "pending"), 1_000);

  expect(shown(started, 13_000)).toEqual(["◜ Unit tests · 12s", "⏳ Lint"]);
  expect(shown(reported(report("running", "pending"), 9_000, started), 126_000)[0]).toBe(
    "◜ Unit tests · 2m05s",
  );
});

test("the next step running is timed from when it started", () => {
  const first = reported(report("running", "pending"), 1_000);
  const second = reported(report("passed", "running"), 10_000, first);

  expect(shown(second, 12_000)).toEqual(["✅ Unit tests", "◜ Lint · 2s"]);
});

test("a clock behind the start shows no time run", () => {
  expect(shown(reported(report("running"), 5_000), 4_000)).toEqual(["◜ Unit tests · 0s"]);
});

test("a report keeps its title and output, and the next without them drops them", () => {
  const failed = followVerification(
    NO_VERIFICATION,
    { steps: report("failed"), title: "mutation", output: "boom" },
    0,
  );

  expect([failed.title, failed.output]).toEqual(["mutation", "boom"]);
  const next = followVerification(failed, { steps: report("pending") }, 0);
  expect([next.title, next.output]).toEqual(["", ""]);
});

test("a failed set's output shows its last lines", () => {
  const output = Array.from({ length: 12 }, (_, index) => `line ${index + 1}`).join("\n");

  expect(outputTail(`${output}\n`)).toEqual(
    Array.from({ length: OUTPUT_TAIL_LINES }, (_, index) => `line ${index + 3}`),
  );
  expect(outputTail("")).toEqual([]);
});

test.each<[string, Parameters<typeof reviewLine>[0], string]>([
  ["no review", null, ""],
  ["active review", { type: "review_status", paused: false, open_batches: 0 }, "review: active"],
  [
    "active review with open batches",
    { type: "review_status", paused: false, open_batches: 2 },
    "review: active · 2 open",
  ],
  ["paused review", { type: "review_status", paused: true, open_batches: 1 }, "review: paused"],
])("the review line says so for %s", (_, status, line) => {
  expect(reviewLine(status)).toBe(line);
});

test("the merge holds name each set and finding, then the work waiting", () => {
  const holds = [
    { set: "stress", commit: "1a2b3c4d5e", reason: "Stress tests failed" },
    {
      set: "bugs-reviewer",
      commit: "9f8e7d6c",
      reason: "blocking finding",
      finding: "Fix the race",
    },
  ];

  expect(listMergeHoldLines(holds, ["3", "5"])).toEqual([
    "stress failed on 1a2b3c4: Stress tests failed",
    "bugs-reviewer's blocking finding on 9f8e7d6: Fix the race",
    "waiting to merge: tasks 3 and 5",
  ]);
  expect(listMergeHoldLines([], ["7"])).toEqual(["waiting to merge: task 7"]);
  expect(listMergeHoldLines([], [])).toEqual([]);
});
