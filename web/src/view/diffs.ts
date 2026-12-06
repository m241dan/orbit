/**
 * How many lines an editing tool's call adds and removes, ported from
 * `orbit.tui.view.diffs.diff_change`: lines matched as Python's `difflib.SequenceMatcher` matches
 * them, with no junk, are unchanged, and the rest of the old and new lines removed and added.
 */

import { textLines } from "./transcript";

/** A tool call's arguments, as the protocol carries them. */
export type Arguments = Readonly<Record<string, unknown>>;

/** How many lines a diff adds and removes. */
export type Change = readonly [added: number, removed: number];

/** A run of equal lines: where it starts in the old lines and in the new, and its length. */
type Block = readonly [oldStart: number, newStart: number, size: number];

/** The places each of `lines` is at, by line, in order. */
function placesOf(lines: readonly string[]): ReadonlyMap<string, readonly number[]> {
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

/** How many lines of `old` and `new` match within `ranges`, as `get_matching_blocks` matches. */
function matched(
  old: readonly string[],
  places: ReadonlyMap<string, readonly number[]>,
  ranges: Ranges,
): number {
  const [oldAt, newAt, size] = longestMatch(old, places, ranges);
  if (size === 0) {
    return 0;
  }
  const before = { ...ranges, oldEnd: oldAt, newEnd: newAt };
  const after = { ...ranges, oldStart: oldAt + size, newStart: newAt + size };
  return size + matched(old, places, before) + matched(old, places, after);
}

/** How many lines turning `old` into `new` adds and removes, leaving out unchanged ones. */
export function lineChange(old: string, next: string): Change {
  const oldLines = textLines(old);
  const newLines = textLines(next);
  const ranges = { oldStart: 0, oldEnd: oldLines.length, newStart: 0, newEnd: newLines.length };
  const same = matched(oldLines, placesOf(newLines), ranges);
  return [newLines.length - same, oldLines.length - same];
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
