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
