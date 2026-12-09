/**
 * The Flow view's filters, All, Work, Review and Needs attention: which of the session's tasks
 * each keeps, and the order `j`/`k` step through on the Flow tabs that list them.
 */

import type { MergeHold, TaskState } from "../../protocol";
import { buildReviewIndex } from "../lensStrip";

/** A filter chip of Flow's tool row. */
export type FlowFilter = "all" | "work" | "review" | "attention";

/** A tab of the Flow view: Orbital, Metro or Trace. */
export type FlowTab = "orbital" | "metro" | "trace";

/** The filter chips in the tool row's order, each with its label. */
export const FLOW_FILTERS: readonly { readonly filter: FlowFilter; readonly label: string }[] = [
  { filter: "all", label: "All" },
  { filter: "work", label: "Work" },
  { filter: "review", label: "Review" },
  { filter: "attention", label: "Needs attention" },
];

/** The tabs in the tool row's order, each with its label and the key picking it. */
export const FLOW_TABS: readonly {
  readonly tab: FlowTab;
  readonly label: string;
  readonly key: string;
}[] = [
  { tab: "orbital", label: "Orbital", key: "1" },
  { tab: "metro", label: "Metro", key: "2" },
  { tab: "trace", label: "Trace", key: "3" },
];

/**
 * What Needs attention reads beyond the tasks: the ids of the tasks `waitingToMerge`, the
 * `mergeHolds` holding merges, the agents with a call held for approval, `heldAgents`, and the
 * task each running agent works on, `agentTasks`.
 */
export interface FlowContext {
  readonly waitingToMerge: readonly string[];
  readonly mergeHolds: readonly MergeHold[];
  readonly heldAgents: readonly string[];
  readonly agentTasks: ReadonlyMap<string, string>;
}

/** The statuses that need the user's attention by themselves: failed, gave up, unverified, draft. */
const ATTENTION_STATUSES: ReadonlySet<TaskState["status"]> = new Set([
  "error",
  "gave_up",
  "unverified",
  "draft",
]);

/** The statuses at which a review task runs. */
const RUNNING_STATUSES: ReadonlySet<TaskState["status"]> = new Set(["running", "verifying"]);

/** Whether the review task `review` runs, or reported findings. */
function isReviewShowing(review: TaskState): boolean {
  return RUNNING_STATUSES.has(review.status) || (review.findings ?? []).length > 0;
}

/** Those of `tasks` whose review runs or reported findings. */
function filterReviewed(tasks: readonly TaskState[]): readonly TaskState[] {
  const { reviews } = buildReviewIndex(tasks);
  return tasks.filter((task) => (reviews.get(task.id) ?? []).some(isReviewShowing));
}

/** The ids of the tasks `context` says wait on the user: held merges and held agents' calls. */
function listHeldTasks(context: FlowContext): ReadonlySet<string> {
  const merging = context.mergeHolds.length > 0 ? context.waitingToMerge : [];
  const calling = context.heldAgents.flatMap((agent) => {
    const task = context.agentTasks.get(agent);
    return task === undefined ? [] : [task];
  });
  return new Set([...merging, ...calling]);
}

/** Those of `tasks` that need attention, as `context` has it: see `filterFlowTasks`. */
function filterAttention(tasks: readonly TaskState[], context: FlowContext): readonly TaskState[] {
  const held = listHeldTasks(context);
  return tasks.filter((task) => ATTENTION_STATUSES.has(task.status) || held.has(task.id));
}

/**
 * Those of `tasks` that `filter` keeps, in their order: All keeps them all; Work those not yet
 * landed; Review those whose review runs or reported findings; Needs attention those that
 * failed, gave up, went unverified or wait to be accepted as drafts, those waiting to merge
 * while merges are held, and those whose agent has a call held for approval, as `context` says.
 */
export function filterFlowTasks(
  tasks: readonly TaskState[],
  filter: FlowFilter,
  context: FlowContext,
): readonly TaskState[] {
  switch (filter) {
    case "all":
      return tasks;
    case "work":
      return tasks.filter((task) => task.status !== "completed");
    case "review":
      return filterReviewed(tasks);
    case "attention":
      return filterAttention(tasks, context);
  }
}

/** A tab that draws the tasks its filter keeps as a plain list, until it draws its own. */
export type ListedFlowTab = Exclude<FlowTab, "metro" | "trace">;

/** The ids of `tasks` in their order, which a tab steps through until it draws its own. */
function listTaskOrder(tasks: readonly TaskState[]): string[] {
  return tasks.map((task) => task.id);
}

/** The order of each listing tab's items, of the tasks its filter keeps. */
const TAB_ORDERS: Readonly<Record<ListedFlowTab, (tasks: readonly TaskState[]) => string[]>> = {
  orbital: listTaskOrder,
};

/**
 * The ids of the items the listing `tab` shows of the `tasks` its filter keeps, in the order
 * `j`/`k` step; Metro's and Trace's are their drawings' `items`.
 */
export function orderFlowItems(tab: ListedFlowTab, tasks: readonly TaskState[]): string[] {
  return TAB_ORDERS[tab](tasks);
}
