/** The detail pane's scroller, which moves its body a line at a time. */

import { render } from "@testing-library/react";
import type { PaneScroller } from "../control/detail-keys";
import { DetailPane } from "./DetailPane";

/** The pane rendered with no rows, and every scroller it hands back, in order. */
function rendered(): { pane: ReturnType<typeof render>; scrollers: (PaneScroller | null)[] } {
  const scrollers: (PaneScroller | null)[] = [];
  const pane = render(
    <DetailPane
      title="Detail"
      note={null}
      rows={[]}
      shows={null}
      selected={false}
      active={false}
      onPane={(scroller) => scrollers.push(scroller)}
      onSelect={() => {}}
      onClose={() => {}}
    />,
  );
  return { pane, scrollers };
}

/** The pane's body and the scroller it hands back. */
function shown(): { body: HTMLElement; scroller: PaneScroller } {
  const { pane, scrollers } = rendered();
  const scroller = scrollers.at(-1);
  if (scroller === undefined || scroller === null) {
    throw new Error("The pane handed back no scroller.");
  }
  return { body: pane.container.querySelector(".detail-body") as HTMLElement, scroller };
}

test("the scroller moves the body by its line height", () => {
  const { body, scroller } = shown();
  body.style.lineHeight = "20px";

  scroller.scrollBy(1);
  scroller.scrollBy(1);
  scroller.scrollBy(-1);

  expect(body.scrollTop).toBe(20);
});

test("the scroller moves the body 16px a line when its line height is unknown", () => {
  const { body, scroller } = shown();

  scroller.scrollBy(1);

  expect(body.scrollTop).toBe(16);
});

test("the pane lets its scroller go when it's removed", () => {
  const { pane, scrollers } = rendered();

  pane.unmount();

  expect(scrollers.at(-1)).toBeNull();
});
