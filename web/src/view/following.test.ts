/** Following the latest output, and bringing the marked entry into view. */

import { isAtTop, revealedTop } from "./following";

test("only a list scrolled no way down is at its top", () => {
  expect(isAtTop(0)).toBe(true);
  expect(isAtTop(1)).toBe(false);
});

test.each([
  ["above the view", 100, 50, 300, 200, 100],
  ["below the view", 600, 50, 300, 200, 450],
  ["in view", 350, 50, 300, 200, 300],
  ["taller than the view, below it", 600, 500, 300, 200, 600],
])(
  "an item %s is scrolled to as little as it takes",
  (_case, top, height, viewTop, viewHeight, revealed) => {
    expect(revealedTop(top, height, viewTop, viewHeight)).toBe(revealed);
  },
);
