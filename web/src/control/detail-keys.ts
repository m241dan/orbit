import type { Clipboard } from "../link/clipboard";
import type { Clock, Timer } from "../link/clock";
import { type AppEvent, type AppState, findDetailCall } from "../state/app";
import { copiedNote, copyFailedNote, detailCopy } from "../view/detail";
import type { Binding } from "./bindings";
import { HeldScroller } from "./scroller";

export const COPY_NOTE_DELAY = 2000;

export const COPY_DETAIL_KEY = "y";

export interface DetailDeps {
  readonly dispatch: (event: AppEvent) => void;
  readonly clipboard: Clipboard;
  readonly clock: Clock;
  readonly read: () => AppState;
}

export class DetailPaneControl {
  readonly #deps: DetailDeps;
  readonly #scroller = new HeldScroller();
  #timer: Timer | null = null;

  constructor(deps: DetailDeps) {
    this.#deps = deps;
  }

  readonly attach = this.#scroller.attach;

  readonly close = (): void => {
    this.#deps.dispatch({ kind: "detailClosed" });
  };

  scroll(by: 1 | -1): void {
    this.#scroller.scroll(by);
  }

  readonly copy = (): void => {
    const text = detailCopy(findDetailCall(this.#deps.read()));
    if (text === null) {
      return;
    }
    this.#deps.clipboard.writeText(text).then(
      () => this.#note(copiedNote(text)),
      (error: unknown) => this.#note(copyFailedNote(error)),
    );
  };

  #note(note: string): void {
    const { dispatch, clock } = this.#deps;
    this.#timer?.cancel();
    dispatch({ kind: "detailNoted", note });
    this.#timer = clock.after(COPY_NOTE_DELAY, () => dispatch({ kind: "detailNoted", note: null }));
  }

  keys(): Binding[] {
    if (this.#deps.read().detail.kind === "closed") {
      return [];
    }
    return [
      { key: COPY_DETAIL_KEY, run: this.copy, description: "Copy" },
      { key: "J", run: () => this.scroll(1) },
      { key: "K", run: () => this.scroll(-1) },
    ];
  }
}
