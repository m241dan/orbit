import type { SetPlannerDepth, Settings, UpdateSettings } from "../protocol";
import { keepWithin } from "../view/keptHighlight";
import {
  listMenu,
  type Menu,
  type PickerKind,
  pickDepth,
  pickSetting,
  type ReportedDepth,
} from "../view/settings";
import { PLANNER } from "../view/transcript";
import { changeOpen } from "./open";

export type SettingsPicker =
  | { readonly kind: "closed" }
  | {
      readonly kind: "open";
      readonly picker: PickerKind;
      readonly role: string;
      readonly highlighted: number;
    };

export type OpenSettingsPicker = Extract<SettingsPicker, { kind: "open" }>;

export const SETTINGS_CLOSED: SettingsPicker = { kind: "closed" };

export interface SettingsReport {
  readonly roleSettings: Readonly<Record<string, Settings>>;
  readonly modelChoices: readonly string[];
  readonly modelIds: Readonly<Record<string, string>>;
  readonly depth: ReportedDepth;
}

export function findRoleSettings(report: SettingsReport, role: string): Settings | null {
  return report.roleSettings[role] ?? report.roleSettings[PLANNER] ?? null;
}

export function findMenu(report: SettingsReport, picker: OpenSettingsPicker): Menu {
  return listMenu(picker.picker, {
    settings: findRoleSettings(report, picker.role) ?? {},
    choices: report.modelChoices,
    ids: report.modelIds,
    depth: report.depth,
  });
}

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

export function highlightSettings(
  report: SettingsReport,
  picker: SettingsPicker,
  index: number,
): SettingsPicker {
  return changeOpen(picker, (open) => {
    const count = findMenu(report, open).options.length;
    return { ...open, highlighted: keepWithin(index, count) };
  });
}

export function moveSettings(
  report: SettingsReport,
  picker: SettingsPicker,
  by: number,
): SettingsPicker {
  return changeOpen(picker, (open) => highlightSettings(report, open, open.highlighted + by));
}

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
