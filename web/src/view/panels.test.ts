/** The verification panel's rules: the steps, a running one's time and a failed set's output. */

import type { StepState } from "../protocol";
import {
  findViewCount,
  findViewTab,
  followVerification,
  listHoldLines,
  listPanelCards,
  listPanelWindows,
  listStepLines,
  listWaitingLines,
  NO_VERIFICATION,
  OUTPUT_TAIL_LINES,
  outputTail,
  PANEL_VIEWS,
  type PanelView,
  type StepStatus,
  stepPanelView,
  type Verification,
  wordRunTitle,
} from "./panels";

/** Steps named `Unit tests`, `Lint`, … in order, each of the `statuses` given. */
function report(...statuses: StepStatus[]): StepState[] {
  const names = ["Unit tests", "Lint", "Types", "Docs", "Build", "Size", "Bench"];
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
    report("pending", "running", "passed", "failed", "cancelled", "skipped", "reused"),
    5_000,
  );

  expect(shown(steps, 5_000)).toEqual([
    "pending Unit tests",
    "running Lint · 0s",
    "passed Types",
    "failed Docs",
    "cancelled Build",
    "skipped Size",
    "reused Bench",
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

test("Work lists the task list, steps, agents and usage; Reviews the task list; Checks the steps and holds", () => {
  expect(listPanelCards("work")).toEqual(["pipeline", "tasks", "steps", "agents", "usage"]);
  expect(listPanelCards("reviews")).toEqual(["tasks"]);
  expect(listPanelCards("checks")).toEqual(["steps", "holds"]);
});

test("each tab shows the sidebar's windows among its cards, and the task list's tab, if any", () => {
  expect(listPanelWindows("work")).toEqual(["tasks", "steps", "agents"]);
  expect(listPanelWindows("reviews")).toEqual(["tasks"]);
  expect(listPanelWindows("checks")).toEqual(["steps"]);
  expect(["work", "reviews", "checks"].map((view) => findViewTab(view as PanelView))).toEqual([
    "work",
    "reviews",
    null,
  ]);
});

test.each<[PanelView, number | null]>([
  ["work", 3],
  ["reviews", 2],
  ["checks", null],
])("the %s tab's button shows the count %s", (view, count) => {
  expect(findViewCount(view, { work: 3, reviews: 2 })).toBe(count);
});

test("the panel header's tabs are Work, Reviews and Checks, the arrow keys going round them", () => {
  expect(PANEL_VIEWS.map(({ label }) => label)).toEqual(["Work", "Reviews", "Checks"]);
  expect(stepPanelView("work", 1)).toBe("reviews");
  expect(stepPanelView("checks", 1)).toBe("work");
  expect(stepPanelView("work", -1)).toBe("checks");
});

test("each hold lists its set, reason, short commit and finding, if any", () => {
  const holds = [
    { set: "stress", reason: "Stress tests failed", commit: "1a2b3c4d5e" },
    { set: "review", reason: "Blocking finding", commit: "9f8e7d6c5b", finding: "Leaks a token" },
  ];

  expect(listHoldLines(holds)).toEqual([
    { set: "stress", reason: "Stress tests failed", commit: "1a2b3c4", finding: null },
    { set: "review", reason: "Blocking finding", commit: "9f8e7d6", finding: "Leaks a token" },
  ]);
});

test("the completed tasks waiting to merge list in landing order, others and unknown ids left out", () => {
  const tasks = [
    { id: "3", status: "completed" as const, task: { prompt: "Add login\nmore" } },
    { id: "5", status: "completed" as const, task: { prompt: "Fix the parser" } },
    { id: "6", status: "running" as const, task: { prompt: "Still coding" } },
    { id: "7", status: "verifying" as const, task: { prompt: "Being checked" } },
  ];

  expect(listWaitingLines(["5", "6", "3", "7", "9"], tasks)).toEqual([
    { id: "5", title: "Fix the parser" },
    { id: "3", title: "Add login" },
  ]);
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
