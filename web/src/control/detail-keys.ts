/**
 * The conversation's detail pane, as the TUI's `DetailPane` and the conversation's keys for it
 * work: scrolling it, copying its call, and moving between it and the conversation.
 */

import type { Clipboard } from "../link/clipboard";
import type { Clock, Timer } from "../link/clock";
import { type AppEvent, type AppState, detailCall } from "../state/app";
import { copiedNote, detailCopy } from "../view/detail";
import type { Binding } from "./bindings";

/** How long the pane says it copied, or why it couldn't, in milliseconds. */
export const COPY_NOTE_DELAY = 2000;

/** How far a key scrolls the pane when its line height isn't known, in pixels. */
const FALLBACK_LINE = 16;

/** What the detail pane reaches: the app's state, the clipboard, and the clock its notes wait on. */
export interface DetailDeps {
  readonly dispatch: (event: AppEvent) => void;
  readonly clipboard: Clipboard;
  readonly clock: Clock;
}

/**
 * The detail pane through `deps`: its keys, from the conversation and on the pane, scrolling the
 * pane element it's attached to, and copying its call to the clipboard.
 */
export class DetailPaneControl {
  readonly #deps: DetailDeps;
  #pane: HTMLElement | null = null;
  #timer: Timer | null = null;

  constructor(deps: DetailDeps) {
    this.#deps = deps;
  }

  /** Scroll `pane`, the pane's element, from now on; none for `null`, as a ref callback is told. */
  readonly attach = (pane: HTMLElement | null): void => {
    this.#pane = pane;
  };

  /** Select the pane, as a click on it does. */
  readonly select = (): void => {
    this.#deps.dispatch({ kind: "windowSelected", window: "detail" });
  };

  /** Close the pane, as its close button does. */
  readonly close = (): void => {
    this.#deps.dispatch({ kind: "detailClosed" });
  };

  /** Scroll the pane `by` lines, down for 1 and up for -1, if it's shown. */
  scroll(by: 1 | -1): void {
    const pane = this.#pane;
    if (pane !== null) {
      const line = Number.parseFloat(getComputedStyle(pane).lineHeight) || FALLBACK_LINE;
      pane.scrollTop += by * line;
    }
  }

  /**
   * Copy the whole of the call the pane shows in `state` to the clipboard, if it shows one,
   * saying briefly that it did, or why the browser refused.
   */
  copy(state: AppState): void {
    const text = detailCopy(detailCall(state));
    if (text === null) {
      return;
    }
    this.#deps.clipboard.writeText(text).then(
      () => this.#note(copiedNote(text)),
      (error: unknown) => this.#note(`Couldn't copy: ${String(error)}`),
    );
  }

  /** Have the pane say `note`, until it's said for a while or another note takes its place. */
  #note(note: string): void {
    const { dispatch, clock } = this.#deps;
    this.#timer?.cancel();
    dispatch({ kind: "detailNoted", note });
    this.#timer = clock.after(COPY_NOTE_DELAY, () => dispatch({ kind: "detailNoted", note: null }));
  }

  /**
   * The keys the open pane binds in `state`, viewing a session with no picker open: with the
   * conversation selected, `J`/`K` scroll it, `y` copies, `tab` activates it, and `j` selects it
   * while the conversation isn't active; with the pane selected, `y` copies, and while it's
   * active `j`/`k` scroll it and `esc` leaves it, else `enter` activates it, `k` goes back to the
   * conversation and `esc` closes it.
   */
  keys(state: AppState): Binding[] {
    const picking = state.picker.kind === "open" || state.sessions.kind === "open";
    if (picking || state.place.session === null || state.detail.kind === "closed") {
      return [];
    }
    const copy = { key: "y", run: () => this.copy(state) };
    if (state.selected === "conversation") {
      return [copy, ...this.#fromConversation(state)];
    }
    return [copy, ...this.#onPane(state.detail.focus === "active")];
  }

  /** The pane's keys from the conversation in `state`. */
  #fromConversation(state: AppState): Binding[] {
    const dispatch = this.#deps.dispatch;
    const keys: Binding[] = [
      { key: "J", run: () => this.scroll(1) },
      { key: "K", run: () => this.scroll(-1) },
      { key: "tab", run: () => dispatch({ kind: "detailActivated" }) },
    ];
    const select = { key: "j", run: this.select };
    return state.browsing.focus === "active" ? keys : [...keys, select];
  }

  /** The pane's keys on it, while it's `active` or not. */
  #onPane(active: boolean): Binding[] {
    const dispatch = this.#deps.dispatch;
    const leave = { key: "esc", run: () => dispatch({ kind: "detailEscaped" }) };
    if (active) {
      return [
        { key: "j", run: () => this.scroll(1) },
        { key: "k", run: () => this.scroll(-1) },
        leave,
      ];
    }
    return [
      { key: "enter", run: () => dispatch({ kind: "detailActivated" }) },
      { key: "k", run: () => dispatch({ kind: "windowSelected", window: "conversation" }) },
      leave,
    ];
  }
}
