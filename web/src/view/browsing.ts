import { type Filed, filterTabEntries, type Thinking } from "./tabs";
import { type EntryAction, type EntryKind, isCollapsible, startsCollapsed } from "./transcript";

export interface Browsed extends Filed {
  readonly id: number;
  readonly kind: EntryKind;
  readonly text: string;
  readonly action: EntryAction;
}

export type Focus = "left" | "active";

export type Collapse = "collapsed" | "expanded";

export interface Browsing {
  readonly focus: Focus;
  readonly marks: ReadonlyMap<string | null, number>;
  readonly collapses: ReadonlyMap<number, Collapse>;
}

export const NO_BROWSING: Browsing = { focus: "left", marks: new Map(), collapses: new Map() };

export function findMark(browsing: Browsing, key: string | null): number | null {
  return browsing.marks.get(key) ?? null;
}

function withMark(browsing: Browsing, key: string | null, id: number | null): Browsing {
  const kept = [...browsing.marks].filter(([tab]) => tab !== key);
  const marks = new Map(id === null ? kept : [...kept, [key, id]]);
  return { ...browsing, marks };
}

export function activate(
  browsing: Browsing,
  key: string | null,
  shown: readonly Browsed[],
): Browsing {
  const mark = findMark(browsing, key) ?? shown.at(-1)?.id ?? null;
  return { ...withMark(browsing, key, mark), focus: "active" };
}

export function markEntry(browsing: Browsing, key: string | null, id: number): Browsing {
  return { ...withMark(browsing, key, id), focus: "active" };
}

function markedPlace(browsing: Browsing, key: string | null, shown: readonly Browsed[]): number {
  const mark = findMark(browsing, key);
  return shown.findIndex((entry) => entry.id === mark);
}

export function isAtFirst(
  browsing: Browsing,
  key: string | null,
  shown: readonly Browsed[],
): boolean {
  return shown.length > 0 && markedPlace(browsing, key, shown) === 0;
}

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

export function escapeFrom(browsing: Browsing, key: string | null): Browsing {
  if (browsing.focus === "active") {
    return { ...browsing, focus: "left" };
  }
  return withMark(browsing, key, null);
}

export function leave(browsing: Browsing): Browsing {
  return browsing.focus === "left" ? browsing : { ...browsing, focus: "left" };
}

export function findCollapse(browsing: Browsing, entry: Browsed): Collapse | null {
  if (!isCollapsible(entry.action, entry.text)) {
    return null;
  }
  const started = startsCollapsed(entry.kind, entry.text) ? "collapsed" : "expanded";
  return browsing.collapses.get(entry.id) ?? started;
}

export function toggleEntry(browsing: Browsing, entry: Browsed): Browsing {
  const collapse = findCollapse(browsing, entry);
  if (collapse === null) {
    return browsing;
  }
  const collapses = new Map(browsing.collapses);
  collapses.set(entry.id, collapse === "collapsed" ? "expanded" : "collapsed");
  return { ...browsing, collapses };
}

export interface Folded {
  readonly id: number;
  readonly running: boolean;
}

export function findGroupCollapse(browsing: Browsing, group: Folded): Collapse {
  return browsing.collapses.get(group.id) ?? (group.running ? "expanded" : "collapsed");
}

function leaveGroup(browsing: Browsing, group: Folded, collapse: Collapse): Browsing {
  const collapses = new Map(browsing.collapses);
  collapses.set(group.id, collapse);
  return { ...browsing, collapses };
}

export function toggleGroup(browsing: Browsing, group: Folded): Browsing {
  const collapse = findGroupCollapse(browsing, group);
  return leaveGroup(browsing, group, collapse === "collapsed" ? "expanded" : "collapsed");
}

export function expandGroup(browsing: Browsing, group: Folded): Browsing {
  return findGroupCollapse(browsing, group) === "expanded"
    ? browsing
    : leaveGroup(browsing, group, "expanded");
}

/**
 * Expanded once its calls stop running, unless it was left collapsed, so it doesn't fold away
 * under the reader.
 */
export function keepGroupShown(browsing: Browsing, group: Folded): Browsing {
  return browsing.collapses.has(group.id) ? browsing : leaveGroup(browsing, group, "expanded");
}

export function chooseMarked(
  browsing: Browsing,
  key: string | null,
  shown: readonly Browsed[],
): Browsing {
  const marked = shown[markedPlace(browsing, key, shown)];
  return marked === undefined ? browsing : toggleEntry(browsing, marked);
}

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

export type DroppedEnd = "oldest" | "newest";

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

function findNearestEnd(shown: readonly Browsed[], end: DroppedEnd): number | null {
  const nearest = end === "oldest" ? shown[0] : shown.at(-1);
  return nearest === undefined ? null : nearest.id;
}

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
