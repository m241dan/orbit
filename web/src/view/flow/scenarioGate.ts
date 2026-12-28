import { DISPUTED_SCENARIO, FAILING_SCENARIO, PASSING_SCENARIO } from "../../link/scenarios";
import type { ScenarioChanged } from "../../protocol";
import { isScenarioShown } from "../scenarios";

export type ScenarioGate = "none" | "waiting" | "failing" | "passing";

const FAILING_STATUSES: ReadonlySet<string> = new Set([FAILING_SCENARIO, DISPUTED_SCENARIO]);

export function hasScenarios(scenarios: readonly ScenarioChanged[]): boolean {
  return scenarios.some(isScenarioShown);
}

export function listTaskScenarios(
  taskId: string,
  scenarios: readonly ScenarioChanged[],
): ScenarioChanged[] {
  return scenarios.filter(
    (scenario) => isScenarioShown(scenario) && scenario.needs.includes(taskId),
  );
}

export function findScenarioGate(
  taskId: string,
  scenarios: readonly ScenarioChanged[],
): ScenarioGate {
  const needing = listTaskScenarios(taskId, scenarios);
  if (needing.length === 0) {
    return "none";
  }
  if (needing.some((scenario) => FAILING_STATUSES.has(scenario.status))) {
    return "failing";
  }
  return needing.every((scenario) => scenario.status === PASSING_SCENARIO) ? "passing" : "waiting";
}
