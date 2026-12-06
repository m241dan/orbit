/** The footer's keys, picked from the bindings in force. */

import { footerKeys } from "./footer";

const run = () => undefined;

test("the footer lists the described bindings, the selected window's first", () => {
  const window = [{ key: "enter", run, description: "Send" }];
  const app = [{ key: "alt+w", run, description: "Workspaces" }];

  expect(footerKeys([window, app])).toEqual([
    { key: "enter", description: "Send" },
    { key: "alt+w", description: "Workspaces" },
  ]);
});

test("the footer leaves out bindings with no description", () => {
  expect(footerKeys([[{ key: "j", run }]])).toEqual([]);
});

test("the footer shows a key only by the binding that runs it", () => {
  const window = [{ key: "tab", run, description: "Detail" }];
  const tabs = [{ key: "tab", run, description: "Next tab" }];

  expect(footerKeys([window, tabs])).toEqual([{ key: "tab", description: "Detail" }]);
});

test("the footer shows each description once, by its first key", () => {
  const keys = [
    { key: "j", run, description: "Down" },
    { key: "down", run, description: "Down" },
  ];

  expect(footerKeys([keys])).toEqual([{ key: "j", description: "Down" }]);
});
