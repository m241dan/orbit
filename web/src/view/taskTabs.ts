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

export type TaskTab = "work" | "reviews";

export const TAB_HEADS: Readonly<Record<TaskTab, string>> = {
  work: "Work",
  reviews: "Reviews",
};

export function findTaskTab(state: TaskState): TaskTab {
  return state.queued_as === "review" ? "reviews" : "work";
}

export function filterTab(tasks: readonly TaskState[], tab: TaskTab): readonly TaskState[] {
  return tasks.filter((state) => findTaskTab(state) === tab);
}

export function countTabTasks(tasks: readonly TaskState[]): Readonly<Record<TaskTab, number>> {
  return {
    work: filterTab(tasks, "work").length,
    reviews: countReviewGroups(filterTab(tasks, "reviews")),
  };
}

export function listRows(tasks: readonly TaskState[], context: RowContext): ListedRow[] {
  const rows = buildTaskRows(tasks, context);
  return tasks.map((task, index) => ({
    task,
    row: rows[index] as TaskRow,
    lane: findRoleLane(task, context.agents),
  }));
}

export function listWorkRows(rows: readonly ListedRow[]): TaskRow[] {
  return fitFixIndents(filterTabRows(rows, "work")).map(({ row }) => row);
}

export function listReviewRows(rows: readonly ListedRow[]): TaskRow[] {
  return listGroupedReviews(
    rows,
    rows.map(({ task }) => task),
  ).flatMap((group) => group.rows);
}

export function listGroupedReviews(
  rows: readonly ListedRow[],
  tasks: readonly TaskState[],
): ReviewGroup[] {
  return listReviewGroups(filterTabRows(rows, "reviews"), tasks);
}

function listNoGroups(): null {
  return null;
}

export type TabSub = "following" | "review";

export interface TabDescription {
  readonly newTask: "row" | "none";
  readonly listRows: (rows: readonly ListedRow[]) => TaskRow[];
  readonly listGroups: (
    rows: readonly ListedRow[],
    tasks: readonly TaskState[],
  ) => ReviewGroup[] | null;
  readonly sub: TabSub;
}

const TAB_DESCRIPTIONS: Readonly<Record<TaskTab, TabDescription>> = {
  work: { newTask: "row", listRows: listWorkRows, listGroups: listNoGroups, sub: "following" },
  reviews: {
    newTask: "none",
    listRows: listReviewRows,
    listGroups: listGroupedReviews,
    sub: "review",
  },
};

export function describeTab(tab: TaskTab): TabDescription {
  return TAB_DESCRIPTIONS[tab];
}

export function orderTabTasks(rows: readonly ListedRow[], tab: TaskTab): TaskState[] {
  const tasks = new Map(rows.map(({ task }) => [task.id, task]));
  return describeTab(tab)
    .listRows(rows)
    .map((row) => tasks.get(row.id) as TaskState);
}

function filterTabRows(rows: readonly ListedRow[], tab: TaskTab): ListedRow[] {
  return rows.filter(({ task }) => findTaskTab(task) === tab);
}

export type PipelineStage = "Draft" | "Queued" | "Coding" | "Verifying" | "Held" | "Landed";

export type StageTone = "active" | "idle";

export interface StageCount {
  readonly label: PipelineStage;
  readonly count: number;
  readonly tone: StageTone;
}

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

const STATUS_STAGES: Readonly<Partial<Record<TaskStatus, PipelineStage>>> = {
  draft: "Draft",
  pending: "Queued",
  running: "Coding",
  verifying: "Verifying",
  completed: "Landed",
};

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
