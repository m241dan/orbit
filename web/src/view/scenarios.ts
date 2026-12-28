import {
  DRAFT_SCENARIO,
  FAILING_SCENARIO,
  isWaitingForApproval,
  MAX_ANSWER_CHARACTERS,
  nameScenario,
  PASSING_SCENARIO,
  RETIRED_SCENARIO,
} from "../link/scenarios";
import type { ScenarioChanged } from "../protocol";

export const SCENARIOS_TITLE = "Scenarios";
export const SCENARIO_ROWS_LABEL = "Scenario titles";
export const APPROVE_LABEL = "Approve";
export const APPROVE_ALL_LABEL = "Approve all";
export const ANSWER_LABEL = "Answer";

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
  readonly question: string | null;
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
    question: scenario.question ?? null,
  }));
}

export function listDraftIds(scenarios: readonly ScenarioChanged[]): number[] {
  return scenarios
    .filter((scenario) => isWaitingForApproval(scenario.approval, scenario.status))
    .map((scenario) => scenario.scenario_id);
}

function countQuestions(scenarios: readonly ScenarioChanged[]): number {
  return scenarios.filter((scenario) => isScenarioShown(scenario) && scenario.question != null)
    .length;
}

function wordQuestions(questions: number): string {
  return questions === 1 ? "1 question" : `${questions} questions`;
}

export function wordScenarioCount(scenarios: readonly ScenarioChanged[]): string | null {
  const drafts = listDraftIds(scenarios).length;
  const questions = countQuestions(scenarios);
  const parts = [
    ...(drafts === 0 ? [] : [`${drafts} to approve`]),
    ...(questions === 0 ? [] : [wordQuestions(questions)]),
  ];
  return parts.length === 0 ? null : parts.join(" · ");
}

export function wordAnswerLabel(id: number): string {
  return `Answer to ${nameScenario(id)}`;
}

export function canSendAnswer(text: string): boolean {
  return text.trim() !== "" && text.length <= MAX_ANSWER_CHARACTERS;
}

export function canApproveAll(drafts: readonly number[]): boolean {
  return drafts.length >= 2;
}
