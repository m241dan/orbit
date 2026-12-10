/**
 * The Flow view's tabs and filters, All, Work, Review and Needs attention: which of the session's
 * tasks each filter keeps, and what Needs attention reads beyond them.
 */

import type { MergeHold, TaskState } from "../../protocol";
import { buildReviewIndex, type ReviewIndex } from "../lensStrip";
import { findStatus, listWaitingToMerge, RUNNING_STATUSES } from "../tasks";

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

/** Whether the review task `review` runs, or reported findings. */
function isReviewShowing(review: TaskState): boolean {
  return RUNNING_STATUSES.has(findStatus(review)) || (review.findings ?? []).length > 0;
}

/** Those of `tasks` whose review runs or reported findings, as their review `index` has it. */
function filterReviewed(tasks: readonly TaskState[], index: ReviewIndex): readonly TaskState[] {
  return tasks.filter((task) => (index.reviews.get(task.id) ?? []).some(isReviewShowing));
}

/**
 * The ids of those of `tasks` that `context` says wait on the user: the completed ones waiting
 * to merge while merges are held, and those whose agent has a call held.
 */
function listHeldTasks(tasks: readonly TaskState[], context: FlowContext): ReadonlySet<string> {
  const merging =
    context.mergeHolds.length > 0 ? listWaitingToMerge(tasks, context.waitingToMerge) : [];
  const calling = context.heldAgents.flatMap((agent) => {
    const task = context.agentTasks.get(agent);
    return task === undefined ? [] : [task];
  });
  return new Set([...merging, ...calling]);
}

/** Those of `tasks` that need attention, as `context` has it: see `filterFlowTasks`. */
function filterAttention(tasks: readonly TaskState[], context: FlowContext): readonly TaskState[] {
  const held = listHeldTasks(tasks, context);
  return tasks.filter((task) => ATTENTION_STATUSES.has(task.status) || held.has(task.id));
}

/**
 * Those of `tasks` that `filter` keeps, in their order: All keeps them all; Work those not yet
 * landed; Review those whose review runs or reported findings; Needs attention those that
 * failed, gave up, went unverified or wait to be accepted as drafts, those completed and waiting to merge
 * while merges are held, and those whose agent has a call held for approval, as `context` says.
 * Review reads the reviews from `index`, the session's review index.
 */
export function filterFlowTasks(
  tasks: readonly TaskState[],
  filter: FlowFilter,
  context: FlowContext,
  index: ReviewIndex,
): readonly TaskState[] {
  switch (filter) {
    case "all":
      return tasks;
    case "work":
      return tasks.filter((task) => task.status !== "completed");
    case "review":
      return filterReviewed(tasks, index);
    case "attention":
      return filterAttention(tasks, context);
  }
}

/**
 * What every Flow tab builds from: the session's `tasks`, those Flow's filter keeps of them,
 * `kept`, in task order, and the session's review `index`, built once for them all.
 */
export interface FlowTasks {
  readonly tasks: readonly TaskState[];
  readonly kept: readonly TaskState[];
  readonly index: ReviewIndex;
}

/**
 * The Flow tasks of `tasks`, the session's: those `filter` keeps under `context`, read through
 * `index`, the session's review index, built here unless it's passed in.
 */
export function selectFlowTasks(
  tasks: readonly TaskState[],
  filter: FlowFilter,
  context: FlowContext,
  index: ReviewIndex = buildReviewIndex(tasks),
): FlowTasks {
  return { tasks, kept: filterFlowTasks(tasks, filter, context, index), index };
}
