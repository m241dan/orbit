/** The scroller a pane's controller holds. */

import { HeldScroller } from "./scroller";

test("a held scroller scrolls through the scroller attached, and nothing once it's let go", () => {
  const held = new HeldScroller();
  const scrolled: number[] = [];
  held.scroll(1);
  held.attach({ scrollBy: (lines) => scrolled.push(lines) });
  held.scroll(1);
  held.scroll(-1);
  held.attach(null);
  held.scroll(1);

  expect(scrolled).toEqual([1, -1]);
});
