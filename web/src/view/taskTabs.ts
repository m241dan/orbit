/**
 * The task list's tabs, Work and Reviews: which tasks each shows, by how orbit queued them, and
 * which of their rows indent as fixes under the task they fix, and how many stand at each stage of
 * Work's pipeline.
 */

import type { TaskState } from "../protocol";
import { countReviewGroups, listReviewGroups, type ReviewGroup } from "./reviews";
import {
  buildTaskRows,
  findRoleLane,
  findStatus,
  fitFixIndents,
  isWaitingToMerge,
  type ListedRow,
  type RowContext,
  type TaskRow,
  type TaskStatus,
} from "./tasks";

/** A tab of the right panel that shows the task list: Work, or Reviews. */
export type TaskTab = "work" | "reviews";

/** The task list card's visible head on each tab, its region named by `titleTaskList`. */
export const TAB_HEADS: Readonly<Record<TaskTab, string>> = {
  work: "Work",
  reviews: "Reviews",
};

/** The tab `state`'s task shows on: Reviews if orbit queued it as a review, else Work. */
export function findTaskTab(state: TaskState): TaskTab {
  return state.queued_as === "review" ? "reviews" : "work";
}

/** Those of `tasks` that show on `tab`, in their order. */
export function filterTab(tasks: readonly TaskState[], tab: TaskTab): readonly TaskState[] {
  return tasks.filter((state) => findTaskTab(state) === tab);
}

/** What each tab counts of `tasks`: the tasks Work shows, and the reviews Reviews groups. */
export function countTabTasks(tasks: readonly TaskState[]): Readonly<Record<TaskTab, number>> {
  return {
    work: filterTab(tasks, "work").length,
    reviews: countReviewGroups(filterTab(tasks, "reviews")),
  };
}

/** The rows of `tasks` each with its task, each row saying what `context` has of its task. */
export function listRows(tasks: readonly TaskState[], context: RowContext): ListedRow[] {
  const rows = buildTaskRows(tasks, context);
  return tasks.map((task, index) => ({
    task,
    row: rows[index] as TaskRow,
    lane: findRoleLane(task, context.agents),
  }));
}

/**
 * The Work tab's rows of `rows`: those whose task orbit queued as a task, or didn't say, as
 * older peers don't, in their order; a fix whose fixed task isn't among them at the top level.
 */
export function listWorkRows(rows: readonly ListedRow[]): TaskRow[] {
  return fitFixIndents(filterTabRows(rows, "work")).map(({ row }) => row);
}

/**
 * The Reviews tab's rows of `rows`: those whose task orbit queued as a review, group by group as
 * `listReviewGroups` orders them, each group's in their order; a fix whose fixed task isn't in its
 * group at the top level.
 */
export function listReviewRows(rows: readonly ListedRow[]): TaskRow[] {
  return listGroupedReviews(
    rows,
    rows.map(({ task }) => task),
  ).flatMap((group) => group.rows);
}

/**
 * The groups of the Reviews tab's rows of `rows`, by the tasks they reviewed or their task's
 * origin, as `listReviewGroups` orders them, a fix indented only under a task in its group, the
 * commits they reviewed found among `tasks`, the session's.
 */
export function listGroupedReviews(
  rows: readonly ListedRow[],
  tasks: readonly TaskState[],
): ReviewGroup[] {
  return listReviewGroups(filterTabRows(rows, "reviews"), tasks);
}

/** No groups: the rows of a tab that draws them ungrouped. */
function listNoGroups(): null {
  return null;
}

/** The line under the task list card's head: the following or lane words, or the review line. */
export type TabSub = "following" | "review";

/**
 * What sets a tab of the task list apart: whether it ends with the `New task` row, `newTask`,
 * the rows it lists of the listed rows, in the order it draws them, `listRows`, the groups it
 * draws them in, `null` if it draws them ungrouped, `listGroups`, given the session's tasks too, and the line under its head,
 * `sub`.
 */
export interface TabDescription {
  readonly newTask: "row" | "none";
  readonly listRows: (rows: readonly ListedRow[]) => TaskRow[];
  readonly listGroups: (
    rows: readonly ListedRow[],
    tasks: readonly TaskState[],
  ) => ReviewGroup[] | null;
  readonly sub: TabSub;
}

/**
 * Each tab's description: Work adds tasks, draws its rows ungrouped and says what it follows;
 * Reviews groups its rows by the tasks they reviewed, else by origin, and has the review line.
 */
const TAB_DESCRIPTIONS: Readonly<Record<TaskTab, TabDescription>> = {
  work: { newTask: "row", listRows: listWorkRows, listGroups: listNoGroups, sub: "following" },
  reviews: {
    newTask: "none",
    listRows: listReviewRows,
    listGroups: listGroupedReviews,
    sub: "review",
  },
};

/** What sets `tab` apart from the task list's other tabs. */
export function describeTab(tab: TaskTab): TabDescription {
  return TAB_DESCRIPTIONS[tab];
}

/**
 * The tasks of `rows` on `tab`, in the order it draws their rows, group by group where it groups
 * them, which its keys move through.
 */
export function orderTabTasks(rows: readonly ListedRow[], tab: TaskTab): TaskState[] {
  const tasks = new Map(rows.map(({ task }) => [task.id, task]));
  return describeTab(tab)
    .listRows(rows)
    .map((row) => tasks.get(row.id) as TaskState);
}

/** Those of `rows` on `tab`, each with its task, in their order. */
function filterTabRows(rows: readonly ListedRow[], tab: TaskTab): ListedRow[] {
  return rows.filter(({ task }) => findTaskTab(task) === tab);
}

/** A stage of Work's pipeline, as its row labels it. */
export type PipelineStage = "Draft" | "Queued" | "Coding" | "Verifying" | "Held" | "Landed";

/**
 * How a stage of the pipeline row is drawn: `active`, accented, while a task is in a current
 * stage, else `idle`.
 */
export type StageTone = "active" | "idle";

/**
 * A stage of the pipeline row: its `label`, how many tasks stand there, its `count`, and its
 * `tone`, `active` only for Coding, Verifying and Held while they hold a task.
 */
export interface StageCount {
  readonly label: PipelineStage;
  readonly count: number;
  readonly tone: StageTone;
}

/**
 * The pipeline's stages in order, each of a `kind`: `current` where a task is being worked on or
 * held now, else `settled`.
 */
const PIPELINE_STAGES: readonly {
  readonly label: PipelineStage;
  readonly kind: "current" | "settled";
}[] = [
  { label: "Draft", kind: "settled" },
  { label: "Queued", kind: "settled" },
  { label: "Coding", kind: "current" },
  { label: "Verifying", kind: "current" },
  { label: "Held", kind: "current" },
  { label: "Landed", kind: "settled" },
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
 * there: the completed ones `waitingToMerge` as Held, the rest by status; a task that gave up, failed, stopped
 * or went unverified stands at none.
 */
export function countPipeline(
  tasks: readonly TaskState[],
  waitingToMerge: readonly string[],
): StageCount[] {
  const stages = tasks.map((task) =>
    isWaitingToMerge(task, waitingToMerge) ? "Held" : STATUS_STAGES[findStatus(task)],
  );
  return PIPELINE_STAGES.map(({ label, kind }) => {
    const count = stages.filter((stage) => stage === label).length;
    return { label, count, tone: kind === "current" && count > 0 ? "active" : "idle" };
  });
}
