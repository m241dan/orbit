/** The verification panel's rules: the steps, a running one's time and a failed set's output. */

import type { StepState } from "../protocol";
import {
  followVerification,
  listPanelCards,
  listStepLines,
  NO_VERIFICATION,
  OUTPUT_TAIL_LINES,
  outputTail,
  PANEL_VIEWS,
  type StepStatus,
  type Verification,
  wordRunTitle,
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

/** Each of `verification`'s step lines at `now`: its status, name, and duration, if any. */
function shown(verification: Verification, now: number): string[] {
  return listStepLines(verification, now).map(({ status, name, duration }) =>
    [`${status} ${name}`, ...(duration === null ? [] : [duration])].join(" · "),
  );
}

test("the steps show with their status, the running one with how long it has run", () => {
  const steps = reported(
    report("pending", "running", "passed", "failed", "cancelled", "skipped"),
    5_000,
  );

  expect(shown(steps, 5_000)).toEqual([
    "pending Unit tests",
    "running Lint · 0s",
    "passed Types",
    "failed Docs",
    "cancelled Build",
    "skipped Size",
  ]);
});

test("a step saying nothing of its status is pending", () => {
  expect(shown(reported([{ name: "Lint" }], 0), 0)).toEqual(["pending Lint"]);
});

test("a running step is timed like a turn from when it started running", () => {
  const started = reported(report("running", "pending"), 1_000);

  expect(shown(started, 13_000)).toEqual(["running Unit tests · 12s", "pending Lint"]);
  expect(shown(reported(report("running", "pending"), 9_000, started), 126_000)[0]).toBe(
    "running Unit tests · 2m05s",
  );
});

test("the next step running is timed from when it started", () => {
  const first = reported(report("running", "pending"), 1_000);
  const second = reported(report("passed", "running"), 10_000, first);

  expect(shown(second, 12_000)).toEqual(["passed Unit tests", "running Lint · 2s"]);
});

test("a clock behind the start shows no time run", () => {
  expect(shown(reported(report("running"), 5_000), 4_000)).toEqual(["running Unit tests · 0s"]);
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

test("the Tasks view lists the task list, steps, agents and usage; Run the steps first", () => {
  expect(listPanelCards("tasks")).toEqual(["tasks", "steps", "agents", "usage"]);
  expect(listPanelCards("run")).toEqual(["steps", "tasks", "usage", "agents"]);
});

test("the panel header switches between Tasks and Run, in that order", () => {
  expect(PANEL_VIEWS.map(({ label }) => label)).toEqual(["Tasks", "Run"]);
});

test("the run's title is the one reported, else the task being verified, else nothing", () => {
  const verifying = [
    { id: "7", status: "completed" as const, task: { prompt: "go" } },
    { id: "8", status: "verifying" as const, task: { prompt: "go" } },
  ];
  expect(wordRunTitle({ ...NO_VERIFICATION, title: "mutation" }, verifying)).toBe("mutation");
  expect(wordRunTitle(NO_VERIFICATION, verifying)).toBe("task 8");
  expect(wordRunTitle(NO_VERIFICATION, verifying.slice(0, 1))).toBe("");
});
