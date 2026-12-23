export interface PaneScroller {
  scrollBy(lines: 1 | -1): void;
}

export class HeldScroller {
  #scroller: PaneScroller | null = null;

  /** Pass `null` once the pane's gone. */
  readonly attach = (scroller: PaneScroller | null): void => {
    this.#scroller = scroller;
  };

  readonly scroll = (by: 1 | -1): void => {
    this.#scroller?.scrollBy(by);
  };
}
