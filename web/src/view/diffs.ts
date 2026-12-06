/**
 * The diff an editing tool's call makes, and how many lines it adds and removes, ported from
 * `orbit.tui.view.diffs`: lines matched as Python's `difflib.SequenceMatcher` matches them, with
 * no junk, are unchanged, and the rest of the old and new lines removed and added.
 */

import { textLines } from "./transcript";

/** A tool call's arguments, as the protocol carries them. */
export type Arguments = Readonly<Record<string, unknown>>;

/** How many lines a diff adds and removes. */
export type Change = readonly [added: number, removed: number];

/** A run of equal lines: where it starts in the old lines and in the new, and its length. */
type Block = readonly [oldStart: number, newStart: number, size: number];

/** The places each of `lines` is at, by line, in order. */
function indexPlaces(lines: readonly string[]): ReadonlyMap<string, readonly number[]> {
  return lines.reduce(
    (places, line, index) => places.set(line, [...(places.get(line) ?? []), index]),
    new Map<string, number[]>(),
  );
}

/** The ranges of the old and new lines a search for a match looks in. */
interface Ranges {
  readonly oldStart: number;
  readonly oldEnd: number;
  readonly newStart: number;
  readonly newEnd: number;
}

/** The lengths of the runs of equal lines ending at each new place, once `line` is read. */
function runsEndingAt(
  runs: ReadonlyMap<number, number>,
  places: readonly number[],
  ranges: Ranges,
): Map<number, number> {
  const inRange = places.filter((place) => place >= ranges.newStart && place < ranges.newEnd);
  return new Map(inRange.map((place) => [place, (runs.get(place - 1) ?? 0) + 1]));
}

/**
 * The longest run of equal lines in `ranges`, the earliest in the old lines then the new of
 * those as long, as `find_longest_match` finds it.
 */
function longestMatch(
  old: readonly string[],
  places: ReadonlyMap<string, readonly number[]>,
  ranges: Ranges,
): Block {
  const start = { best: [ranges.oldStart, ranges.newStart, 0] as Block, runs: new Map() };
  const found = old.slice(ranges.oldStart, ranges.oldEnd).reduce((state, line, offset) => {
    const index = ranges.oldStart + offset;
    const runs = runsEndingAt(state.runs, places.get(line) ?? [], ranges);
    const best = [...runs].reduce<Block>(
      (kept, [place, size]) => (size > kept[2] ? [index - size + 1, place - size + 1, size] : kept),
      state.best,
    );
    return { best, runs };
  }, start);
  return found.best;
}

/** The runs of equal lines of `old` and `new` within `ranges`, in order, as `get_matching_blocks`. */
function matchingBlocks(
  old: readonly string[],
  places: ReadonlyMap<string, readonly number[]>,
  ranges: Ranges,
): Block[] {
  const block = longestMatch(old, places, ranges);
  const [oldAt, newAt, size] = block;
  if (size === 0) {
    return [];
  }
  const before = { ...ranges, oldEnd: oldAt, newEnd: newAt };
  const after = { ...ranges, oldStart: oldAt + size, newStart: newAt + size };
  return [...matchingBlocks(old, places, before), block, ...matchingBlocks(old, places, after)];
}

/** The runs of equal lines of `oldLines` and `newLines`, in order. */
function findBlocks(oldLines: readonly string[], newLines: readonly string[]): Block[] {
  const ranges = { oldStart: 0, oldEnd: oldLines.length, newStart: 0, newEnd: newLines.length };
  return matchingBlocks(oldLines, indexPlaces(newLines), ranges);
}

/** How many lines turning `old` into `new` adds and removes, leaving out unchanged ones. */
export function lineChange(old: string, next: string): Change {
  const oldLines = textLines(old);
  const newLines = textLines(next);
  const same = findBlocks(oldLines, newLines).reduce((sum, [, , size]) => sum + size, 0);
  return [newLines.length - same, oldLines.length - same];
}

/**
 * The lines of `old` and `next` marked as removed, added or unchanged, in order, as
 * `orbit.tui.view.diffs.line_diff` marks them: before each run of equal lines, the old lines
 * since the last run removed, then the new ones added.
 */
export function lineDiff(old: string, next: string): string[] {
  const oldLines = textLines(old);
  const newLines = textLines(next);
  const ends: Block[] = [[oldLines.length, newLines.length, 0]];
  const runs = [...findBlocks(oldLines, newLines), ...ends];
  return runs.flatMap(([oldAt, newAt, size], index) => {
    const [oldFrom, newFrom] = index === 0 ? [0, 0] : blockEnd(runs[index - 1] as Block);
    return [
      ...oldLines.slice(oldFrom, oldAt).map((line) => `-${line}`),
      ...newLines.slice(newFrom, newAt).map((line) => `+${line}`),
      ...oldLines.slice(oldAt, oldAt + size).map((line) => ` ${line}`),
    ];
  });
}

/** Where the old and new lines after `block` start. */
function blockEnd([oldAt, newAt, size]: Block): readonly [number, number] {
  return [oldAt + size, newAt + size];
}

/** The change `edit` makes, or `null` unless it has both strings. */
function editChange(edit: unknown): Change | null {
  if (typeof edit !== "object" || edit === null) {
    return null;
  }
  const { old_string: old, new_string: next } = edit as Arguments;
  return typeof old === "string" && typeof next === "string" ? lineChange(old, next) : null;
}

/** The changes of each of a MultiEdit's `edits` summed, or `null` unless every one has both. */
function multiEditChange(edits: unknown): Change | null {
  if (!Array.isArray(edits)) {
    return null;
  }
  const changes = edits.map(editChange);
  return changes.reduce<Change | null>(
    (sum, change) =>
      sum === null || change === null ? null : [sum[0] + change[0], sum[1] + change[1]],
    [0, 0],
  );
}

/** Every line of the `content` written, as added; `null` unless it's text. */
function writeChange(content: unknown): Change | null {
  return typeof content === "string" ? [textLines(content).length, 0] : null;
}

/**
 * How many lines the diff of a call to the tool `name` with `args` adds and removes; `null`
 * unless it's an Edit, MultiEdit or Write with the strings it needs.
 */
export function diffChange(name: string, args: Arguments): Change | null {
  switch (name) {
    case "Edit":
      return editChange(args);
    case "MultiEdit":
      return multiEditChange(args.edits);
    case "Write":
      return writeChange(args.content);
    default:
      return null;
  }
}

/** The line between the diffs of a MultiEdit's edits. */
export const EDIT_SEPARATOR = "⋯";

/**
 * The `lines` of the diff an edit makes to the file at `path`, each starting with `-` if removed,
 * `+` if added or a space if unchanged.
 */
export interface FileDiff {
  readonly path: string;
  readonly lines: readonly string[];
}

/** The diff of `edit`, or `null` unless it has both strings. */
function editDiff(edit: unknown): string[] | null {
  if (typeof edit !== "object" || edit === null) {
    return null;
  }
  const { old_string: old, new_string: next } = edit as Arguments;
  return typeof old === "string" && typeof next === "string" ? lineDiff(old, next) : null;
}

/** The diffs of each of a MultiEdit's `edits`, a separator line between them. */
function multiEditDiff(edits: unknown): string[] | null {
  if (!Array.isArray(edits)) {
    return null;
  }
  const diffs = edits.map(editDiff);
  if (diffs.some((diff) => diff === null)) {
    return null;
  }
  return (diffs as string[][]).flatMap((diff, index) => (index ? [EDIT_SEPARATOR, ...diff] : diff));
}

/** Every line of the `content` written, as added; `null` unless it's text. */
function writeDiff(content: unknown): string[] | null {
  return typeof content === "string" ? textLines(content).map((line) => `+${line}`) : null;
}

/** The lines of the diff a call to the tool `name` with `args` makes, if it edits a file. */
function diffLines(name: string, args: Arguments): string[] | null {
  switch (name) {
    case "Edit":
      return editDiff(args);
    case "MultiEdit":
      return multiEditDiff(args.edits);
    case "Write":
      return writeDiff(args.content);
    default:
      return null;
  }
}

/**
 * The diff a call to the tool `name` with `args` makes; `null` unless it's an Edit, MultiEdit or
 * Write with the arguments it needs.
 */
export function fileDiff(name: string, args: Arguments): FileDiff | null {
  const path = args.file_path;
  const lines = typeof path === "string" ? diffLines(name, args) : null;
  return lines === null ? null : { path: path as string, lines };
}
