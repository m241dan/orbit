import type { PaneScroller } from "../control/detail-keys";

/** How far a line scrolls a pane when its line height isn't known, in pixels. */
const FALLBACK_LINE = 16;

/** What scrolls `pane` a line at a time, by its line height, or 16px when that's unknown. */
export function bindScroller(pane: HTMLElement): PaneScroller {
  return {
    scrollBy: (lines) => {
      const line = Number.parseFloat(getComputedStyle(pane).lineHeight) || FALLBACK_LINE;
      pane.scrollTop += lines * line;
    },
  };
}
