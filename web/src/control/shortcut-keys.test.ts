/** The shortcut sheet's controller, apart from the app. */

import type { AppEvent } from "../state/app";
import { ShortcutsControl } from "./shortcut-keys";

/** A controller recording what it dispatches. */
function control(): { shortcuts: ShortcutsControl; events: AppEvent[] } {
  const events: AppEvent[] = [];
  const shortcuts = new ShortcutsControl({ dispatch: (event) => events.push(event) });
  return { shortcuts, events };
}

test("esc closes the sheet, even while typing in its filter box", () => {
  const { shortcuts, events } = control();
  const [binding] = shortcuts.keys();

  expect(binding?.key).toBe("esc");
  expect(binding?.whileTyping).toBe(true);
  binding?.run();
  expect(events).toEqual([{ kind: "shortcutsClosed" }]);
});

test("the sheet binds only esc", () => {
  expect(
    control()
      .shortcuts.keys()
      .map((binding) => binding.key),
  ).toEqual(["esc"]);
});

test("filtering the sheet dispatches the text typed in its filter box", () => {
  const { shortcuts, events } = control();

  shortcuts.filter("esc");

  expect(events).toEqual([{ kind: "shortcutsFiltered", filter: "esc" }]);
});
