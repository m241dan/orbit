import { DISPUTED_SCENARIO, FAILING_SCENARIO, PASSING_SCENARIO } from "../../link/scenarios";
import type { ScenarioChanged } from "../../protocol";
import { groupByKey } from "../lensStrip";
import { isScenarioShown } from "../scenarios";

export type ScenarioGate = "none" | "waiting" | "failing" | "passing";

export interface TaskScenarios {
  readonly scenarios: readonly ScenarioChanged[];
  readonly gate: ScenarioGate;
}

export interface ScenarioIndex {
  readonly shown: boolean;
  readonly tasks: ReadonlyMap<string, TaskScenarios>;
}

export const NO_SCENARIOS: ScenarioIndex = { shown: false, tasks: new Map() };

const NO_TASK_SCENARIOS: TaskScenarios = { scenarios: [], gate: "none" };

const FAILING_STATUSES: ReadonlySet<string> = new Set([FAILING_SCENARIO, DISPUTED_SCENARIO]);

function findNeededGate(needing: readonly ScenarioChanged[]): ScenarioGate {
  if (needing.some((scenario) => FAILING_STATUSES.has(scenario.status))) {
    return "failing";
  }
  return needing.every((scenario) => scenario.status === PASSING_SCENARIO) ? "passing" : "waiting";
}

function listNeedPairs(scenario: ScenarioChanged): (readonly [string, ScenarioChanged])[] {
  return [...new Set(scenario.needs)].map((taskId) => [taskId, scenario] as const);
}

export function buildScenarioIndex(scenarios: readonly ScenarioChanged[]): ScenarioIndex {
  const shown = scenarios.filter(isScenarioShown);
  const needed = groupByKey(shown.flatMap(listNeedPairs));
  return {
    shown: shown.length > 0,
    tasks: new Map(
      [...needed].map(([taskId, needing]) => [
        taskId,
        { scenarios: needing, gate: findNeededGate(needing) },
      ]),
    ),
  };
}

export function findTaskScenarios(index: ScenarioIndex, taskId: string): TaskScenarios {
  return index.tasks.get(taskId) ?? NO_TASK_SCENARIOS;
}
