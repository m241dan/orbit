import { EDIT_SEPARATOR } from "./diffs";
import { textLines } from "./transcript";

export const NUMBERED_LINE = /^ *(\d+)(?:→|\t)([^\n]*)$/;

type Snippet = readonly (readonly [number, string])[];

export function editedSnippet(output: string): [number, string][] {
  return textLines(output).flatMap((line) => {
    const match = NUMBERED_LINE.exec(line);
    return match === null ? [] : [[Number(match[1]), String(match[2])] as [number, string]];
  });
}

export interface NumberedEdit {
  readonly lines: readonly string[];
  readonly start: number | null;
  readonly numbers: readonly (number | null)[];
}

/**
 * A removed line is numbered in the old file, the others in the new; `null` for lines it can't
 * be sure of, and for a multi-edit's removed lines, which its other edits may have moved.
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

export function diffNumbers(
  name: string,
  lines: readonly string[],
  output: string,
): (number | null)[] {
  return numberEdits(name, lines, output).flatMap((edit, index) =>
    index ? [null, ...edit.numbers] : [...edit.numbers],
  );
}

function forgetRemoved(
  edit: readonly string[],
  numbers: readonly (number | null)[],
): (number | null)[] {
  return numbers.map((number, index) => ((edit[index] as string).startsWith("-") ? null : number));
}

function splitEdits(lines: readonly string[]): string[][] {
  const cuts = lines.flatMap((line, index) => (line === EDIT_SEPARATOR ? [index] : []));
  const ends = [...cuts, lines.length];
  return [0, ...cuts.map((cut) => cut + 1)].map((start, index) => lines.slice(start, ends[index]));
}

function findStart(snippet: Snippet, fresh: readonly string[]): number | null {
  const starts = snippet.flatMap(([number], index) =>
    isFound(snippet.slice(index), fresh) ? [number] : [],
  );
  return fresh.length > 0 && starts.length === 1 ? (starts[0] as number) : null;
}

function isFound(snippet: Snippet, fresh: readonly string[]): boolean {
  if (snippet.length < fresh.length) {
    return false;
  }
  const first = (snippet[0] as readonly [number, string])[0];
  return snippet
    .slice(0, fresh.length)
    .every(([number, line], offset) => number === first + offset && fits(line, offset, fresh));
}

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

function numbered(lines: readonly string[], start: number | null): (number | null)[] {
  if (start === null) {
    return lines.map(() => null);
  }
  const runningOldAndNewCounts = lines.reduce<[number, number][]>((totals, line) => {
    const [old, fresh] = totals.at(-1) ?? [0, 0];
    totals.push([old + (line.startsWith("+") ? 0 : 1), fresh + (line.startsWith("-") ? 0 : 1)]);
    return totals;
  }, []);
  return lines.map((line, index) => {
    const [old, fresh] = runningOldAndNewCounts[index] as [number, number];
    return start + (line.startsWith("-") ? old : fresh) - 1;
  });
}
