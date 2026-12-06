/** The footer's keys, picked from the bindings in force. */

import { listFooterKeys, worksWhileTyping } from "./footer";

const run = () => undefined;

test("the footer lists the described bindings, the selected window's first", () => {
  const window = [{ key: "enter", run, description: "Send" }];
  const app = [{ key: "alt+w", run, description: "Workspaces" }];

  expect(listFooterKeys([window, app], false)).toEqual([
    { key: "enter", description: "Send" },
    { key: "alt+w", description: "Workspaces" },
  ]);
});

test("the footer leaves out bindings with no description", () => {
  const keys = [{ key: "j", run }];

  expect(listFooterKeys([keys], false)).toEqual([]);
});

test("the footer shows a key only by the binding that runs it", () => {
  const window = [{ key: "tab", run, description: "Detail" }];
  const tabs = [{ key: "tab", run, description: "Next tab" }];

  expect(listFooterKeys([window, tabs], false)).toEqual([{ key: "tab", description: "Detail" }]);
});

test("the footer shows each description once, by its first key", () => {
  const keys = [
    { key: "j", run, description: "Down" },
    { key: "down", run, description: "Down" },
  ];

  expect(listFooterKeys([keys], false)).toEqual([{ key: "j", description: "Down" }]);
});

const PROMPT = [
  { key: "enter", run, whileTyping: true, description: "Send" },
  { key: "shift+enter", run, whileTyping: true },
  { key: "esc", run, whileTyping: true, description: "Stop typing" },
  { key: "i", run, description: "Type" },
];
const APP = [
  { key: "tab", run, description: "Next tab" },
  { key: "t", run, description: "Thinking" },
];

test.each([
  [false, ["enter Send", "esc Stop typing", "i Type", "tab Next tab", "t Thinking"]],
  [true, ["enter Send", "esc Stop typing"]],
])("while typing is %s, the footer lists the keys that run", (typing, shown) => {
  const keys = listFooterKeys([PROMPT, APP], typing);

  expect(keys.map(({ key, description }) => `${key} ${description}`)).toEqual(shown);
});

test("while typing, a key the window binds only outside an input leaves the app's to show", () => {
  const window = [{ key: "esc", run, description: "Leave" }];
  const app = [{ key: "esc", run, whileTyping: true, description: "Stop typing" }];

  expect(listFooterKeys([window, app], true)).toEqual([{ key: "esc", description: "Stop typing" }]);
});

test.each([
  ["no whileTyping", {}, false, true],
  ["whileTyping false", { whileTyping: false }, false, true],
  ["whileTyping true", { whileTyping: true }, false, true],
  ["no whileTyping", {}, true, false],
  ["whileTyping false", { whileTyping: false }, true, false],
  ["whileTyping true", { whileTyping: true }, true, true],
])("a binding with %s, while typing is %s, runs: %s", (_case, extra, typing, works) => {
  expect(worksWhileTyping({ key: "enter", ...extra }, typing)).toBe(works);
});
