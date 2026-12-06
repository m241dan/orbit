/**
 * The settings pickers as the user has them, as the TUI's `Pickers` and `Frontend.pick_*` run
 * them: which is open, for which role, its highlight, and the command a pick sends.
 */

import type { SetPlannerDepth, Settings, UpdateSettings } from "../protocol";
import {
  listMenu,
  type Menu,
  type PickerKind,
  pickDepth,
  pickSetting,
  type ReportedDepth,
} from "../view/settings";
import { PLANNER } from "../view/transcript";

/**
 * The settings pickers: closed, or the picker `picker` open on the settings of the conversational
 * `role`, the one the prompt talked to as it opened, with the option `highlighted`.
 */
export type SettingsPicker =
  | { readonly kind: "closed" }
  | {
      readonly kind: "open";
      readonly picker: PickerKind;
      readonly role: string;
      readonly highlighted: number;
    };

/** A settings picker while it's open. */
export type OpenSettingsPicker = Extract<SettingsPicker, { kind: "open" }>;

export const SETTINGS_CLOSED: SettingsPicker = { kind: "closed" };

/**
 * What the control plane last reported of the settings: each conversational role's
 * `roleSettings`, the model choices and the ids they resolve to, and the planner's `depth`.
 */
export interface SettingsReport {
  readonly roleSettings: Readonly<Record<string, Settings>>;
  readonly modelChoices: readonly string[];
  readonly modelIds: Readonly<Record<string, string>>;
  readonly depth: ReportedDepth;
}

/**
 * The settings of the conversational `role` in `report`: its own, else the planner's until it has
 * some; none before any were reported.
 */
export function findRoleSettings(report: SettingsReport, role: string): Settings | null {
  return report.roleSettings[role] ?? report.roleSettings[PLANNER] ?? null;
}

/** The menu the open `picker` shows over `report`. */
export function findMenu(report: SettingsReport, picker: OpenSettingsPicker): Menu {
  return listMenu(picker.picker, {
    settings: findRoleSettings(report, picker.role) ?? {},
    choices: report.modelChoices,
    ids: report.modelIds,
    depth: report.depth,
  });
}

/**
 * The picker `picker` open on the settings of `role` in `report`, highlighting the option in
 * force, else the first; closed while no settings are reported.
 */
export function openSettings(
  report: SettingsReport,
  picker: PickerKind,
  role: string,
): SettingsPicker {
  if (findRoleSettings(report, role) === null) {
    return SETTINGS_CLOSED;
  }
  const opened = { kind: "open", picker, role, highlighted: 0 } as const;
  return { ...opened, highlighted: findMenu(report, opened).current ?? 0 };
}

/** `picker` with its highlight on option `index`, kept within its options in `report`. */
export function highlightSettings(
  report: SettingsReport,
  picker: SettingsPicker,
  index: number,
): SettingsPicker {
  if (picker.kind === "closed") {
    return picker;
  }
  const last = findMenu(report, picker).options.length - 1;
  return { ...picker, highlighted: Math.max(0, Math.min(index, last)) };
}

/** `picker` with its highlight moved `by` options, kept within its options in `report`. */
export function moveSettings(
  report: SettingsReport,
  picker: SettingsPicker,
  by: number,
): SettingsPicker {
  return picker.kind === "closed"
    ? picker
    : highlightSettings(report, picker, picker.highlighted + by);
}

/**
 * What picking option `index` of the open `picker` sends, over `report` as it is when picked: the
 * planner's depth picked, or the role's settings with the one setting picked.
 */
export function decideSettingsPick(
  report: SettingsReport,
  picker: OpenSettingsPicker,
  index: number,
): UpdateSettings | SetPlannerDepth {
  if (picker.picker === "depth") {
    return { type: "set_planner_depth", depth: pickDepth(index) };
  }
  const settings = findRoleSettings(report, picker.role) ?? {};
  const picked = pickSetting(picker.picker, settings, report.modelChoices, index);
  return { type: "update_settings", role: picker.role, settings: picked };
}
