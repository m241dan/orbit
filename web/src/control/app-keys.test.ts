/** The app's own keys, and watching the control-plane stream while a picker is open. */

import { type AppEvent, type AppState, INITIAL_STATE, PICKER_OPENED } from "../state/app";
import { NOWHERE } from "../state/place";
import {
  bindAppKeys,
  isWatching,
  SEARCH_SESSIONS_KEY,
  SWITCH_WORKSPACE_KEY,
  TOGGLE_SIDEBAR_KEY,
} from "./app-keys";
import type { Binding } from "./bindings";

const OPEN: AppState = {
  ...INITIAL_STATE,
  picker: PICKER_OPENED,
};

const VIEWING: AppState = {
  ...INITIAL_STATE,
  place: { ...NOWHERE, workspace: "w1", session: "s1" },
};

/** The events dispatched by pressing `key` among the app's keys in `state`. */
function press(state: AppState, key: string): AppEvent[] {
  const events: AppEvent[] = [];
  const bindings: readonly Binding[] = bindAppKeys(state, (event) => events.push(event));
  const binding = bindings.find((each) => each.key === key);
  if (binding === undefined) {
    throw new Error(`Nothing binds ${key}.`);
  }
  binding.run();
  return events;
}

test("alt+w opens the workspace picker", () => {
  expect(press(OPEN, "alt+w")).toEqual([{ kind: "pickerOpened" }]);
});

test("ctrl+p opens the session picker of the workspace the app views", () => {
  expect(press(VIEWING, "ctrl+p")).toEqual([{ kind: "sessionsOpened", workspace: "w1" }]);
});

test("ctrl+b hides the sidebar, or shows it again", () => {
  expect(press(VIEWING, "ctrl+b")).toEqual([{ kind: "sidebarToggled" }]);
});

test("? opens the sheet of keyboard shortcuts", () => {
  expect(press(INITIAL_STATE, "?")).toEqual([{ kind: "shortcutsOpened" }]);
});

test("ctrl+p does nothing before the app views a session", () => {
  const onWorkspace: AppState = { ...VIEWING, place: { ...NOWHERE, workspace: "w1" } };

  expect(press(onWorkspace, "ctrl+p")).toEqual([]);
});

test("ctrl+p does nothing before the app is on a workspace", () => {
  expect(press(INITIAL_STATE, "ctrl+p")).toEqual([]);
});

test("the stream is watched while either picker is open, and not while both are closed", () => {
  const sessions: AppState["sessions"] = {
    kind: "open",
    workspace: "w1",
    startup: false,
    highlighted: 0,
    note: null,
    box: { kind: "list" },
  };

  expect(isWatching(OPEN)).toBe(true);
  expect(isWatching({ ...VIEWING, sessions })).toBe(true);
  expect(isWatching(VIEWING)).toBe(false);
});

test("the keys the nav and the top bar name are the ones the app binds", () => {
  const bindings = bindAppKeys(VIEWING, () => {});
  expect(bindings.map(({ key, description }) => [key, description])).toEqual(
    expect.arrayContaining([
      [SWITCH_WORKSPACE_KEY, "Workspaces"],
      [SEARCH_SESSIONS_KEY, "Sessions"],
      [TOGGLE_SIDEBAR_KEY, "Sidebar"],
    ]),
  );
});
