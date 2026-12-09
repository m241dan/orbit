/**
 * The Reviews tab's groups: its rows by the origin of their tasks, how far each group has got, and
 * the words its head shows, until the review data arrives to group them by the commit reviewed.
 */

import type { TaskState } from "../protocol";
import type { ShownStatus } from "./status";
import type { TaskRow, TaskStatus } from "./tasks";
import type { ListedRow } from "./taskTabs";

/** The origin a review task that names none groups under. */
export const DEFAULT_REVIEW_ORIGIN = "review";

/** How far a group has got: some running, some failed, all done, or waiting. */
export type ReviewGroupState = "running" | "failed" | "done" | "pending";

/**
 * A group of the Reviews tab: its tasks' `origin`, its `rows` in the list's order, how many there
 * are, its `count`, how many of them run, `running`, and how far it has got, its `state`.
 */
export interface ReviewGroup {
  readonly origin: string;
  readonly rows: readonly TaskRow[];
  readonly count: number;
  readonly running: number;
  readonly state: ReviewGroupState;
}

/** The statuses a running task stands at. */
const RUNNING: ReadonlySet<TaskStatus> = new Set(["running", "verifying"]);

/** The statuses a task that failed stands at. */
const FAILED: ReadonlySet<TaskStatus> = new Set(["error", "gave_up"]);

/** The status each group state's icon shows. */
const GROUP_STATUSES: Readonly<Record<ReviewGroupState, ShownStatus>> = {
  running: "running",
  failed: "failed",
  done: "completed",
  pending: "pending",
};

/** The origin `task` groups under: its own, else the default. */
function findOrigin(task: TaskState): string {
  return task.origin ?? DEFAULT_REVIEW_ORIGIN;
}

/**
 * The origins of the tasks of `items`, by `taskOf`, each with those of `items` of it, in their
 * order; the origin whose newest task comes latest in `items` first.
 */
function splitByOrigin<T>(
  items: readonly T[],
  taskOf: (item: T) => TaskState,
): (readonly [string, T[]])[] {
  const origins = items.map((item) => findOrigin(taskOf(item)));
  return [...new Set(origins)]
    .toSorted((first, second) => origins.lastIndexOf(second) - origins.lastIndexOf(first))
    .map((origin) => [origin, items.filter((_item, index) => origins[index] === origin)] as const);
}

/**
 * The Reviews tab's `tasks` in the order its groups list them: by origin, the origin whose newest
 * task comes latest first, each origin's in their order.
 */
export function orderReviewTasks(tasks: readonly TaskState[]): TaskState[] {
  return splitByOrigin(tasks, (task) => task).flatMap(([, members]) => members);
}

/** How far a group of `rows` has got. */
function findGroupState(rows: readonly TaskRow[]): ReviewGroupState {
  if (rows.some((row) => RUNNING.has(row.status))) {
    return "running";
  }
  if (rows.some((row) => FAILED.has(row.status))) {
    return "failed";
  }
  return rows.every((row) => row.status === "completed") ? "done" : "pending";
}

/** The group of `listed`, all of one origin, a fix indented only under a task among them. */
function buildGroup(origin: string, listed: readonly ListedRow[]): ReviewGroup {
  const ids = new Set(listed.map(({ task }) => task.id));
  const rows = listed.map(({ task, row }) =>
    row.fix && !ids.has(task.fixes as string) ? { ...row, fix: false } : row,
  );
  return {
    origin,
    rows,
    count: rows.length,
    running: rows.filter((row) => RUNNING.has(row.status)).length,
    state: findGroupState(rows),
  };
}

/**
 * The groups of the Reviews tab's `rows`, by their task's origin, a task naming none grouping as
 * `review`, each group's rows in their order; the group whose newest task comes latest in the
 * list first.
 */
export function listReviewGroups(rows: readonly ListedRow[]): ReviewGroup[] {
  return splitByOrigin(rows, (listed) => listed.task).map(([origin, members]) =>
    buildGroup(origin, members),
  );
}

/** The head of `group`: its origin in words, `Fit review`, and its state muted beside it. */
export interface ReviewGroupHead {
  readonly title: string;
  readonly state: string;
}

/** The words of how far `group` has got: `2 of 6 running`, `done`, `failed` or `waiting`. */
function wordGroupState(group: ReviewGroup): string {
  switch (group.state) {
    case "running":
      return `${group.running} of ${group.count} running`;
    case "failed":
      return "failed";
    case "done":
      return "done";
    case "pending":
      return "waiting";
  }
}

/** The head of `group`: `super-fix-review` as `Super fix review`, and `2 of 6 running`. */
export function wordReviewGroup(group: ReviewGroup): ReviewGroupHead {
  const words = group.origin.replaceAll("-", " ");
  return {
    title: words.charAt(0).toUpperCase() + words.slice(1),
    state: wordGroupState(group),
  };
}

/** The status `group`'s icon shows, as far as it has got. */
export function findGroupStatus(group: ReviewGroup): ShownStatus {
  return GROUP_STATUSES[group.state];
}
