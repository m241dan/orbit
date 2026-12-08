/** The settings pickers' state: opening, moving and what a pick sends. */

import { WORKSPACE_ROLES } from "../testing/tabs";
import { NO_DEPTH } from "../view/settings";
import { type AppEvent, type AppState, INITIAL_STATE, reduce } from "./app";
import {
  decideSettingsPick,
  findMenu,
  findRoleSettings,
  highlightSettings,
  moveSettings,
  type OpenSettingsPicker,
  openSettings,
  SETTINGS_CLOSED,
  type SettingsReport,
} from "./settings";

const REPORT: SettingsReport = {
  roleSettings: { planner: { model: "opus" }, architect: { effort: "max" } },
  modelChoices: ["opus", "haiku"],
  modelIds: {},
  depth: NO_DEPTH,
};

const NOTHING: SettingsReport = { ...REPORT, roleSettings: {} };

/** The picker `picker` open for `role`, highlighting option `highlighted`. */
function opened(
  picker: OpenSettingsPicker["picker"],
  role = "planner",
  highlighted = 0,
): OpenSettingsPicker {
  return { kind: "open", picker, role, highlighted };
}

test("a role's settings are its own, else the planner's, else none", () => {
  expect(findRoleSettings(REPORT, "architect")).toEqual({ effort: "max" });
  expect(findRoleSettings(REPORT, "critic")).toEqual({ model: "opus" });
  expect(findRoleSettings(NOTHING, "planner")).toBeNull();
});

test("a picker opens on the option in force, else the first", () => {
  expect(openSettings(REPORT, "model", "planner")).toEqual(opened("model", "planner", 1));
  expect(openSettings(REPORT, "model", "architect")).toEqual(opened("model", "architect", 0));
  const unoffered = { ...REPORT, roleSettings: { planner: { model: "gone" } } };
  expect(openSettings(unoffered, "model", "planner")).toEqual(opened("model"));
});

test("no picker opens before any settings are reported", () => {
  expect(openSettings(NOTHING, "effort", "planner")).toEqual(SETTINGS_CLOSED);
});

test("the highlight stays within the options, and a closed picker stays closed", () => {
  expect(highlightSettings(REPORT, opened("model"), 9)).toEqual(opened("model", "planner", 2));
  expect(highlightSettings(REPORT, opened("model"), -1)).toEqual(opened("model"));
  expect(highlightSettings(REPORT, SETTINGS_CLOSED, 1)).toEqual(SETTINGS_CLOSED);
});

test("moving the highlight moves it within the options, and a closed picker stays closed", () => {
  expect(moveSettings(REPORT, opened("model", "planner", 1), 1)).toEqual(
    opened("model", "planner", 2),
  );
  expect(moveSettings(REPORT, SETTINGS_CLOSED, 1)).toEqual(SETTINGS_CLOSED);
});

test("a picker open with no settings reported shows and picks over the defaults", () => {
  expect(findMenu(NOTHING, opened("effort")).current).toBe(0);
  expect(decideSettingsPick(NOTHING, opened("level"), 0)).toEqual({
    type: "update_settings",
    role: "planner",
    settings: { model: null, workspace_level: "none", web: true, effort: null },
  });
});

test("the depth picker sends the depth picked, none for the default", () => {
  expect(decideSettingsPick(REPORT, opened("depth"), 0)).toEqual({
    type: "set_planner_depth",
    depth: null,
  });
});

/** The event of `payload`, of s1 on w1, or of none for `null`. */
function received(payload: object, session: string | null = "s1"): AppEvent {
  const envelope = { seq: 1, workspace: session && "w1", session, payload };
  return { kind: "received", envelope, at: 0 } as AppEvent;
}

/** The app viewing s1 on w1, with the planner's settings reported and the Model picker open. */
function openModelPicker(): AppState {
  const workspaces = [
    { id: "w1", label: "mine", sessions: [{ id: "s1" }], agents: WORKSPACE_ROLES },
  ];
  const settings = { model_choices: ["opus"], model_ids: {}, settings: { model: "opus" } };
  return [
    received({ type: "catalog", agents: [], lanes: [], triggers: [], workspaces }, null),
    { kind: "attachSent", attach: { type: "attach", workspace: "w1", session: "s1" } },
    received({ type: "snapshot", session: { id: "s1", name: "today" }, ...settings }),
    { kind: "settingsOpened", picker: "model" },
  ].reduce<AppState>((state, event) => reduce(state, event as AppEvent), INITIAL_STATE);
}

test.each<AppEvent>([
  { kind: "tabShown", key: "architect" },
  { kind: "tabCycled", by: 1 },
  { kind: "conversationsCycled" },
])("$kind closes the settings picker, which picks for the role it opened on", (event) => {
  const picking = openModelPicker();

  expect(picking.settingsPicker.kind).toBe("open");
  expect(reduce(picking, event).settingsPicker).toEqual(SETTINGS_CLOSED);
});
