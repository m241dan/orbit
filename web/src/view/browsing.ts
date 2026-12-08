/**
 * Moving through the conversation, as the TUI's `EntryLog` does: whether it's active, the entry
 * each tab marks, and which entries are collapsed.
 */

import { type Filed, filterTabEntries, type Thinking } from "./tabs";
import { type EntryAction, type EntryKind, isCollapsible, startsCollapsed } from "./transcript";

/** An entry as moving through the conversation sees it: its id, and what choosing it does. */
export interface Browsed extends Filed {
  readonly id: number;
  readonly kind: EntryKind;
  readonly text: string;
  readonly action: EntryAction;
}

/** Whether the conversation is active, `j`/`k` moving its mark, or left. */
export type Focus = "left" | "active";

/** Whether a collapsible entry shows only its first line, or all of it. */
export type Collapse = "collapsed" | "expanded";

/**
 * How the user moves through the conversation: its `focus`, the id of the entry each tab marks,
 * by its key (`null` for All), and the entries and groups of tool calls collapsed or expanded
 * other than as they started, by id, a group's being its first call's, which can't collapse
 * itself. A tab holding a mark doesn't follow the latest output.
 */
export interface Browsing {
  readonly focus: Focus;
  readonly marks: ReadonlyMap<string | null, number>;
  readonly collapses: ReadonlyMap<number, Collapse>;
}

/** Left, marking nothing, every entry as it started. */
export const NO_BROWSING: Browsing = { focus: "left", marks: new Map(), collapses: new Map() };

/** The id of the entry the tab keyed `key` marks in `browsing`; `null` when it marks none. */
export function findMark(browsing: Browsing, key: string | null): number | null {
  return browsing.marks.get(key) ?? null;
}

/** `browsing` with the tab keyed `key` marking the entry `id`, or none for `null`. */
function withMark(browsing: Browsing, key: string | null, id: number | null): Browsing {
  const kept = [...browsing.marks].filter(([tab]) => tab !== key);
  const marks = new Map(id === null ? kept : [...kept, [key, id]]);
  return { ...browsing, marks };
}

/**
 * `browsing` once the user activates the tab keyed `key`, showing `shown`: active, marking the
 * latest entry if it marked none.
 */
export function activate(
  browsing: Browsing,
  key: string | null,
  shown: readonly Browsed[],
): Browsing {
  const mark = findMark(browsing, key) ?? shown.at(-1)?.id ?? null;
  return { ...withMark(browsing, key, mark), focus: "active" };
}

/** `browsing` once the user marks the entry `id` of the tab keyed `key`, as a click does: active. */
export function markEntry(browsing: Browsing, key: string | null, id: number): Browsing {
  return { ...withMark(browsing, key, id), focus: "active" };
}

/** Where the entry the tab keyed `key` marks is among `shown`; `-1` when it marks none of them. */
function markedPlace(browsing: Browsing, key: string | null, shown: readonly Browsed[]): number {
  const mark = findMark(browsing, key);
  return shown.findIndex((entry) => entry.id === mark);
}

/** Whether the tab keyed `key` marks the first of `shown`, where `k` asks for earlier entries. */
export function isAtFirst(
  browsing: Browsing,
  key: string | null,
  shown: readonly Browsed[],
): boolean {
  return shown.length > 0 && markedPlace(browsing, key, shown) === 0;
}

/**
 * `browsing` with the mark of the tab keyed `key` moved `by` entries along `shown`, kept within
 * them; as it is when it marks none of them.
 */
export function moveMark(
  browsing: Browsing,
  key: string | null,
  shown: readonly Browsed[],
  by: number,
): Browsing {
  const place = markedPlace(browsing, key, shown);
  if (place < 0) {
    return browsing;
  }
  const moved = shown[Math.max(0, Math.min(place + by, shown.length - 1))] as Browsed;
  return withMark(browsing, key, moved.id);
}

/**
 * `browsing` once the user presses `esc` on the tab keyed `key`: left if it was active, holding
 * its mark; else letting go of its mark, so it follows the latest output again.
 */
export function escapeFrom(browsing: Browsing, key: string | null): Browsing {
  if (browsing.focus === "active") {
    return { ...browsing, focus: "left" };
  }
  return withMark(browsing, key, null);
}

/** `browsing` left, each tab holding its mark, as when another tab is shown. */
export function leave(browsing: Browsing): Browsing {
  return browsing.focus === "left" ? browsing : { ...browsing, focus: "left" };
}

/**
 * Whether `entry` is collapsed or expanded in `browsing`; `null` when it can't be, being of one
 * line, or a tool call or request.
 */
export function findCollapse(browsing: Browsing, entry: Browsed): Collapse | null {
  if (!isCollapsible(entry.action, entry.text)) {
    return null;
  }
  const started = startsCollapsed(entry.kind, entry.text) ? "collapsed" : "expanded";
  return browsing.collapses.get(entry.id) ?? started;
}

/** `browsing` with `entry` collapsed if it was expanded, and the other way round, if it can be. */
export function toggleEntry(browsing: Browsing, entry: Browsed): Browsing {
  const collapse = findCollapse(browsing, entry);
  if (collapse === null) {
    return browsing;
  }
  const collapses = new Map(browsing.collapses);
  collapses.set(entry.id, collapse === "collapsed" ? "expanded" : "collapsed");
  return { ...browsing, collapses };
}

/** A group of tool calls as collapsing sees it: its id, and whether any call in it runs. */
export interface Folded {
  readonly id: number;
  readonly running: boolean;
}

/**
 * Whether `group` is collapsed or expanded in `browsing`: as it was left, else expanded while
 * any call in it runs and collapsed once all have finished.
 */
export function findGroupCollapse(browsing: Browsing, group: Folded): Collapse {
  return browsing.collapses.get(group.id) ?? (group.running ? "expanded" : "collapsed");
}

/** `browsing` with `group` left `collapse`d or expanded. */
function leaveGroup(browsing: Browsing, group: Folded, collapse: Collapse): Browsing {
  const collapses = new Map(browsing.collapses);
  collapses.set(group.id, collapse);
  return { ...browsing, collapses };
}

/** `browsing` with `group` collapsed if it was expanded, and the other way round. */
export function toggleGroup(browsing: Browsing, group: Folded): Browsing {
  const collapse = findGroupCollapse(browsing, group);
  return leaveGroup(browsing, group, collapse === "collapsed" ? "expanded" : "collapsed");
}

/** `browsing` with `group` expanded, as when the mark enters it. */
export function expandGroup(browsing: Browsing, group: Folded): Browsing {
  return findGroupCollapse(browsing, group) === "expanded"
    ? browsing
    : leaveGroup(browsing, group, "expanded");
}

/**
 * `browsing` with `group` kept as it shows, once its calls stop running: expanded, unless it was
 * left collapsed, so it doesn't fold away under the reader.
 */
export function keepGroupShown(browsing: Browsing, group: Folded): Browsing {
  return browsing.collapses.has(group.id) ? browsing : leaveGroup(browsing, group, "expanded");
}

/**
 * `browsing` once the user chooses the entry the tab keyed `key` marks among `shown`: collapsed
 * or expanded; a tool call or request does nothing until the detail pane opens it.
 */
export function chooseMarked(
  browsing: Browsing,
  key: string | null,
  shown: readonly Browsed[],
): Browsing {
  const marked = shown[markedPlace(browsing, key, shown)];
  return marked === undefined ? browsing : toggleEntry(browsing, marked);
}

/**
 * The id of the entry of `entries` nearest the one `id` among those `shown`: that one, else the
 * nearest shown before it, else the first shown; `null` when none is.
 */
function nearestShown(
  entries: readonly Browsed[],
  shown: readonly Browsed[],
  id: number,
): number | null {
  const ids = new Set(shown.map((entry) => entry.id));
  const place = entries.findIndex((entry) => entry.id === id);
  const before = entries.slice(0, place + 1).filter((entry) => ids.has(entry.id));
  const nearest = before.at(-1) ?? shown[0];
  return nearest === undefined ? null : nearest.id;
}

/** The end of the conversation its entries were dropped from. */
export type DroppedEnd = "oldest" | "newest";

/**
 * `browsing` once the conversation holds only `entries`, the others dropped from its `end`,
 * showing with thinking `thinking`: the collapses of the entries dropped forgotten, and each
 * tab's mark on one moved to the entry its tab shows nearest that end, or let go when it shows
 * none.
 */
export function forgetDropped(
  browsing: Browsing,
  entries: readonly Browsed[],
  thinking: Thinking,
  end: DroppedEnd,
): Browsing {
  const ids = new Set(entries.map((entry) => entry.id));
  const collapses = new Map([...browsing.collapses].filter(([id]) => ids.has(id)));
  const marks = [...browsing.marks].flatMap(([key, id]) => {
    const kept = ids.has(id) ? id : findNearestEnd(filterTabEntries(entries, key, thinking), end);
    return kept === null ? [] : [[key, kept] as const];
  });
  return { ...browsing, marks: new Map(marks), collapses };
}

/** The id of the entry of `shown` at its `end`; `null` when it shows none. */
function findNearestEnd(shown: readonly Browsed[], end: DroppedEnd): number | null {
  const nearest = end === "oldest" ? shown[0] : shown.at(-1);
  return nearest === undefined ? null : nearest.id;
}

/**
 * `browsing` once `entries` show with thinking `thinking`: each tab's mark on its own entry if
 * it's shown, else the nearest shown, the one before it first.
 */
export function marksShown(
  browsing: Browsing,
  entries: readonly Browsed[],
  thinking: Thinking,
): Browsing {
  const marks = [...browsing.marks].flatMap(([key, id]) => {
    const nearest = nearestShown(
      filterTabEntries(entries, key, "shown"),
      filterTabEntries(entries, key, thinking),
      id,
    );
    return nearest === null ? [] : [[key, nearest] as const];
  });
  return { ...browsing, marks: new Map(marks) };
}
