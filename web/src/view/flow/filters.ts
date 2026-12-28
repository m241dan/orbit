import type { MergeHold, ScenarioChanged, TaskState } from "../../protocol";
import { buildReviewIndex, type ReviewIndex } from "../lensStrip";
import { ACTIVE_STATUSES, findStatus, listWaitingToMerge } from "../tasks";
import { findScenarioGate } from "./scenarioGate";

export type FlowFilter = "all" | "work" | "review" | "attention";

export type FlowTab = "orbital" | "metro" | "trace";

export const FLOW_FILTERS: readonly { readonly filter: FlowFilter; readonly label: string }[] = [
  { filter: "all", label: "All" },
  { filter: "work", label: "Work" },
  { filter: "review", label: "Review" },
  { filter: "attention", label: "Needs attention" },
];

export const FLOW_TABS: readonly {
  readonly tab: FlowTab;
  readonly label: string;
  readonly key: string;
}[] = [
  { tab: "orbital", label: "Orbital", key: "1" },
  { tab: "metro", label: "Metro", key: "2" },
  { tab: "trace", label: "Trace", key: "3" },
];

export interface FlowContext {
  readonly waitingToMerge: readonly string[];
  readonly mergeHolds: readonly MergeHold[];
  readonly heldAgents: readonly string[];
  readonly agentTasks: ReadonlyMap<string, string>;
  readonly scenarios: readonly ScenarioChanged[];
}

const ATTENTION_STATUSES: ReadonlySet<TaskState["status"]> = new Set([
  "error",
  "gave_up",
  "unverified",
  "draft",
]);

function isReviewShowing(review: TaskState): boolean {
  return ACTIVE_STATUSES.has(findStatus(review)) || (review.findings ?? []).length > 0;
}

function filterReviewed(tasks: readonly TaskState[], index: ReviewIndex): readonly TaskState[] {
  return tasks.filter((task) => (index.reviews.get(task.id) ?? []).some(isReviewShowing));
}

function listHeldTasks(tasks: readonly TaskState[], context: FlowContext): ReadonlySet<string> {
  const merging =
    context.mergeHolds.length > 0 ? listWaitingToMerge(tasks, context.waitingToMerge) : [];
  const calling = context.heldAgents.flatMap((agent) => {
    const task = context.agentTasks.get(agent);
    return task === undefined ? [] : [task];
  });
  return new Set([...merging, ...calling]);
}

function filterAttention(tasks: readonly TaskState[], context: FlowContext): readonly TaskState[] {
  const held = listHeldTasks(tasks, context);
  return tasks.filter(
    (task) =>
      ATTENTION_STATUSES.has(task.status) ||
      held.has(task.id) ||
      findScenarioGate(task.id, context.scenarios) === "failing",
  );
}

function filterFlowTasks(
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

export interface FlowTasks {
  readonly tasks: readonly TaskState[];
  readonly kept: readonly TaskState[];
  readonly index: ReviewIndex;
}

export function selectFlowTasks(
  tasks: readonly TaskState[],
  filter: FlowFilter,
  context: FlowContext,
  index: ReviewIndex = buildReviewIndex(tasks),
): FlowTasks {
  return { tasks, kept: filterFlowTasks(tasks, filter, context, index), index };
}
