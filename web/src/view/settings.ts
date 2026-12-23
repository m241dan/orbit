import type { PlannerDepthChanged, Settings } from "../protocol";
import {
  DEFAULT_MODEL_LABEL,
  EFFORT_OPTIONS,
  EFFORT_TITLE,
  LEVEL_DESCRIPTIONS,
  LEVEL_OPTIONS,
  labelEffort,
  listModelOptions,
  MODEL_TITLE,
  readSettings,
  type TaskSettings,
  TOOL_ACCESS_TITLE,
} from "./taskEditor";

export const DEPTH_TITLE = "Depth";
export const DEFAULT_DEPTH_LABEL = "default";
export const WEB_LABEL = " + web";
export const SETTINGS_HINT = "j/k move · enter pick · esc cancel";

export type PlannerDepth = PlannerDepthChanged["in_effect"];

export const DEFAULT_PLANNER_DEPTH: PlannerDepth = "behaviour";

/** A record, not a list, so a depth the protocol adds can't be missed here. */
const PROTOCOL_DEPTHS: Readonly<Record<PlannerDepth, null>> = {
  technical: null,
  behaviour: null,
  product: null,
  auto: null,
  autonomous: null,
};

/** `autonomous` is for orbit's own headless runs. */
const UNOFFERED_DEPTHS: ReadonlySet<PlannerDepth> = new Set(["autonomous"]);

export const DEPTH_OPTIONS: readonly (PlannerDepth | null)[] = [
  null,
  ...(Object.keys(PROTOCOL_DEPTHS) as PlannerDepth[]).filter(
    (depth) => !UNOFFERED_DEPTHS.has(depth),
  ),
];

export interface ReportedDepth {
  readonly picked: PlannerDepth | null;
  readonly inEffect: PlannerDepth;
  readonly default: PlannerDepth;
}

export const NO_DEPTH: ReportedDepth = {
  picked: null,
  inEffect: DEFAULT_PLANNER_DEPTH,
  default: DEFAULT_PLANNER_DEPTH,
};

export function readDepth(
  picked: PlannerDepth | null = null,
  inEffect: PlannerDepth = DEFAULT_PLANNER_DEPTH,
  fallback: PlannerDepth = DEFAULT_PLANNER_DEPTH,
): ReportedDepth {
  return { picked, inEffect, default: fallback };
}

export type PickerKind = "model" | "level" | "effort" | "depth";

export interface LinePart {
  readonly picker: PickerKind;
  readonly label: string;
  readonly value: string;
}

export const PICKER_NAMES: Readonly<Record<PickerKind, string>> = {
  model: MODEL_TITLE,
  level: "New tasks' tools",
  effort: EFFORT_TITLE,
  depth: DEPTH_TITLE,
};

export const PICKER_KEYS_BY_KIND: Readonly<Record<PickerKind, string>> = {
  model: "ctrl+o",
  level: "ctrl+l",
  effort: "ctrl+y",
  depth: "ctrl+e",
};

export function labelTools(settings: TaskSettings): string {
  return `${settings.workspace_level}${settings.web ? WEB_LABEL : ""}`;
}

export function describeSettings(settings: Settings, depth: PlannerDepth | null): LinePart[] {
  const read = readSettings(settings);
  const effort: LinePart[] =
    read.effort === null ? [] : [{ picker: "effort", label: "effort", value: read.effort }];
  const shown: LinePart[] =
    depth === null ? [] : [{ picker: "depth", label: "depth", value: depth }];
  return [
    { picker: "model", label: "model", value: read.model ?? DEFAULT_MODEL_LABEL },
    ...effort,
    ...shown,
    { picker: "level", label: "new tasks", value: labelTools(read) },
  ];
}

export interface MenuOption {
  readonly label: string;
  readonly id: string | null;
}

export interface Menu {
  readonly title: string;
  readonly options: readonly MenuOption[];
  readonly current: number | null;
}

export interface Offer {
  readonly settings: Settings;
  readonly choices: readonly string[];
  readonly ids: Readonly<Record<string, string>>;
  readonly depth: ReportedDepth;
}

function findIndex<Value>(options: readonly Value[], value: Value): number | null {
  const index = options.indexOf(value);
  return index === -1 ? null : index;
}

function listModels(choices: readonly string[]): (string | null)[] {
  return [null, ...choices];
}

function labelDepths(depth: ReportedDepth): string[] {
  const given = depth.picked === null ? depth.inEffect : depth.default;
  return DEPTH_OPTIONS.map((option) => option ?? `${DEFAULT_DEPTH_LABEL} (${given})`);
}

const MENUS: Readonly<Record<PickerKind, (offer: Offer) => Menu>> = {
  model: ({ settings, choices, ids }) => ({
    title: MODEL_TITLE,
    options: listModelOptions(choices, ids, null).map(({ label, id }) => ({ label, id })),
    current: findIndex(listModels(choices), readSettings(settings).model),
  }),
  level: ({ settings }) => ({
    title: TOOL_ACCESS_TITLE,
    options: LEVEL_OPTIONS.map((level) => ({ label: LEVEL_DESCRIPTIONS[level], id: null })),
    current: findIndex(LEVEL_OPTIONS, readSettings(settings).workspace_level),
  }),
  effort: ({ settings }) => ({
    title: EFFORT_TITLE,
    options: EFFORT_OPTIONS.map((effort) => ({ label: labelEffort(effort), id: null })),
    current: findIndex(EFFORT_OPTIONS, readSettings(settings).effort),
  }),
  depth: ({ depth }) => ({
    title: DEPTH_TITLE,
    options: labelDepths(depth).map((label) => ({ label, id: null })),
    current: findIndex(DEPTH_OPTIONS, depth.picked),
  }),
};

export function listMenu(picker: PickerKind, offer: Offer): Menu {
  return MENUS[picker](offer);
}

export type SettingKind = Exclude<PickerKind, "depth">;

const PICKS: Readonly<
  Record<
    SettingKind,
    (settings: TaskSettings, choices: readonly string[], index: number) => TaskSettings
  >
> = {
  model: (settings, choices, index) => ({ ...settings, model: listModels(choices)[index] ?? null }),
  level: (settings, _choices, index) => ({
    ...settings,
    workspace_level: LEVEL_OPTIONS[index] ?? settings.workspace_level,
  }),
  effort: (settings, _choices, index) => ({ ...settings, effort: EFFORT_OPTIONS[index] ?? null }),
};

export function pickSetting(
  picker: SettingKind,
  settings: Settings,
  choices: readonly string[],
  index: number,
): TaskSettings {
  return PICKS[picker](readSettings(settings), choices, index);
}

export function pickDepth(index: number): PlannerDepth | null {
  return DEPTH_OPTIONS[index] ?? null;
}
