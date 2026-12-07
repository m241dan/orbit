import type { PaneScroller } from "../control/scroller";

/** How far a line scrolls a pane when its line height isn't known, in pixels. */
const FALLBACK_LINE = 16;

/** The line height of `element`'s text, in pixels, or 16 when that's unknown. */
export function measureLineHeight(element: HTMLElement): number {
  return Number.parseFloat(getComputedStyle(element).lineHeight) || FALLBACK_LINE;
}

/** What scrolls `pane` a line at a time, by its line height, or 16px when that's unknown. */
export function bindScroller(pane: HTMLElement): PaneScroller {
  return {
    scrollBy: (lines) => {
      pane.scrollTop += lines * measureLineHeight(pane);
    },
  };
}
