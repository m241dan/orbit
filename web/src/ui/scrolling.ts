import type { PaneScroller } from "../control/scroller";

const FALLBACK_LINE = 16;

/** In pixels, or 16 when that's unknown. */
export function measureLineHeight(element: HTMLElement): number {
  return Number.parseFloat(getComputedStyle(element).lineHeight) || FALLBACK_LINE;
}

export function bindScroller(pane: HTMLElement): PaneScroller {
  return {
    scrollBy: (lines) => {
      pane.scrollTop += lines * measureLineHeight(pane);
    },
  };
}
