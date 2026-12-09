// @vitest-environment node
/** Keyed titles: words ending with the keys doing them. */

import { wordKeyedTitle } from "./keys";

test("a keyed title ends with its key in brackets", () => {
  expect(wordKeyedTitle("Stop run", "ctrl+s")).toBe("Stop run (ctrl+s)");
});

test("a keyed title keeps a key of several words whole", () => {
  expect(wordKeyedTitle("Delete it?", "y delete · n/esc cancel")).toBe(
    "Delete it? (y delete · n/esc cancel)",
  );
});
