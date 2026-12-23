/** Keys named as the keys table names them, typing, and the binding a key runs among the layers. */

import { type Binding, findBinding, isTyping, nameKey, worksWhileTyping } from "./bindings";

function key(init: KeyboardEventInit): KeyboardEvent {
  return new KeyboardEvent("keydown", { cancelable: true, ...init });
}

test.each<[KeyboardEventInit, string]>([
  [{ key: "j", code: "KeyJ" }, "j"],
  [{ key: "J", code: "KeyJ", shiftKey: true }, "J"],
  [{ key: "Enter" }, "enter"],
  [{ key: "Escape" }, "esc"],
  [{ key: "Tab" }, "tab"],
  [{ key: "Tab", shiftKey: true }, "shift+tab"],
  [{ key: "ArrowDown" }, "down"],
  [{ key: "ArrowUp" }, "up"],
  [{ key: " " }, "space"],
  [{ key: "F5" }, "f5"],
  [{ key: "p", code: "KeyP", ctrlKey: true }, "ctrl+p"],
  [{ key: "∑", code: "KeyW", altKey: true }, "alt+w"],
  [{ key: "W", code: "KeyW", altKey: true, shiftKey: true }, "alt+shift+w"],
  [{ key: "¡", code: "Digit1", altKey: true }, "alt+1"],
  [{ key: "w", code: "KeyW", metaKey: true }, "meta+w"],
  [{ key: "ArrowUp", ctrlKey: true }, "ctrl+up"],
])("the key %j is named %s", (init, name) => {
  expect(nameKey(key(init))).toBe(name);
});

test("typing is in inputs, text areas, selects and editable text, not elsewhere", () => {
  const editable = document.createElement("div");
  Object.defineProperty(editable, "isContentEditable", { value: true });

  expect(isTyping(document.createElement("input"))).toBe(true);
  expect(isTyping(document.createElement("textarea"))).toBe(true);
  expect(isTyping(document.createElement("select"))).toBe(true);
  expect(isTyping(editable)).toBe(true);
  expect(isTyping(document.createElement("button"))).toBe(false);
  expect(isTyping(null)).toBe(false);
});

test("the focused window's binding comes before the app's", () => {
  const focused: Binding = { key: "esc", run: () => {} };
  const app: Binding = { key: "esc", run: () => {} };

  expect(findBinding([[focused], [app]], "esc", false)).toBe(focused);
  expect(findBinding([[], [app]], "esc", false)).toBe(app);
  expect(findBinding([[focused]], "j", false)).toBeNull();
});

test("while typing, only a binding that works in an input is found", () => {
  const plain: Binding = { key: "alt+w", run: () => {} };
  const typed: Binding = { key: "enter", run: () => {}, whileTyping: true };

  expect(findBinding([[plain, typed]], "alt+w", true)).toBeNull();
  expect(findBinding([[plain, typed]], "enter", true)).toBe(typed);
});

test.each([
  ["no whileTyping", {}, false, true],
  ["whileTyping false", { whileTyping: false }, false, true],
  ["whileTyping true", { whileTyping: true }, false, true],
  ["no whileTyping", {}, true, false],
  ["whileTyping false", { whileTyping: false }, true, false],
  ["whileTyping true", { whileTyping: true }, true, true],
])("a binding with %s, while typing is %s, runs: %s", (_case, extra, typing, works) => {
  expect(worksWhileTyping({ key: "enter", run: () => {}, ...extra }, typing)).toBe(works);
});
