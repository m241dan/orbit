/** What pieces of a conversation read as. */

import { isCollapsible, PROMPT_LINES_SHOWN, startsCollapsed, textLines } from "./transcript";

test("text's lines drop a last newline and the carriage returns before newlines", () => {
  expect(textLines("one\r\ntwo\n")).toEqual(["one", "two"]);
  expect(textLines("")).toEqual([]);
});

test.each([
  ["one line", "one", false, false],
  ["two lines", "one\ntwo", true, false],
  ["15 lines", Array(PROMPT_LINES_SHOWN).fill("x").join("\n"), true, false],
  [
    "16 lines",
    Array(PROMPT_LINES_SHOWN + 1)
      .fill("x")
      .join("\n"),
    true,
    true,
  ],
])(
  "a prompt of %s is collapsible %s and starts collapsed %s",
  (_case, text, collapsible, collapsed) => {
    expect(isCollapsible("toggle", text)).toBe(collapsible);
    expect(startsCollapsed("prompt", text)).toBe(collapsed);
  },
);

test("a tool call or request of several lines isn't collapsible, as it's inspected", () => {
  expect(isCollapsible("inspect", "one\ntwo")).toBe(false);
});

test.each([
  ["empty text", "toggle", "", false],
  ["one line", "toggle", "one", false],
  ["two lines", "toggle", "one\ntwo", true],
  ["a line and a last newline", "toggle", "one\n", true],
  ["two lines inspected", "inspect", "one\ntwo", false],
] as const)("%s chosen to %s is collapsible %s", (_case, action, text, collapsible) => {
  expect(isCollapsible(action, text)).toBe(collapsible);
});

test.each([
  ["a prompt of 15 lines", "prompt", PROMPT_LINES_SHOWN, false],
  ["a prompt of 16 lines", "prompt", PROMPT_LINES_SHOWN + 1, true],
  ["a prompt of 40 lines", "prompt", 40, true],
  ["a tool output of 16 lines", "tool", PROMPT_LINES_SHOWN + 1, true],
  ["a tool output of 2 lines", "tool", 2, true],
  ["a tool output of 1 line", "tool", 1, false],
  ["an error of 2 lines", "error", 2, false],
  ["an agent's message of 2 lines", "assistant", 2, false],
] as const)("%s starts collapsed %s", (_case, kind, lines, collapsed) => {
  expect(startsCollapsed(kind, Array(lines).fill("x").join("\n"))).toBe(collapsed);
});
