/**
 * The task list, as the TUI's `TaskList` and `ReasonScreen` work: the keys it binds while it's
 * selected, what clicking and scrolling it do, and the modal saying why a task ended.
 */

import { type AppEvent, type AppState, isPicking } from "../state/app";
import type { Binding } from "./bindings";
import type { PaneScroller } from "./detail-keys";

/**
 * The task list through `dispatch`: its keys, its rows clicked, its scrolling, and the "why it
 * ended" modal's keys, scrolling the modal through the scroller it's attached to.
 */
export class TaskListControl {
  readonly #dispatch: (event: AppEvent) => void;
  #scroller: PaneScroller | null = null;

  constructor(dispatch: (event: AppEvent) => void) {
    this.#dispatch = dispatch;
  }

  /** Scroll the why modal through `scroller` from now on; none for `null`, once it's gone. */
  readonly attach = (scroller: PaneScroller | null): void => {
    this.#scroller = scroller;
  };

  /** Select the task list, as a click on it does. */
  readonly select = (): void => {
    this.#dispatch({ kind: "windowSelected", window: "tasks" });
  };

  /** Highlight the task `id`, holding the list, as a click on its row does. */
  readonly click = (id: string): void => {
    this.#dispatch({ kind: "taskClicked", id });
  };

  /** Hold the list where the user scrolled it. */
  readonly hold = (): void => {
    this.#dispatch({ kind: "taskListHeld" });
  };

  /**
   * The keys bound in `state`: the why modal's while it shows; else, with the task list selected,
   * viewing a session and no picker open, `enter` activates and holds it, and `esc` lets go of it
   * while it's held; while it's active `j`/`k` move its highlight, `f` shows why the highlighted
   * task ended, `L` narrows it to the next lane, and `esc` leaves it, still held.
   */
  keys(state: AppState): Binding[] {
    if (state.why !== null) {
      return this.#whyKeys();
    }
    if (isPicking(state) || state.place.session === null || state.selected !== "tasks") {
      return [];
    }
    const list = state.taskList;
    if (list.focus === "active") {
      return this.#activeKeys();
    }
    const enter = { key: "enter", run: () => this.#dispatch({ kind: "taskListEntered" }) };
    const follow = { key: "esc", run: () => this.#dispatch({ kind: "taskListEscaped" }) };
    return [
      { ...enter, description: "Activate" },
      ...(list.following === "held" ? [{ ...follow, description: "Follow" }] : []),
    ];
  }

  /** The active list's keys. */
  #activeKeys(): Binding[] {
    const dispatch = this.#dispatch;
    const down = () => dispatch({ kind: "taskMoved", by: 1 });
    const up = () => dispatch({ kind: "taskMoved", by: -1 });
    return [
      { key: "f", run: () => dispatch({ kind: "whyOpened" }), description: "Why" },
      { key: "L", run: () => dispatch({ kind: "laneCycled" }), description: "Lanes" },
      { key: "esc", run: () => dispatch({ kind: "taskListEscaped" }), description: "Leave" },
      { key: "j", run: down },
      { key: "down", run: down },
      { key: "k", run: up },
      { key: "up", run: up },
    ];
  }

  /** The why modal's keys: `j`/`k` scroll it, and `esc` closes it. */
  #whyKeys(): Binding[] {
    const down = () => this.#scroller?.scrollBy(1);
    const up = () => this.#scroller?.scrollBy(-1);
    return [
      { key: "esc", run: () => this.#dispatch({ kind: "whyClosed" }), description: "Close" },
      { key: "j", run: down },
      { key: "down", run: down },
      { key: "k", run: up },
      { key: "up", run: up },
    ];
  }
}
