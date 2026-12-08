/** An edit's diff is numbered by where its new lines are found in the edited file. */

import { diffNumbers, editedSnippet } from "./diffNumbers";
import { EDIT_SEPARATOR, lineDiff } from "./diffs";

const HEADER =
  "The file /src/a.py has been updated. Here's the result of running `cat -n` on a snippet " +
  "of the edited file:";
const ARROW_RESULT = `${HEADER}\n   153→def go():\n   154→    x = 2\n   155→    return x\n   156→`;
const TAB_RESULT = `${HEADER}\n   153\tdef go():\n   154\t    x = 2\n   155\t    return x\n   156\t`;

test("a snippet is read with arrows", () => {
  expect(editedSnippet(ARROW_RESULT)).toEqual([
    [153, "def go():"],
    [154, "    x = 2"],
    [155, "    return x"],
    [156, ""],
  ]);
});

test("a snippet is read with tabs", () => {
  expect(editedSnippet(TAB_RESULT)).toEqual(editedSnippet(ARROW_RESULT));
});

test("a snippet line holding a form feed stays one line", () => {
  expect(editedSnippet(`${HEADER}\n     7→a\fb\n     8→c`)).toEqual([
    [7, "a\fb"],
    [8, "c"],
  ]);
});

test("an edit is numbered from where its new lines are found", () => {
  const lines = lineDiff("    x = 1\n    return x", "    x = 2\n    return x");

  expect(diffNumbers("Edit", lines, TAB_RESULT)).toEqual([154, 154, 155]);
});

test("removed lines are numbered in the old file and the others in the new", () => {
  const lines = lineDiff("a\nb\nc\nd", "a\nX\nd");

  expect(lines).toEqual([" a", "-b", "-c", "+X", " d"]);
  expect(diffNumbers("Edit", lines, `${HEADER}\n    10→a\n    11→X\n    12→d`)).toEqual([
    10, 11, 12, 11, 12,
  ]);
});

const RESULT = (lines: string) => `${HEADER}\n${lines}`;

test.each([
  ["new lines not found", "x = 1", "x = 3", ARROW_RESULT, [null, null]],
  [
    "new lines running past the snippet",
    "",
    "    return x\n\nmore",
    ARROW_RESULT,
    [null, null, null],
  ],
  [
    "new lines found twice",
    "x",
    "x\ny",
    RESULT("     1→x\n     2→y\n     3→x\n     4→y"),
    [null, null],
  ],
  [
    "the following lines deciding the place",
    "x",
    "x\nz",
    RESULT("     1→x\n     2→y\n     3→x\n     4→z"),
    [3, 4],
  ],
  [
    "an edit starting and ending mid-line",
    "bar(a,\n        b",
    "foo(a,\n        b",
    RESULT("     4→def f(a, b):\n     5→    y = foo(a,\n     6→        b)\n     7→"),
    [5, 5, 6],
  ],
  [
    "an edit also fitting mid-line elsewhere",
    "q\ny",
    "x\ny",
    RESULT("     1→x\n     2→y\n     3→ax\n     4→y"),
    [null, null, null],
  ],
  [
    "middle lines that must equal whole lines",
    "q",
    "a\nb\nc",
    RESULT("     1→a\n     2→xbx\n     3→c\n     4→za\n     5→b\n     6→c"),
    [4, 4, 5, 6],
  ],
  [
    "a first line that must end its line",
    "q",
    "a\nb",
    RESULT("     1→xay\n     2→b\n     3→a\n     4→b"),
    [3, 3, 4],
  ],
  [
    "a last line that must start its line",
    "q",
    "a\nb",
    RESULT("     1→a\n     2→xby\n     3→a\n     4→b"),
    [3, 3, 4],
  ],
  [
    "one line also inside another line",
    "x)",
    ")",
    RESULT("     1→def f(x):\n     2→    f(x)\n     3→)"),
    [null, null],
  ],
  ["one line inside a line", "1", "= 2", ARROW_RESULT, [154, 154]],
  ["an empty new line fitting every line", "x", "\n", ARROW_RESULT, [null, null]],
  ["lines not numbered one after another", "x", "x\nz", RESULT("     1→x\n     5→z"), [null, null]],
  ["everything removed", "x", "", ARROW_RESULT, [null]],
  ["output without a snippet", "x", "def go():", "Updated.", [null, null]],
])("an edit with %s is numbered %#", (_, old, next, output, numbers) => {
  expect(diffNumbers("Edit", lineDiff(old, next), output)).toEqual(numbers);
});

test("a multi-edit numbers each edit it finds", () => {
  const lines = [...lineDiff("x", "def go():"), EDIT_SEPARATOR, ...lineDiff("y", "missing")];

  expect(diffNumbers("MultiEdit", lines, ARROW_RESULT)).toEqual([null, 153, null, null, null]);
});

test("a multi-edit leaves every edit's removed lines unnumbered", () => {
  const result = `${HEADER}\n    10→one\n    11→two\n    51→keep\n    52→fresh\n`;
  const lines = ["-old", "+one", "+two", EDIT_SEPARATOR, " keep", "-gone", "+fresh"];

  expect(diffNumbers("MultiEdit", lines, result)).toEqual([null, 10, 11, null, 51, null, 52]);
});

test("a multi-edit leaves the first edit's removed lines unnumbered when a later one is above", () => {
  const result = `${HEADER}\n    10→a\n    11→b\n    12→c\n    53→fresh\n`;
  const lines = ["-gone", "+fresh", EDIT_SEPARATOR, "+a", "+b", "+c"];

  expect(diffNumbers("MultiEdit", lines, result)).toEqual([null, 53, null, 10, 11, 12]);
});

test("a multi-edit with one edit is numbered like an edit", () => {
  const lines = ["-gone", "+fresh"];

  expect(diffNumbers("MultiEdit", lines, `${HEADER}\n    53→fresh\n`)).toEqual([53, 53]);
});

test("a write is numbered from one", () => {
  expect(diffNumbers("Write", ["+a", "+b"], "Created.")).toEqual([1, 2]);
});
