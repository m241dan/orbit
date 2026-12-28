import {
  APPROVED_SCENARIO,
  DISPUTED_SCENARIO,
  FAILING_SCENARIO,
  PASSING_SCENARIO,
  RETIRED_SCENARIO,
  WAITING_SCENARIO,
} from "../src/link/scenarios";
import type { ScenarioChanged } from "../src/protocol";

const LIVE = 300;
const RETIRED = 100;
const NEEDS = 4;

const LIVE_STATUSES: readonly string[] = [
  PASSING_SCENARIO,
  PASSING_SCENARIO,
  WAITING_SCENARIO,
  FAILING_SCENARIO,
  DISPUTED_SCENARIO,
];

function pickNeeds(taskIds: readonly string[], scenarioId: number): string[] {
  return Array.from(
    { length: NEEDS },
    (_, need) => taskIds[(scenarioId * 7 + need * 13) % taskIds.length] ?? "",
  );
}

function makeScenario(
  taskIds: readonly string[],
  scenarioId: number,
  status: string,
): ScenarioChanged {
  return {
    type: "scenario_changed",
    scenario_id: scenarioId,
    title: `Scenario ${scenarioId}`,
    sentence: `Given task work, scenario ${scenarioId} holds`,
    author: "planner",
    approval: APPROVED_SCENARIO,
    status,
    needs: pickNeeds(taskIds, scenarioId),
  };
}

export function makeScenarios(taskIds: readonly string[]): ScenarioChanged[] {
  const live = Array.from({ length: LIVE }, (_, index) =>
    makeScenario(
      taskIds,
      index + 1,
      LIVE_STATUSES[index % LIVE_STATUSES.length] ?? WAITING_SCENARIO,
    ),
  );
  const retired = Array.from({ length: RETIRED }, (_, index) =>
    makeScenario(taskIds, LIVE + index + 1, RETIRED_SCENARIO),
  );
  return [...live, ...retired];
}
