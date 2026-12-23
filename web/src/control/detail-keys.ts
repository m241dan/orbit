import type { Clipboard } from "../link/clipboard";
import type { Clock, Timer } from "../link/clock";
import { type AppEvent, type AppState, findDetailCall } from "../state/app";
import { copiedNote, copyFailedNote, detailCopy } from "../view/detail";
import type { Binding } from "./bindings";
import { bindMoves } from "./moves";
import { HeldScroller } from "./scroller";

export const COPY_NOTE_DELAY = 2000;

export const COPY_DETAIL_KEY = "y";

export const CLOSE_DETAIL_KEY = "esc";

export interface DetailDeps {
  readonly dispatch: (event: AppEvent) => void;
  readonly clipboard: Clipboard;
  readonly clock: Clock;
}

export class DetailPaneControl {
  readonly #deps: DetailDeps;
  readonly #scroller = new HeldScroller();
  #timer: Timer | null = null;

  constructor(deps: DetailDeps) {
    this.#deps = deps;
  }

  readonly attach = this.#scroller.attach;

  readonly select = (): void => {
    this.#deps.dispatch({ kind: "windowSelected", window: "detail" });
  };

  readonly close = (): void => {
    this.#deps.dispatch({ kind: "detailClosed" });
  };

  scroll(by: 1 | -1): void {
    this.#scroller.scroll(by);
  }

  copy(state: AppState): void {
    const text = detailCopy(findDetailCall(state));
    if (text === null) {
      return;
    }
    this.#deps.clipboard.writeText(text).then(
      () => this.#note(copiedNote(text)),
      (error: unknown) => this.#note(copyFailedNote(error)),
    );
  }

  #note(note: string): void {
    const { dispatch, clock } = this.#deps;
    this.#timer?.cancel();
    dispatch({ kind: "detailNoted", note });
    this.#timer = clock.after(COPY_NOTE_DELAY, () => dispatch({ kind: "detailNoted", note: null }));
  }

  keys(state: AppState): Binding[] {
    if (state.selected === "prompt" || state.detail.kind === "closed") {
      return [];
    }
    const copy = { key: COPY_DETAIL_KEY, run: () => this.copy(state), description: "Copy" };
    if (state.selected === "conversation") {
      return [copy, ...this.#fromConversation(state)];
    }
    return [copy, ...this.#onPane(state.detail.focus === "active")];
  }

  #fromConversation(state: AppState): Binding[] {
    const dispatch = this.#deps.dispatch;
    const keys: Binding[] = [
      { key: "J", run: () => this.scroll(1) },
      { key: "K", run: () => this.scroll(-1) },
      { key: "tab", run: () => dispatch({ kind: "detailActivated" }), description: "Detail" },
    ];
    const select = { key: "j", run: this.select };
    return state.browsing.focus === "active" ? keys : [...keys, select];
  }

  #onPane(active: boolean): Binding[] {
    const dispatch = this.#deps.dispatch;
    const escaped = () => dispatch({ kind: "detailEscaped" });
    if (active) {
      const leave = { key: "esc", run: escaped, description: "Leave" };
      return [...bindMoves(this.#scroller.scroll, "letters"), leave];
    }
    return [
      { key: "enter", run: () => dispatch({ kind: "detailActivated" }), description: "Scroll" },
      { key: "k", run: () => dispatch({ kind: "windowSelected", window: "conversation" }) },
      { key: CLOSE_DETAIL_KEY, run: escaped, description: "Close" },
    ];
  }
}
