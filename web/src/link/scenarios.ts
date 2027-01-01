export const DRAFT_SCENARIO = "draft";
export const APPROVED_SCENARIO = "approved";

export const WAITING_SCENARIO = "waiting";
export const FAILING_SCENARIO = "failing";
export const PASSING_SCENARIO = "passing";
export const DISPUTED_SCENARIO = "disputed";
export const RETIRED_SCENARIO = "retired";

export const SCENARIO_PREFIX = "S";
export const MAX_ANSWER_CHARACTERS = 2000;
export const STUCK_RUNS = 3;

export function isWaitingForApproval(approval: string, status: string): boolean {
  return approval === DRAFT_SCENARIO && status !== RETIRED_SCENARIO;
}

export function nameScenario(scenarioId: number): string {
  return `${SCENARIO_PREFIX}${scenarioId}`;
}
