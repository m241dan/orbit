/** The Flow view's filters and the order its tabs step through. */

import type { TaskState } from "../../protocol";
import { buildReviewIndex } from "../lensStrip";
import type { TaskStatus } from "../tasks";
import { type FlowContext, type FlowFilter, filterFlowTasks, selectFlowTasks } from "./filters";

const NOTHING_HELD: FlowContext = {
  waitingToMerge: [],
  mergeHolds: [],
  heldAgents: [],
  agentTasks: new Map(),
};

const HOLD = { commit: "abc123", reason: "checks failed", set: "slow" };

/** Task `id` at `status`, with `extra` fields. */
function task(id: string, status: TaskStatus, extra: Partial<TaskState> = {}): TaskState {
  return { id, status, task: { prompt: `Task ${id}` }, ...extra };
}

/** A lens review task `id` of the task `reviewed`, at `status`, with `extra` fields. */
function review(
  id: string,
  reviewed: string,
  status: TaskStatus,
  extra: Partial<TaskState> = {},
): TaskState {
  return task(id, status, {
    queued_as: "review",
    reviewed: [reviewed],
    task: { prompt: "Review", role: "bugs-reviewer" },
    ...extra,
  });
}

/** The ids of those of `tasks` that `filter` keeps under `context`. */
function listKept(
  tasks: readonly TaskState[],
  filter: FlowFilter,
  context: FlowContext = NOTHING_HELD,
): string[] {
  return filterFlowTasks(tasks, filter, context, buildReviewIndex(tasks)).map((each) => each.id);
}

const FINDING = { id: "f1", lens: "bugs", title: "Off by one" };

test.each<[string, TaskState[], FlowFilter, FlowContext, string[]]>([
  [
    "All keeps every task, landed or not",
    [task("1", "completed"), task("2", "running"), task("3", "draft")],
    "all",
    NOTHING_HELD,
    ["1", "2", "3"],
  ],
  [
    "Work drops landed tasks",
    [task("1", "completed"), task("2", "running"), task("3", "error")],
    "work",
    NOTHING_HELD,
    ["2", "3"],
  ],
  [
    "Review keeps a task whose lens runs",
    [task("1", "completed"), review("2", "1", "running")],
    "review",
    NOTHING_HELD,
    ["1"],
  ],
  [
    "Review keeps a task whose review reported findings",
    [task("1", "completed"), review("2", "1", "completed", { findings: [FINDING] })],
    "review",
    NOTHING_HELD,
    ["1"],
  ],
  [
    "Review drops a task never reviewed, and one whose review ended clean",
    [task("1", "completed"), task("3", "completed"), review("2", "3", "completed")],
    "review",
    NOTHING_HELD,
    [],
  ],
  [
    "Needs attention keeps error, gave_up, unverified and a draft",
    [
      task("1", "error"),
      task("2", "gave_up"),
      task("3", "unverified"),
      task("4", "draft"),
      task("5", "running"),
    ],
    "attention",
    NOTHING_HELD,
    ["1", "2", "3", "4"],
  ],
  [
    "Needs attention keeps a task waiting to merge under a hold",
    [task("1", "completed"), task("2", "running")],
    "attention",
    { ...NOTHING_HELD, waitingToMerge: ["1"], mergeHolds: [HOLD] },
    ["1"],
  ],
  [
    "Needs attention drops a verifying or running task listed waiting to merge under a hold",
    [task("1", "verifying"), task("2", "running"), task("3", "completed")],
    "attention",
    { ...NOTHING_HELD, waitingToMerge: ["1", "2", "3"], mergeHolds: [HOLD] },
    ["3"],
  ],
  [
    "Needs attention drops a task waiting to merge while nothing holds merges",
    [task("1", "completed")],
    "attention",
    { ...NOTHING_HELD, waitingToMerge: ["1"] },
    [],
  ],
  [
    "Needs attention keeps a task whose agent has a held approval",
    [task("1", "running"), task("2", "running")],
    "attention",
    { ...NOTHING_HELD, heldAgents: ["a2", "gone"], agentTasks: new Map([["a2", "2"]]) },
    ["2"],
  ],
  [
    "Needs attention drops a running task with nothing held",
    [task("1", "running")],
    "attention",
    { ...NOTHING_HELD, agentTasks: new Map([["a1", "1"]]) },
    [],
  ],
])("%s", (_name, tasks, filter, context, expected) => {
  expect(listKept(tasks, filter, context)).toEqual(expected);
});

test("Flow's tasks keep the review index passed in, and build the session's without one", () => {
  const tasks = [task("1", "completed"), review("2", "1", "running"), task("3", "running")];
  const index = buildReviewIndex(tasks);
  const passed = selectFlowTasks(tasks, "review", NOTHING_HELD, index);
  const built = selectFlowTasks(tasks, "review", NOTHING_HELD);

  expect(passed.index).toBe(index);
  expect(built.index).toEqual(index);
  expect(passed.kept.map((each) => each.id)).toEqual(["1"]);
  expect(built.kept).toEqual(passed.kept);
  expect(built.tasks).toBe(tasks);
});
