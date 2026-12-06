/** The scroller a pane's widget hands its controller while the pane is shown. */

/** What scrolls a pane, which its widget hands over while it's shown. */
export interface PaneScroller {
  /** Scroll the pane `lines`, a line down for 1 and up for -1. */
  scrollBy(lines: 1 | -1): void;
}

/** The scroller a pane is attached to, scrolling it while there's one and doing nothing else. */
export class HeldScroller {
  #scroller: PaneScroller | null = null;

  /** Scroll the pane through `scroller` from now on; none for `null`, once the pane's gone. */
  readonly attach = (scroller: PaneScroller | null): void => {
    this.#scroller = scroller;
  };

  /** Scroll the pane `by` lines, down for 1 and up for -1, if it's shown. */
  readonly scroll = (by: 1 | -1): void => {
    this.#scroller?.scrollBy(by);
  };
}
