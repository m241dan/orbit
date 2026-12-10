// @vitest-environment node
/** The shortcut sheet's groups, holding every key of the keys table, and their filter. */

import { bindAppKeys } from "../control/app-keys";
import { type AppEvent, INITIAL_STATE } from "../state/app";
import { listTableKeys, readFromRoot } from "../testing/keys-table";
import {
  filterShortcutGroups,
  listShortcutGroups,
  SHORTCUTS_HINT,
  type ShortcutGroup,
  splitShortcutColumns,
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
    "Flow",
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

/** The number of entries in `groups`. */
function countEntries(groups: readonly ShortcutGroup[]): number {
  return groups.reduce((total, group) => total + group.entries.length, 0);
}

/** Whether `columns` hold each of `groups` once, in order, each column a contiguous run. */
function isSplitInOrder(
  groups: readonly ShortcutGroup[],
  columns: readonly (readonly ShortcutGroup[])[],
): boolean {
  return (
    columns.flat().every((group, index) => group === groups[index]) &&
    columns.flat().length === groups.length
  );
}

test("splitting the shortcut groups gives three columns holding each group once, in order", () => {
  const groups = listShortcutGroups();
  const columns = splitShortcutColumns(groups);

  expect(columns).toHaveLength(3);
  expect(isSplitInOrder(groups, columns)).toBe(true);
});

test("no column holds more entries than the largest group's plus the mean column's", () => {
  const groups = listShortcutGroups();
  const largest = Math.max(...groups.map((group) => group.entries.length));
  const mean = countEntries(groups) / 3;

  const counts = splitShortcutColumns(groups).map(countEntries);

  expect(counts.filter((count) => count > largest + mean)).toEqual([]);
});

test("the shortcut groups split by entry count into three balanced columns", () => {
  const counts = splitShortcutColumns(listShortcutGroups()).map(countEntries);

  expect(counts).toEqual([25, 27, 29]);
});

test("splitting one group puts it in the first column", () => {
  const groups = filterShortcutGroups(listShortcutGroups(), "STOP");

  expect(splitShortcutColumns(groups)).toEqual([groups, [], []]);
});

test("splitting two groups puts them in the first two columns, in order", () => {
  const groups = filterShortcutGroups(listShortcutGroups(), "ctrl+s");

  expect(splitShortcutColumns(groups)).toEqual([[groups[0]], [groups[1]], []]);
});

test("splitting no groups gives three empty columns", () => {
  expect(splitShortcutColumns([])).toEqual([[], [], []]);
});

/** A group titled `title` holding `size` entries. */
function makeGroup(title: string, size: number): ShortcutGroup {
  return {
    title,
    entries: Array.from({ length: size }, (_, index) => ({
      keys: [`${title}${index}`],
      description: `${title} ${index}`,
    })),
  };
}

test("splitting groups that straddle the middle third leaves no empty column before a filled one", () => {
  const groups = [makeGroup("a", 1), makeGroup("b", 5), makeGroup("c", 5), makeGroup("d", 1)];

  const columns = splitShortcutColumns(groups);

  expect(columns).toEqual([[groups[0], groups[1]], [groups[2]], [groups[3]]]);
  expect(isSplitInOrder(groups, columns)).toBe(true);
});
