/**
 * The task list's tabs, Work and Reviews: which tasks each shows, by how orbit queued them, and
 * which of their rows indent as fixes under the task they fix, and how many stand at each stage of
 * Work's pipeline.
 */

import type { TaskState } from "../protocol";
import { listReviewGroups } from "./reviews";
import { buildTaskRows, findStatus, type RowContext, type TaskRow, type TaskStatus } from "./tasks";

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
  return listTabListed(rows, "work").map(({ row }) => row);
}

/**
 * The Reviews tab's rows of `rows`: those whose task orbit queued as a review, group by group as
 * `listReviewGroups` orders them, each group's in their order; a fix whose fixed task isn't in its
 * group at the top level.
 */
export function listReviewRows(rows: readonly ListedRow[]): TaskRow[] {
  return listReviewGroups(listTabListed(rows, "reviews")).flatMap((group) => group.rows);
}

/** The line under the task list card's head: the following or lane words, or the review line. */
export type TabSub = "following" | "review";

/**
 * What sets a tab of the task list apart: whether it ends with the `+ new task` row, `newTask`,
 * the rows it lists of the listed rows, `listRows`, and the line under its head, `sub`.
 */
export interface TabDescription {
  readonly newTask: "row" | "none";
  readonly listRows: (rows: readonly ListedRow[]) => TaskRow[];
  readonly sub: TabSub;
}

/** Each tab's description: Work adds tasks and says what it follows; Reviews has the review line. */
const TAB_DESCRIPTIONS: Readonly<Record<TaskTab, TabDescription>> = {
  work: { newTask: "row", listRows: listWorkRows, sub: "following" },
  reviews: { newTask: "none", listRows: listReviewRows, sub: "review" },
};

/** What sets `tab` apart from the task list's other tabs. */
export function describeTab(tab: TaskTab): TabDescription {
  return TAB_DESCRIPTIONS[tab];
}

/** Those of `rows` on `tab`, each with its task, a fix indented only under a task on it. */
export function listTabListed(rows: readonly ListedRow[], tab: TaskTab): ListedRow[] {
  const listed = rows.filter(({ task }) => findTaskTab(task) === tab);
  const ids = new Set(listed.map(({ task }) => task.id));
  return listed.map(({ task, row }) => ({
    task,
    row: row.fix && !ids.has(task.fixes as string) ? { ...row, fix: false } : row,
  }));
}

/** A stage of Work's pipeline, as its row labels it. */
export type PipelineStage = "Draft" | "Queued" | "Coding" | "Verifying" | "Held" | "Landed";

/**
 * A stage of the pipeline row: its `label`, how many tasks stand there, its `count`, and whether
 * it holds a task now, accented, which only Coding, Verifying and Held do.
 */
export interface StageCount {
  readonly label: PipelineStage;
  readonly count: number;
  readonly now: boolean;
}

/** The pipeline's stages in order, each with whether a task in it is there now. */
const PIPELINE_STAGES: readonly { readonly label: PipelineStage; readonly current: boolean }[] = [
  { label: "Draft", current: false },
  { label: "Queued", current: false },
  { label: "Coding", current: true },
  { label: "Verifying", current: true },
  { label: "Held", current: true },
  { label: "Landed", current: false },
];

/** The stage each status stands at, if any; Held comes from waiting to merge instead. */
const STATUS_STAGES: Readonly<Partial<Record<TaskStatus, PipelineStage>>> = {
  draft: "Draft",
  pending: "Queued",
  running: "Coding",
  verifying: "Verifying",
  completed: "Landed",
};

/**
 * Each stage of the pipeline row over Work's `tasks`, in order, with how many of them stand
 * there: those `waitingToMerge` as Held, the rest by status; a task that gave up, failed, stopped
 * or went unverified stands at none.
 */
export function countPipeline(
  tasks: readonly TaskState[],
  waitingToMerge: readonly string[],
): StageCount[] {
  const stages = tasks.map((task) =>
    waitingToMerge.includes(task.id) ? "Held" : STATUS_STAGES[findStatus(task)],
  );
  return PIPELINE_STAGES.map(({ label, current }) => {
    const count = stages.filter((stage) => stage === label).length;
    return { label, count, now: current && count > 0 };
  });
}
