/**
 * The task list's tabs, Work and Reviews: which tasks each shows, by how orbit queued them, and
 * which of their rows indent as fixes under the task they fix.
 */

import type { TaskState } from "../protocol";
import { buildTaskRows, type RowContext, type TaskRow } from "./tasks";

/** A tab of the right panel that shows the task list: Work, or Reviews. */
export type TaskTab = "work" | "reviews";

/** The task list card's visible head on each tab, its region named by `titleTaskList`. */
export const TAB_HEADS: Readonly<Record<TaskTab, string>> = {
  work: "Work",
  reviews: "Reviews",
};

/** A row of the task list with the `task` it's of. */
export interface ListedRow {
  readonly task: TaskState;
  readonly row: TaskRow;
}

/** The tab `state`'s task shows on: Reviews if orbit queued it as a review, else Work. */
export function findTaskTab(state: TaskState): TaskTab {
  return state.queued_as === "review" ? "reviews" : "work";
}

/** Those of `tasks` that show on `tab`, in their order. */
export function filterTab(tasks: readonly TaskState[], tab: TaskTab): readonly TaskState[] {
  return tasks.filter((state) => findTaskTab(state) === tab);
}

/** How many of `tasks` show on each tab. */
export function countTabTasks(tasks: readonly TaskState[]): Readonly<Record<TaskTab, number>> {
  return { work: filterTab(tasks, "work").length, reviews: filterTab(tasks, "reviews").length };
}

/** The rows of `tasks` each with its task, each row saying what `context` has of its task. */
export function listRows(tasks: readonly TaskState[], context: RowContext): ListedRow[] {
  const rows = buildTaskRows(tasks, context);
  return tasks.map((task, index) => ({ task, row: rows[index] as TaskRow }));
}

/**
 * The Work tab's rows of `rows`: those whose task orbit queued as a task, or didn't say, as
 * older peers don't, in their order; a fix whose fixed task isn't among them at the top level.
 */
export function listWorkRows(rows: readonly ListedRow[]): TaskRow[] {
  return listTabRows(rows, "work");
}

/**
 * The Reviews tab's rows of `rows`: those whose task orbit queued as a review, in their order; a
 * fix whose fixed task isn't among them at the top level.
 */
export function listReviewRows(rows: readonly ListedRow[]): TaskRow[] {
  return listTabRows(rows, "reviews");
}

/** The rows of `rows` on `tab`, a fix indented only under a task on it. */
function listTabRows(rows: readonly ListedRow[], tab: TaskTab): TaskRow[] {
  const listed = rows.filter(({ task }) => findTaskTab(task) === tab);
  const ids = new Set(listed.map(({ task }) => task.id));
  return listed.map(({ task, row }) =>
    row.fix && !ids.has(task.fixes as string) ? { ...row, fix: false } : row,
  );
}
