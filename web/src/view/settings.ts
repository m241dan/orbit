/**
 * The settings chips in the composer and the settings pickers' rules, ported from
 * `orbit.tui.view.settings`: what the chips say of the role the prompt talks to and the planner's
 * depth, what each picker offers and which option it opens on, and the settings or depth each
 * option picks.
 */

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
/** The word the depth picker shows for none picked, before the depth that gives. */
export const DEFAULT_DEPTH_LABEL = "default";
/** What follows a workspace level shown with web access. */
export const WEB_LABEL = " + web";
/** The hint under a settings picker's list. */
export const SETTINGS_HINT = "j/k move · enter pick · esc cancel";

/** A depth the planner asks at. */
export type PlannerDepth = PlannerDepthChanged["in_effect"];

/** The depth the planner asks at with none picked and none its role's, as an older peer reads. */
export const DEFAULT_PLANNER_DEPTH: PlannerDepth = "behaviour";

/** Every depth the protocol lists, in its order, so a depth it adds can't be missed here. */
const PROTOCOL_DEPTHS: Readonly<Record<PlannerDepth, null>> = {
  technical: null,
  behaviour: null,
  product: null,
  auto: null,
  autonomous: null,
};

/** The depths the depth picker leaves out: `autonomous` is for orbit's own headless runs. */
const UNOFFERED_DEPTHS: ReadonlySet<PlannerDepth> = new Set(["autonomous"]);

/** The depths the depth picker offers, none (the default) first. */
export const DEPTH_OPTIONS: readonly (PlannerDepth | null)[] = [
  null,
  ...(Object.keys(PROTOCOL_DEPTHS) as PlannerDepth[]).filter(
    (depth) => !UNOFFERED_DEPTHS.has(depth),
  ),
];

/**
 * The planner's depth as the control plane reports it: the session's `picked` depth, `null` for
 * the default, the depth `inEffect`, and the depth the `default` gives.
 */
export interface ReportedDepth {
  readonly picked: PlannerDepth | null;
  readonly inEffect: PlannerDepth;
  readonly default: PlannerDepth;
}

/** The planner's depth before any is reported: the default, giving `behaviour`. */
export const NO_DEPTH: ReportedDepth = {
  picked: null,
  inEffect: DEFAULT_PLANNER_DEPTH,
  default: DEFAULT_PLANNER_DEPTH,
};

/**
 * The depth `picked`, as the wire may leave it out, with the depth `inEffect` and the `default`'s,
 * each `behaviour` where an older peer leaves it out.
 */
export function readDepth(
  picked: PlannerDepth | null = null,
  inEffect: PlannerDepth = DEFAULT_PLANNER_DEPTH,
  fallback: PlannerDepth = DEFAULT_PLANNER_DEPTH,
): ReportedDepth {
  return { picked, inEffect, default: fallback };
}

/** A settings picker: the model's, the workspace level's, the effort's or the planner's depth's. */
export type PickerKind = "model" | "level" | "effort" | "depth";

/**
 * A chip of the settings line, its setting's `label` with the `value` in force, which a click
 * opens the picker `picker` from.
 */
export interface LinePart {
  readonly picker: PickerKind;
  readonly label: string;
  readonly value: string;
}

/** What each picker sets, as its chip's title names it, before its key. */
export const PICKER_NAMES: Readonly<Record<PickerKind, string>> = {
  model: MODEL_TITLE,
  level: "New tasks' tools",
  effort: EFFORT_TITLE,
  depth: DEPTH_TITLE,
};

/** The key opening each picker, as the TUI binds it. */
export const PICKER_KEYS_BY_KIND: Readonly<Record<PickerKind, string>> = {
  model: "ctrl+o",
  level: "ctrl+l",
  effort: "ctrl+y",
  depth: "ctrl+e",
};

/**
 * How the workspace level and web access of `settings` show: the level, followed by ` + web`
 * with web access, as in `read + web`.
 */
export function labelTools(settings: TaskSettings): string {
  return `${settings.workspace_level}${settings.web ? WEB_LABEL : ""}`;
}

/**
 * The settings line's chips in the composer, of a conversational role with `settings`: its model,
 * its effort only when it has one, the planner's `depth` in effect, if given, and new tasks'
 * tools, as `model default`, `effort high`, `depth behaviour` and `new tasks read + web` say them.
 */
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

/** An option of a settings picker: its `label`, and the id it resolves to, muted beside it. */
export interface MenuOption {
  readonly label: string;
  readonly id: string | null;
}

/** A settings picker's `title`, its `options`, and the index of the one in force, if offered. */
export interface Menu {
  readonly title: string;
  readonly options: readonly MenuOption[];
  readonly current: number | null;
}

/** What the pickers offer and open on: a role's `settings`, the model choices, and the depth. */
export interface Offer {
  readonly settings: Settings;
  readonly choices: readonly string[];
  readonly ids: Readonly<Record<string, string>>;
  readonly depth: ReportedDepth;
}

/** The index of `value` among `options`; none when they don't offer it. */
function findIndex<Value>(options: readonly Value[], value: Value): number | null {
  const index = options.indexOf(value);
  return index === -1 ? null : index;
}

/** The models the model picker offers, the default (`null`) first, then `choices`. */
function listModels(choices: readonly string[]): (string | null)[] {
  return [null, ...choices];
}

/**
 * The labels the depth picker shows for `DEPTH_OPTIONS`, the default naming the depth it gives,
 * as in `default (product)`: while nothing is picked, the depth in effect.
 */
function labelDepths(depth: ReportedDepth): string[] {
  const given = depth.picked === null ? depth.inEffect : depth.default;
  return DEPTH_OPTIONS.map((option) => option ?? `${DEFAULT_DEPTH_LABEL} (${given})`);
}

/** Each picker's menu over an offer. */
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

/** The menu the picker `picker` shows over `offer`. */
export function listMenu(picker: PickerKind, offer: Offer): Menu {
  return MENUS[picker](offer);
}

/** A setting picker, which changes a role's settings. */
export type SettingKind = Exclude<PickerKind, "depth">;

/** What each setting picker's option `index` makes of `settings`, offering the model `choices`. */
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

/**
 * `settings` with option `index` of the picker `picker` picked, offering the model `choices`,
 * each other field kept: the workspace level keeps web access.
 */
export function pickSetting(
  picker: SettingKind,
  settings: Settings,
  choices: readonly string[],
  index: number,
): TaskSettings {
  return PICKS[picker](readSettings(settings), choices, index);
}

/** The depth of option `index` of the depth picker, `null` for the default. */
export function pickDepth(index: number): PlannerDepth | null {
  return DEPTH_OPTIONS[index] ?? null;
}
