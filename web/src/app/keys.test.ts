/** Keys pressed on the page running the bindings they name. */

import { pressKey } from "./keys";

function key(init: KeyboardEventInit): KeyboardEvent {
  return new KeyboardEvent("keydown", { cancelable: true, ...init });
}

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
