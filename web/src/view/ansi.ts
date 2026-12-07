/**
 * A terminal's colours in a command's output: its SGR escapes read into runs of text, each in its
 * ink, with every other escape (cursor moves, modes, titles, links) left out.
 */

/** A way text is set, beside its colours. */
export type Attribute = "bold" | "dim" | "italic" | "underline";

/** How a run of a terminal's text is drawn: its colours as CSS hex, if set, and its attributes. */
export interface Ink {
  readonly foreground: string | null;
  readonly background: string | null;
  readonly attributes: readonly Attribute[];
}

/** A piece of a terminal's `text`, drawn in its `ink`. */
export interface Run {
  readonly text: string;
  readonly ink: Ink;
}

/** The ink text has before any escape, and after a reset. */
export const PLAIN_INK: Ink = { foreground: null, background: null, attributes: [] };

/** The 16 colours the basic and bright codes name, in the dark theme's tones. */
export const ANSI_COLOURS: readonly string[] = [
  "#15161e",
  "#f7768e",
  "#9ece6a",
  "#e0af68",
  "#7aa2f7",
  "#bb9af7",
  "#7dcfff",
  "#a9b1d6",
  "#414868",
  "#ff899d",
  "#9fe044",
  "#faba4a",
  "#8db0ff",
  "#c7a9ff",
  "#a4daff",
  "#c0caf5",
];

/** The most parameters of one escape read; the rest are ignored. */
const PARAMETER_LIMIT = 64;

const ESC = String.fromCharCode(27);
const BEL = String.fromCharCode(7);

/**
 * A terminal's escapes: a control sequence, `ESC [`, its parameters and its final byte, or the
 * end of the text when it's cut short; an operating system command, `ESC ]`, up to its BEL or
 * `ESC \`; or any other escape, `ESC` and its intermediate and final bytes.
 */
const ESCAPE = new RegExp(
  `${ESC}(?:\\[([0-?]*)[ -/]*([@-~]|$)|\\][^${BEL}${ESC}]*(?:${BEL}|${ESC}\\\\)?|[ -/]*[0-~]?)`,
  "g",
);

/**
 * `text`'s runs: the pieces between its escapes, each in the ink its SGR escapes so far give it,
 * neighbours of the same ink joined; none for empty text. Escapes that aren't SGR, and SGR codes
 * it doesn't know or can't read, are left out.
 */
export function parseAnsi(text: string): Run[] {
  const sequences = [...text.matchAll(ESCAPE)];
  const inks = sequences.reduce<Ink[]>(
    (sofar, sequence) => {
      sofar.push(applyEscape(sofar.at(-1) as Ink, sequence));
      return sofar;
    },
    [PLAIN_INK],
  );
  const starts = [0, ...sequences.map((sequence) => sequence.index + sequence[0].length)];
  const ends = [...sequences.map((sequence) => sequence.index), text.length];
  const runs = starts.map((start, place) => ({
    text: text.slice(start, ends[place]),
    ink: inks[place] as Ink,
  }));
  return joinRuns(runs.filter((run) => run.text !== ""));
}

/** `text` without its escapes. */
export function stripEscapes(text: string): string {
  return text.replace(ESCAPE, "");
}

/** `runs` with neighbours of the same ink joined. */
function joinRuns(runs: readonly Run[]): Run[] {
  return runs.reduce<Run[]>((joined, run) => {
    const last = joined.at(-1);
    if (last !== undefined && isSameInk(last.ink, run.ink)) {
      joined[joined.length - 1] = { text: last.text + run.text, ink: run.ink };
    } else {
      joined.push(run);
    }
    return joined;
  }, []);
}

/** Whether `one` and `other` draw text alike. */
function isSameInk(one: Ink, other: Ink): boolean {
  return (
    one.foreground === other.foreground &&
    one.background === other.background &&
    one.attributes.join() === other.attributes.join()
  );
}

/** `ink` after `sequence`: changed by its codes if it's an SGR escape, else as it was. */
function applyEscape(ink: Ink, sequence: RegExpExecArray | RegExpMatchArray): Ink {
  const [, parameters, final] = sequence;
  if (final !== "m" || parameters === undefined) {
    return ink;
  }
  const codes = parameters
    .split(/[;:]/)
    .slice(0, PARAMETER_LIMIT)
    .map((each) => (each === "" ? 0 : Number(each)));
  return codes.every(Number.isInteger) ? applyCodes(ink, codes) : ink;
}

/** `ink` after the SGR `codes`, in order; a malformed extended colour ends them. */
function applyCodes(ink: Ink, codes: readonly number[]): Ink {
  const [code, ...rest] = codes;
  if (code === undefined) {
    return ink;
  }
  if (code !== 38 && code !== 48) {
    return applyCodes(applyCode(ink, code), rest);
  }
  const extended = readExtendedColour(rest);
  if (extended === null) {
    return ink;
  }
  const [colour, remaining] = extended;
  const next = code === 38 ? { ...ink, foreground: colour } : { ...ink, background: colour };
  return applyCodes(next, remaining);
}

/**
 * The colour an extended code's `parameters` give, `5;n` of the 256 or `2;r;g;b`, and the codes
 * after it; `null` when they're malformed.
 */
function readExtendedColour(parameters: readonly number[]): [string, number[]] | null {
  const [mode, ...rest] = parameters;
  const width = EXTENDED_WIDTHS[mode as number] ?? 0;
  const values = rest.slice(0, width);
  if (!isExtendedColour(values, width)) {
    return null;
  }
  const colour = width === 1 ? findColour256(values[0] as number) : formatHex(values);
  return [colour, rest.slice(width)];
}

/** How many values each mode of extended colour takes: one of the 256, or red, green and blue. */
const EXTENDED_WIDTHS: Readonly<Record<number, number>> = { 5: 1, 2: 3 };

/** Whether `values` are the `width` bytes of an extended colour. */
function isExtendedColour(values: readonly number[], width: number): boolean {
  return width > 0 && values.length === width && values.every(isByte);
}

/** Whether `value` fits in a byte. */
function isByte(value: number): boolean {
  return value >= 0 && value <= 255;
}

/** The levels of the 256 colours' 6×6×6 cube. */
const CUBE_LEVELS = [0, 95, 135, 175, 215, 255];

/** The colour `index` names among the 256: the 16, then the cube, then 24 greys. */
function findColour256(index: number): string {
  if (index < 16) {
    return ANSI_COLOURS[index] as string;
  }
  if (index >= 232) {
    const grey = 8 + 10 * (index - 232);
    return formatHex([grey, grey, grey]);
  }
  const cube = index - 16;
  return formatHex([Math.floor(cube / 36), Math.floor(cube / 6) % 6, cube % 6].map(findCubeLevel));
}

/** The level of the cube's `step`. */
function findCubeLevel(step: number): number {
  return CUBE_LEVELS[step] as number;
}

/** The CSS hex of the red, green and blue `bytes`. */
function formatHex(bytes: readonly number[]): string {
  return `#${bytes.map((byte) => byte.toString(16).padStart(2, "0")).join("")}`;
}

/** `ink` with `attribute` set. */
function addAttribute(attribute: Attribute): (ink: Ink) => Ink {
  return (ink) =>
    ink.attributes.includes(attribute)
      ? ink
      : { ...ink, attributes: [...ink.attributes, attribute] };
}

/** `ink` with `attributes` unset. */
function removeAttributes(...attributes: Attribute[]): (ink: Ink) => Ink {
  return (ink) => ({
    ...ink,
    attributes: ink.attributes.filter((each) => !attributes.includes(each)),
  });
}

/**
 * What the codes of the 16 colours do to an ink: 30 to 37 and 90 to 97 set its foreground, 40 to
 * 47 and 100 to 107 its background.
 */
const COLOUR_CODES: Readonly<Record<number, (ink: Ink) => Ink>> = Object.fromEntries(
  ANSI_COLOURS.flatMap((colour, index) => {
    const base = index < 8 ? 30 + index : 82 + index;
    return [
      [base, (ink: Ink) => ({ ...ink, foreground: colour })],
      [base + 10, (ink: Ink) => ({ ...ink, background: colour })],
    ];
  }),
);

/** What each SGR code but the extended colours' does to an ink. */
const CODES: Readonly<Record<number, (ink: Ink) => Ink>> = {
  ...COLOUR_CODES,
  0: () => PLAIN_INK,
  1: addAttribute("bold"),
  2: addAttribute("dim"),
  3: addAttribute("italic"),
  4: addAttribute("underline"),
  22: removeAttributes("bold", "dim"),
  23: removeAttributes("italic"),
  24: removeAttributes("underline"),
  39: (ink) => ({ ...ink, foreground: null }),
  49: (ink) => ({ ...ink, background: null }),
};

/** `ink` after the SGR `code`: an attribute, a reset, or one of the 16 colours; else unchanged. */
function applyCode(ink: Ink, code: number): Ink {
  const known = CODES[code];
  return known === undefined ? ink : known(ink);
}
