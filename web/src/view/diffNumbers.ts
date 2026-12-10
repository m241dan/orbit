/**
 * Best-effort line numbers for the diff of an edit, ported from `orbit.tui.view.diff_numbers`:
 * found in the snippet of the edited file that its result shows, never a number that may be
 * wrong. Unlike the TUI's, a removed line is numbered too, by its place in the old file, but
 * only in a single edit: a multi-edit's edits may lie anywhere in the file and the snippet shows
 * it after every edit, so any of them may have moved the lines another removed.
 */

import { EDIT_SEPARATOR } from "./diffs";
import { textLines } from "./transcript";

/** A line of Claude Code's numbered output: its line number, an arrow or a tab, then the line. */
export const NUMBERED_LINE = /^ *(\d+)(?:→|\t)([^\n]*)$/;

/** Lines of a file by their numbers, in order. */
type Snippet = readonly (readonly [number, string])[];

/** The numbered lines of the edited file that an edit's `output` shows, with their numbers. */
export function editedSnippet(output: string): [number, string][] {
  return textLines(output).flatMap((line) => {
    const match = NUMBERED_LINE.exec(line);
    return match === null ? [] : [[Number(match[1]), String(match[2])] as [number, string]];
  });
}

/**
 * An edit of a diff: its `lines`, the line number its first line is at if it's sure, `start`,
 * and the number of each of its lines, as `diffNumbers` gives them.
 */
export interface NumberedEdit {
  readonly lines: readonly string[];
  readonly start: number | null;
  readonly numbers: readonly (number | null)[];
}

/**
 * Each edit of `lines`, the diff a call to the tool `name` made, split at their separators and
 * numbered as its `output` shows them: a removed line's in the old file, the others' in the new;
 * `null` for a multi-edit's removed lines and those it can't be sure of.
 */
export function numberEdits(
  name: string,
  lines: readonly string[],
  output: string,
): NumberedEdit[] {
  if (name === "Write") {
    return [{ lines, start: 1, numbers: numbered(lines, 1) }];
  }
  const snippet = editedSnippet(output);
  const edits = splitEdits(lines);
  return edits.map((edit) => {
    const kept = edit.filter((line) => !line.startsWith("-")).map((line) => line.slice(1));
    const start = findStart(snippet, kept);
    const numbers = numbered(edit, start);
    return {
      lines: edit,
      start,
      numbers: edits.length > 1 ? forgetRemoved(edit, numbers) : numbers,
    };
  });
}

/**
 * The line number of each of `lines`, the diff a call to the tool `name` made, as its `output`
 * shows them: a removed line's in the old file, the others' in the new; `null` for the lines
 * between edits, a multi-edit's removed lines and those it can't be sure of.
 */
export function diffNumbers(
  name: string,
  lines: readonly string[],
  output: string,
): (number | null)[] {
  return numberEdits(name, lines, output).flatMap((edit, index) =>
    index ? [null, ...edit.numbers] : [...edit.numbers],
  );
}

/** The `numbers` of `edit`'s lines, with its removed lines' left out as `null`. */
function forgetRemoved(
  edit: readonly string[],
  numbers: readonly (number | null)[],
): (number | null)[] {
  return numbers.map((number, index) => ((edit[index] as string).startsWith("-") ? null : number));
}

/** The diffs of each edit in `lines`, split at their separators. */
function splitEdits(lines: readonly string[]): string[][] {
  const cuts = lines.flatMap((line, index) => (line === EDIT_SEPARATOR ? [index] : []));
  const ends = [...cuts, lines.length];
  return [0, ...cuts.map((cut) => cut + 1)].map((start, index) => lines.slice(start, ends[index]));
}

/** The line number at which the `fresh` lines fit in `snippet`, if they do in just one place. */
function findStart(snippet: Snippet, fresh: readonly string[]): number | null {
  const starts = snippet.flatMap(([number], index) =>
    isFound(snippet.slice(index), fresh) ? [number] : [],
  );
  return fresh.length > 0 && starts.length === 1 ? (starts[0] as number) : null;
}

/** Whether the `fresh` lines fit the start of `snippet`, numbered one after another. */
function isFound(snippet: Snippet, fresh: readonly string[]): boolean {
  if (snippet.length < fresh.length) {
    return false;
  }
  const first = (snippet[0] as readonly [number, string])[0];
  return snippet
    .slice(0, fresh.length)
    .every(([number, line], offset) => number === first + offset && fits(line, offset, fresh));
}

/**
 * Whether the `fresh` line at `offset` could be in the file's `line`: an edit's text may start
 * and end mid-line, so the first may be a line's tail and the last its head.
 */
function fits(line: string, offset: number, fresh: readonly string[]): boolean {
  const part = fresh[offset] as string;
  if (fresh.length === 1) {
    return line.includes(part);
  }
  if (offset === 0) {
    return line.endsWith(part);
  }
  if (offset === fresh.length - 1) {
    return line.startsWith(part);
  }
  return line === part;
}

/**
 * The numbers of `lines`, counting from `start`: the removed ones among the old file's lines, the
 * rest among the new file's; all `null` without it.
 */
function numbered(lines: readonly string[], start: number | null): (number | null)[] {
  if (start === null) {
    return lines.map(() => null);
  }
  // How many lines each file has up to each line, counted as one running total: [old, new].
  const counts = lines.reduce<[number, number][]>((totals, line) => {
    const [old, fresh] = totals.at(-1) ?? [0, 0];
    totals.push([old + (line.startsWith("+") ? 0 : 1), fresh + (line.startsWith("-") ? 0 : 1)]);
    return totals;
  }, []);
  return lines.map((line, index) => {
    const [old, fresh] = counts[index] as [number, number];
    return start + (line.startsWith("-") ? old : fresh) - 1;
  });
}
