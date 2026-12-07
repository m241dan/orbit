/** A terminal's SGR escapes become styled runs of text, and every other escape is dropped. */

import { ANSI_COLOURS, type Ink, PLAIN_INK, parseAnsi, stripEscapes } from "./ansi";

const ESC = "\u001b";

/** The colour `index` names among the 16. */
function findColour(index: number): string {
  return ANSI_COLOURS[index] as string;
}

/** `ink` with `fields` changed. */
function makeInk(fields: Partial<Ink>): Ink {
  return { ...PLAIN_INK, ...fields };
}

test.each([
  ["plain text", "plain text", [{ text: "plain text", ink: PLAIN_INK }]],
  [
    "red then plain",
    `${ESC}[31mred${ESC}[0m after`,
    [
      { text: "red", ink: makeInk({ foreground: findColour(1) }) },
      { text: " after", ink: PLAIN_INK },
    ],
  ],
  [
    "bold green",
    `${ESC}[1;32mok`,
    [{ text: "ok", ink: makeInk({ foreground: findColour(2), attributes: ["bold"] }) }],
  ],
  ["256 colours", `${ESC}[38;5;196mx`, [{ text: "x", ink: makeInk({ foreground: "#ff0000" }) }]],
  ["truecolour", `${ESC}[38;2;1;2;3mx`, [{ text: "x", ink: makeInk({ foreground: "#010203" }) }]],
  [
    "256-colour backgrounds of the palette and the greys",
    `${ESC}[48;5;9ma${ESC}[48;5;232mb`,
    [
      { text: "a", ink: makeInk({ background: findColour(9) }) },
      { text: "b", ink: makeInk({ background: "#080808" }) },
    ],
  ],
  [
    "bright colours and backgrounds",
    `${ESC}[91;104mx`,
    [{ text: "x", ink: makeInk({ foreground: findColour(9), background: findColour(12) }) }],
  ],
  [
    "a background reset by 49 and a foreground by 39",
    `${ESC}[33;41ma${ESC}[49mb${ESC}[39mc`,
    [
      { text: "a", ink: makeInk({ foreground: findColour(3), background: findColour(1) }) },
      { text: "b", ink: makeInk({ foreground: findColour(3) }) },
      { text: "c", ink: PLAIN_INK },
    ],
  ],
  [
    "dim, italic and underline, each turned off again",
    `${ESC}[2;3;4;4ma${ESC}[22;23mb${ESC}[24mc`,
    [
      { text: "a", ink: makeInk({ attributes: ["dim", "italic", "underline"] }) },
      { text: "b", ink: makeInk({ attributes: ["underline"] }) },
      { text: "c", ink: PLAIN_INK },
    ],
  ],
  ["an empty SGR resets", `${ESC}[1m${ESC}[mx`, [{ text: "x", ink: PLAIN_INK }]],
  ["an unknown code is ignored", `${ESC}[7mx`, [{ text: "x", ink: PLAIN_INK }]],
  ["a cursor move is dropped", `a${ESC}[2Kb`, [{ text: "ab", ink: PLAIN_INK }]],
  ["a private mode is dropped", `${ESC}[?25lx`, [{ text: "x", ink: PLAIN_INK }]],
  ["a private SGR is dropped", `${ESC}[?1mx`, [{ text: "x", ink: PLAIN_INK }]],
  ["a truncated sequence is dropped", `x${ESC}[31`, [{ text: "x", ink: PLAIN_INK }]],
  ["a lone escape is dropped", `x${ESC}`, [{ text: "x", ink: PLAIN_INK }]],
  ["a title is dropped", `${ESC}]0;title\u0007x`, [{ text: "x", ink: PLAIN_INK }]],
  ["a link's ends are dropped", `${ESC}]8;;u${ESC}\\x`, [{ text: "x", ink: PLAIN_INK }]],
  ["a charset switch is dropped", `${ESC}(Bx`, [{ text: "x", ink: PLAIN_INK }]],
  [
    "a malformed extended colour drops the rest of its sequence",
    `${ESC}[38;5;300;1mx${ESC}[48;2;1mx${ESC}[38;9mx`,
    [{ text: "xxx", ink: PLAIN_INK }],
  ],
  ["empty text has no runs", "", []],
] as const)("%s", (_, text, runs) => {
  expect(parseAnsi(text)).toEqual(runs);
});

test("adjacent runs of the same ink join", () => {
  expect(parseAnsi(`a${ESC}[0mb`)).toEqual([{ text: "ab", ink: PLAIN_INK }]);
});

test("plain text leaves out every escape", () => {
  expect(stripEscapes(`${ESC}[31mred${ESC}[0m\n${ESC}[2Kok`)).toBe("red\nok");
});
