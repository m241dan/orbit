import type { ScenarioChanged, TaskState } from "../protocol";
import type { FlowContext } from "../view/flow/filters";
import { NO_SCENARIOS } from "../view/flow/scenarioGate";
import type { TaskStatus } from "../view/tasks";

export const NOTHING_HELD: FlowContext = {
  waitingToMerge: [],
  mergeHolds: [],
  heldAgents: [],
  agentTasks: new Map(),
  scenarios: NO_SCENARIOS,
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

export function makeScenario(
  id: number,
  status: string,
  needs: readonly string[],
  extra: Partial<ScenarioChanged> = {},
): ScenarioChanged {
  return {
    type: "scenario_changed",
    scenario_id: id,
    title: `Scenario ${id}`,
    sentence: `Scenario ${id} holds`,
    author: "planner",
    approval: "approved",
    status,
    needs: [...needs],
    ...extra,
  };
}
