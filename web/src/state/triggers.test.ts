import type { TriggerEntry } from "../protocol";
import { SHIPPED_TRIGGERS } from "../testing/tabs";
import { confirmReset } from "../view/confirm";
import { type AppState, INITIAL_STATE, reduce } from "./app";
import { NOWHERE } from "./place";
import { findTriggerKeyName, findTriggerKeys, isFiring, listManualTriggers } from "./triggers";

const BROWSER_TESTS: TriggerEntry = {
  name: "browser-tests",
  label: "Browser tests",
  manual: true,
  roles: ["checker"],
  tab: null,
};

function placeTriggers(triggers: readonly TriggerEntry[] = SHIPPED_TRIGGERS): AppState {
  return { ...INITIAL_STATE, triggers, place: { ...NOWHERE, workspace: "w1", session: "s1" } };
}

function keysIn(state: AppState): [string, string, string, boolean][] {
  return findTriggerKeys(state).map(({ key, trigger, label, whileTyping }) => [
    key,
    trigger,
    label,
    whileTyping,
  ]);
}

test("with the shipped triggers, each key fires its own, labelled as the Catalog labels it", () => {
  expect(keysIn(placeTriggers())).toEqual([
    ["ctrl+g", "super-review", "Super review", true],
    ["ctrl+d", "knowledge-review", "Knowledge review", false],
    ["ctrl+u", "knowledge-sweep", "Knowledge sweep", false],
    ["ctrl+a", "overview", "Update overview", false],
  ]);
});

test("a key whose trigger the Catalog leaves out is not bound", () => {
  const without = SHIPPED_TRIGGERS.filter((entry) => entry.name !== "knowledge-review");

  expect(keysIn(placeTriggers(without)).map(([key]) => key)).toEqual([
    "ctrl+g",
    "ctrl+u",
    "ctrl+a",
  ]);
});

test.each<[string, AppState]>([
  ["no session viewed", { ...placeTriggers(), place: NOWHERE }],
  ["the workspace picker open", reduce(placeTriggers(), { kind: "pickerOpened" })],
  ["a confirm over the page", { ...placeTriggers(), confirm: confirmReset("planner") }],
])("nothing fires with %s", (_name, state) => {
  expect(isFiring(state)).toBe(false);
  expect(findTriggerKeys(state)).toEqual([]);
});

test("the menu offers the Catalog's manual triggers, in its order", () => {
  const offered = listManualTriggers(placeTriggers([...SHIPPED_TRIGGERS, BROWSER_TESTS]));

  expect(offered.map(({ label }) => label)).toEqual([
    "Super review",
    "Knowledge review",
    "Knowledge sweep",
    "Update overview",
    "Browser tests",
  ]);
});

test("a menu item's key is its trigger's, and a project's trigger has none", () => {
  expect(findTriggerKeyName("super-review")).toBe("ctrl+g");
  expect(findTriggerKeyName("overview")).toBe("ctrl+a");
  expect(findTriggerKeyName("browser-tests")).toBeNull();
});
