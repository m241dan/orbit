// @vitest-environment node
/** The shortcut sheet's groups, holding every key of the keys table, and their filter. */

import { bindAppKeys } from "../control/app-keys";
import { type AppEvent, INITIAL_STATE } from "../state/app";
import { listTableKeys, readFromRoot } from "../testing/keys-table";
import {
  filterShortcutGroups,
  listShortcutGroups,
  SHORTCUTS_HINT,
  wordShortcutsHint,
} from "./shortcuts";

/** The descriptions of the entries in `groups`, in order. */
function listDescriptions(groups: ReturnType<typeof filterShortcutGroups>): string[] {
  return groups.flatMap((group) => group.entries.map((shortcut) => shortcut.description));
}

/** Every key the entries of the sheet's groups name. */
function listSheetKeys(): Set<string> {
  return new Set(
    listShortcutGroups().flatMap((group) => group.entries.flatMap((shortcut) => shortcut.keys)),
  );
}

test("every key in the keys table appears in the shortcut groups", () => {
  const table = listTableKeys(readFromRoot("docs/web/keys.md"));
  const sheet = listSheetKeys();

  expect([...table].filter((key) => !sheet.has(key))).toEqual([]);
});

test("the shortcut groups list ? itself", () => {
  expect(listSheetKeys().has("?")).toBe(true);
});

test("the composer's hint says to press ? for shortcuts", () => {
  expect(SHORTCUTS_HINT).toEqual({ before: "Press", key: "?", after: "for shortcuts" });
});

test("the composer's hint is worded as one sentence naming its key", () => {
  expect(wordShortcutsHint()).toBe(
    `${SHORTCUTS_HINT.before} ${SHORTCUTS_HINT.key} ${SHORTCUTS_HINT.after}`,
  );
  expect(wordShortcutsHint()).toBe("Press ? for shortcuts");
});

test("the composer's hint names the key the app binds to open the sheet", () => {
  const events: AppEvent[] = [];
  const binding = bindAppKeys(INITIAL_STATE, (event) => events.push(event)).find(
    (bound) => bound.key === SHORTCUTS_HINT.key,
  );

  binding?.run();

  expect(events).toEqual([{ kind: "shortcutsOpened" }]);
});

test("the shortcut groups come in the sheet's order", () => {
  expect(listShortcutGroups().map((group) => group.title)).toEqual([
    "Moving",
    "Running",
    "Settings and lists",
    "Conversation",
    "Detail pane",
    "Task list",
    "Agents",
    "Pickers",
    "Batches",
    "Reports",
    "Dialogs",
  ]);
});

test("filtering by ctrl+r keeps only Run tasks", () => {
  const groups = filterShortcutGroups(listShortcutGroups(), "ctrl+r");

  expect(groups.map((group) => group.title)).toEqual(["Running"]);
  expect(listDescriptions(groups)).toEqual(["Run tasks"]);
});

test("filtering by stop keeps Stop run and Stop turn, whatever the case", () => {
  const groups = filterShortcutGroups(listShortcutGroups(), "STOP");

  expect(listDescriptions(groups)).toEqual(["Stop run", "Stop turn"]);
});

test("filtering by text nothing contains gives no groups", () => {
  expect(filterShortcutGroups(listShortcutGroups(), "zzz")).toEqual([]);
});

test("filtering by nothing keeps every group", () => {
  expect(filterShortcutGroups(listShortcutGroups(), "")).toEqual(listShortcutGroups());
});
