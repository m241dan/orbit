/** Keys named as the TUI names them, and the bindings they run. */

import type { Binding } from "../control/bindings";
import { findBinding, isTyping, keyName, pressKey } from "./keys";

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
  expect(keyName(key(init))).toBe(name);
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

test("a key bound runs its binding and keeps the browser from acting on it", () => {
  const run = vi.fn();
  const event = key({ key: "j", code: "KeyJ" });

  expect(pressKey(event, [[{ key: "j", run }]])).toBe(true);

  expect(run).toHaveBeenCalled();
  expect(event.defaultPrevented).toBe(true);
});

test("a key not bound, or handled already, runs nothing and is left to the browser", () => {
  const run = vi.fn();
  const unbound = key({ key: "x", code: "KeyX" });
  const handled = key({ key: "j", code: "KeyJ" });
  handled.preventDefault();

  expect(pressKey(unbound, [[{ key: "j", run }]])).toBe(false);
  expect(pressKey(handled, [[{ key: "j", run }]])).toBe(false);

  expect(run).not.toHaveBeenCalled();
  expect(unbound.defaultPrevented).toBe(false);
});

test.each<[string, KeyboardEventInit]>([
  ["isComposing", { key: "Enter", isComposing: true }],
  ["keyCode 229", { key: "Enter", keyCode: 229 }],
])("an enter confirming an IME conversion (%s) runs nothing and is left to the IME", (_, init) => {
  const run = vi.fn();
  const event = key(init);

  expect(pressKey(event, [[{ key: "enter", run, whileTyping: true }]])).toBe(false);

  expect(run).not.toHaveBeenCalled();
  expect(event.defaultPrevented).toBe(false);
});
