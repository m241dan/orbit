import {
  DRAFT_SCENARIO,
  FAILING_SCENARIO,
  isWaitingForApproval,
  nameScenario,
  PASSING_SCENARIO,
  RETIRED_SCENARIO,
} from "../link/scenarios";
import type { ScenarioChanged } from "../protocol";

export const SCENARIOS_TITLE = "Scenarios";
export const SCENARIO_ROWS_LABEL = "Scenario titles";
export const APPROVE_LABEL = "Approve";
export const APPROVE_ALL_LABEL = "Approve all";

export type ScenarioTone = "ok" | "error" | null;

const STATUS_TONES: Readonly<Record<string, ScenarioTone>> = {
  [PASSING_SCENARIO]: "ok",
  [FAILING_SCENARIO]: "error",
};

export interface ScenarioRow {
  readonly id: number;
  readonly label: string;
  readonly title: string;
  readonly tooltip: string;
  readonly state: string;
  readonly tone: ScenarioTone;
  readonly waitsForApproval: boolean;
}

export function putScenario(
  scenarios: readonly ScenarioChanged[],
  changed: ScenarioChanged,
): readonly ScenarioChanged[] {
  const known = scenarios.some((each) => each.scenario_id === changed.scenario_id);
  return known
    ? scenarios.map((each) => (each.scenario_id === changed.scenario_id ? changed : each))
    : [...scenarios, changed];
}

export function isScenarioShown(scenario: ScenarioChanged): boolean {
  return scenario.status !== RETIRED_SCENARIO;
}

function isDraft(scenario: ScenarioChanged): boolean {
  return scenario.approval === DRAFT_SCENARIO;
}

function wordScenarioState(scenario: ScenarioChanged): string {
  return isDraft(scenario) ? `${DRAFT_SCENARIO} · ${scenario.status}` : scenario.status;
}

export function listScenarioRows(scenarios: readonly ScenarioChanged[]): ScenarioRow[] {
  return scenarios.filter(isScenarioShown).map((scenario) => ({
    id: scenario.scenario_id,
    label: nameScenario(scenario.scenario_id),
    title: scenario.title,
    tooltip: `${scenario.title}\n${scenario.sentence}`,
    state: wordScenarioState(scenario),
    tone: STATUS_TONES[scenario.status] ?? null,
    waitsForApproval: isWaitingForApproval(scenario.approval, scenario.status),
  }));
}

export function listDraftIds(scenarios: readonly ScenarioChanged[]): number[] {
  return scenarios
    .filter((scenario) => isWaitingForApproval(scenario.approval, scenario.status))
    .map((scenario) => scenario.scenario_id);
}

export function wordScenarioCount(scenarios: readonly ScenarioChanged[]): string | null {
  const drafts = listDraftIds(scenarios).length;
  return drafts === 0 ? null : `${drafts} to approve`;
}

export function canApproveAll(drafts: readonly number[]): boolean {
  return drafts.length >= 2;
}
