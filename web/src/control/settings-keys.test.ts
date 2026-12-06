/** The settings pickers' controller, apart from the app. */

import type { Command } from "../control/desk";
import { type AppEvent, type AppState, INITIAL_STATE } from "../state/app";
import { SettingsControl } from "./settings-keys";

const VIEWING: AppState = {
  ...INITIAL_STATE,
  place: { ...INITIAL_STATE.place, workspace: "w1", session: "s1" },
  roleSettings: { planner: { effort: "low" } },
};

/** A controller recording what it dispatches and what it sends. */
function control(): { settings: SettingsControl; events: AppEvent[]; sent: Command[] } {
  const events: AppEvent[] = [];
  const sent: Command[] = [];
  const settings = new SettingsControl({
    dispatch: (event) => events.push(event),
    desk: {
      send: (command, sending) => {
        sent.push(command);
        sending?.why?.("Busy.");
        return true;
      },
    },
  });
  return { settings, events, sent };
}

test("ctrl+o, ctrl+l, ctrl+y and ctrl+e open their pickers, only the first two while typing", () => {
  const { settings, events } = control();
  const keys = settings.keys();

  for (const binding of keys) {
    binding.run();
  }

  expect(keys.map(({ key, whileTyping }) => [key, whileTyping])).toEqual([
    ["ctrl+o", true],
    ["ctrl+l", true],
    ["ctrl+y", false],
    ["ctrl+e", false],
  ]);
  expect(events.map((event) => (event.kind === "settingsOpened" ? event.picker : null))).toEqual([
    "model",
    "level",
    "effort",
    "depth",
  ]);
});

test("enter picks the option highlighted, closing the picker, and a refusal shows", () => {
  const { settings, events, sent } = control();
  const state: AppState = {
    ...VIEWING,
    settingsPicker: { kind: "open", picker: "effort", role: "planner", highlighted: 3 },
  };

  settings
    .openKeys(state)
    .find(({ key }) => key === "enter")
    ?.run();

  expect(sent).toEqual([
    {
      type: "update_settings",
      role: "planner",
      settings: { model: null, workspace_level: "read", web: true, effort: "high" },
    },
  ]);
  expect(events).toEqual([{ kind: "settingsClosed" }, { kind: "refusalShown", message: "Busy." }]);
});

test("enter with no picker open picks nothing", () => {
  const { settings, events, sent } = control();

  settings
    .openKeys(VIEWING)
    .find(({ key }) => key === "enter")
    ?.run();

  expect([events, sent]).toEqual([[], []]);
});

test("j, k and the arrows move the highlight, esc closes, and focus highlights", () => {
  const { settings, events } = control();

  const keys = settings.openKeys(VIEWING);
  for (const binding of keys.filter(({ key }) => key !== "enter")) {
    binding.run();
  }
  settings.highlight(2);

  expect(keys.map(({ key }) => key)).toEqual(["j", "down", "k", "up", "enter", "esc"]);
  expect(events).toEqual([
    { kind: "settingsMoved", by: 1 },
    { kind: "settingsMoved", by: 1 },
    { kind: "settingsMoved", by: -1 },
    { kind: "settingsMoved", by: -1 },
    { kind: "settingsClosed" },
    { kind: "settingsHighlighted", index: 2 },
  ]);
});
