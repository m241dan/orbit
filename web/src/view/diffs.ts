import { textLines } from "./transcript";

export type Arguments = Readonly<Record<string, unknown>>;

export type Change = readonly [added: number, removed: number];

type Block = readonly [oldStart: number, newStart: number, size: number];

function indexPlaces(lines: readonly string[]): ReadonlyMap<string, readonly number[]> {
  return lines.reduce(
    (places, line, index) => places.set(line, [...(places.get(line) ?? []), index]),
    new Map<string, number[]>(),
  );
}

interface Ranges {
  readonly oldStart: number;
  readonly oldEnd: number;
  readonly newStart: number;
  readonly newEnd: number;
}

function runsEndingAt(
  runs: ReadonlyMap<number, number>,
  places: readonly number[],
  ranges: Ranges,
): Map<number, number> {
  const inRange = places.filter((place) => place >= ranges.newStart && place < ranges.newEnd);
  return new Map(inRange.map((place) => [place, (runs.get(place - 1) ?? 0) + 1]));
}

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

function findBlocks(oldLines: readonly string[], newLines: readonly string[]): Block[] {
  const ranges = { oldStart: 0, oldEnd: oldLines.length, newStart: 0, newEnd: newLines.length };
  return matchingBlocks(oldLines, indexPlaces(newLines), ranges);
}

/** Lines match as Python's `difflib.SequenceMatcher` matches them, with no junk. */
export function lineChange(old: string, next: string): Change {
  const oldLines = textLines(old);
  const newLines = textLines(next);
  const same = findBlocks(oldLines, newLines).reduce((sum, [, , size]) => sum + size, 0);
  return [newLines.length - same, oldLines.length - same];
}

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

function blockEnd([oldAt, newAt, size]: Block): readonly [number, number] {
  return [oldAt + size, newAt + size];
}

function editChange(edit: unknown): Change | null {
  if (typeof edit !== "object" || edit === null) {
    return null;
  }
  const { old_string: old, new_string: next } = edit as Arguments;
  return typeof old === "string" && typeof next === "string" ? lineChange(old, next) : null;
}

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

function writeChange(content: unknown): Change | null {
  return typeof content === "string" ? [textLines(content).length, 0] : null;
}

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

export const EDIT_SEPARATOR = "⋯";

export interface FileDiff {
  readonly path: string;
  readonly lines: readonly string[];
}

function editDiff(edit: unknown): string[] | null {
  if (typeof edit !== "object" || edit === null) {
    return null;
  }
  const { old_string: old, new_string: next } = edit as Arguments;
  return typeof old === "string" && typeof next === "string" ? lineDiff(old, next) : null;
}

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

function writeDiff(content: unknown): string[] | null {
  return typeof content === "string" ? textLines(content).map((line) => `+${line}`) : null;
}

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

export function fileDiff(name: string, args: Arguments): FileDiff | null {
  const path = args.file_path;
  const lines = typeof path === "string" ? diffLines(name, args) : null;
  return lines === null ? null : { path: path as string, lines };
}
