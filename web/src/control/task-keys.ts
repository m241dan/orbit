/**
 * The task list, as the TUI's `TaskList`, `TaskBoard` and `ReasonScreen` work: the keys it binds
 * while it's selected, what clicking, double-clicking and scrolling it and its rows' menus do,
 * accepting and removing tasks, and the modal saying why a task ended.
 */

import type { AcceptTask, RemoveTask } from "../protocol";
import { type AppEvent, type AppState, isPicking, listShownTasks } from "../state/app";
import { NEW_TASK_ROW } from "../state/taskList";
import { findStatus } from "../view/tasks";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";
import type { PaneScroller } from "./detail-keys";

/** What the task list reaches: the desk to send through, and the app's state. */
export interface TaskListDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
}

/**
 * The task list through `deps`: its keys, its rows clicked, double-clicked and their menus, its
 * scrolling, and the "why it ended" modal's keys, scrolling the modal through the scroller it's
 * attached to. A refusal of what it sends shows under the list.
 */
export class TaskListControl {
  readonly #dispatch: (event: AppEvent) => void;
  readonly #desk: Pick<CommandDesk, "send">;
  #scroller: PaneScroller | null = null;

  constructor(deps: TaskListDeps) {
    this.#dispatch = deps.dispatch;
    this.#desk = deps.desk;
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

  /** Open the editor on the task `id`, or on a new task on the `+ new task` row. */
  readonly edit = (id: string): void => {
    this.#dispatch({ kind: "editorOpened", taskId: id === NEW_TASK_ROW ? null : id });
  };

  /** Ask to accept the task `id` of those `state` lists, if it's a draft. */
  accept(state: AppState, id: string): void {
    const task = listShownTasks(state).find((each) => each.id === id);
    if (task !== undefined && findStatus(task) === "draft") {
      this.#send({ type: "accept_task", task_id: id });
    }
  }

  /** Ask to remove the task `id` of those `state` lists, if it's listed. */
  remove(state: AppState, id: string): void {
    if (listShownTasks(state).some((each) => each.id === id)) {
      this.#send({ type: "remove_task", task_id: id });
    }
  }

  /** Send `command`, clearing the note under the list, which says why if it's refused. */
  #send(command: AcceptTask | RemoveTask): void {
    const dispatch = this.#dispatch;
    dispatch({ kind: "taskListNoted", note: null });
    this.#desk.send(command, { why: (note) => dispatch({ kind: "taskListNoted", note }) });
  }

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
    if (!isListing(state)) {
      return [];
    }
    return state.taskList.focus === "active" ? this.#activeKeys(state) : this.#leftKeys(state);
  }

  /** The keys of the list selected but not active in `state`: `enter`, and `esc` while it's held. */
  #leftKeys(state: AppState): Binding[] {
    const list = state.taskList;
    const enter = { key: "enter", run: () => this.#dispatch({ kind: "taskListEntered" }) };
    const follow = { key: "esc", run: () => this.#dispatch({ kind: "taskListEscaped" }) };
    return [
      { ...enter, description: "Activate" },
      ...(list.following === "held" ? [{ ...follow, description: "Follow" }] : []),
    ];
  }

  /**
   * The active list's keys in `state`: `enter` edits the highlighted task, or adds one on the
   * `+ new task` row, `a` accepts it and `x` removes it, besides moving, explaining and narrowing.
   */
  #activeKeys(state: AppState): Binding[] {
    const dispatch = this.#dispatch;
    const down = () => dispatch({ kind: "taskMoved", by: 1 });
    const up = () => dispatch({ kind: "taskMoved", by: -1 });
    const on = (act: (id: string) => void) => runOn(state.taskList.highlighted, act);
    return [
      { key: "enter", run: on(this.edit), description: "Edit" },
      { key: "a", run: on((id) => this.accept(state, id)), description: "Accept" },
      { key: "x", run: on((id) => this.remove(state, id)), description: "Remove" },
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

/** Whether `state` has the task list selected, viewing a session with no picker open. */
function isListing(state: AppState): boolean {
  return !isPicking(state) && state.place.session !== null && state.selected === "tasks";
}

/** What runs `act` on the task `highlighted`, or the `+ new task` row; nothing for none. */
function runOn(highlighted: string | null, act: (id: string) => void): () => void {
  return () => {
    if (highlighted !== null) {
      act(highlighted);
    }
  };
}
