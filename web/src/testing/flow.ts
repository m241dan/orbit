import type { TaskState } from "../protocol";
import type { FlowContext } from "../view/flow/filters";
import type { TaskStatus } from "../view/tasks";

export const NOTHING_HELD: FlowContext = {
  waitingToMerge: [],
  mergeHolds: [],
  heldAgents: [],
  agentTasks: new Map(),
};

export function review(
  id: string,
  reviewed: string,
  role: string,
  status: TaskStatus,
  extra: Partial<TaskState> = {},
): TaskState {
  return {
    id,
    status,
    queued_as: "review",
    reviewed: [reviewed],
    task: { prompt: "Review", role },
    ...extra,
  };
}

export function makeProver(
  id: string,
  reviewed: string,
  status: TaskStatus,
  extra: Partial<TaskState> = {},
): TaskState {
  return review(id, reviewed, "prover", status, { origin: "prove", ...extra });
}
