/**
 * The task list, as the TUI's `TaskList`, `TaskBoard` and `ReasonScreen` work: the keys it binds
 * while it's selected, what clicking and scrolling it and its rows' menus do, accepting and
 * removing tasks, and the modal saying why a task ended.
 */

import type { Clipboard } from "../link/clipboard";
import type { AcceptTask, RemoveTask, TaskState } from "../protocol";
import { type AppEvent, type AppState, decideAccept } from "../state/app";
import { NEW_TASK_ROW } from "../state/taskList";
import { listShownTasks } from "../state/taskRows";
import { copiedNote, copyFailedNote } from "../view/detail";
import { describeReason } from "../view/tasks";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";
import { bindMoves } from "./moves";
import { HeldScroller } from "./scroller";

/** The key accepting the highlighted task. */
export const ACCEPT_TASK_KEY = "a";

/** What the task list reaches: the desk to send through, the app's state, and the clipboard. */
export interface TaskListDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
  readonly clipboard: Clipboard;
}

/**
 * The task list through `deps`: its keys, its rows clicked and their menus, its scrolling, and
 * the "why it ended" modal's keys, scrolling the modal through the scroller it's attached to,
 * and copying why the task ended. A refusal of what it sends shows in the conversation, as the
 * TUI shows a refusal nothing awaits.
 */
export class TaskListControl {
  readonly #dispatch: (event: AppEvent) => void;
  readonly #desk: Pick<CommandDesk, "send">;
  readonly #clipboard: Clipboard;
  readonly #scroller = new HeldScroller();

  constructor(deps: TaskListDeps) {
    this.#dispatch = deps.dispatch;
    this.#desk = deps.desk;
    this.#clipboard = deps.clipboard;
  }

  /** Scroll the why modal through `scroller` from now on; none for `null`, once it's gone. */
  readonly attach = this.#scroller.attach;

  /** Select the task list, as a click on it does. */
  readonly select = (): void => {
    this.#dispatch({ kind: "windowSelected", window: "tasks" });
  };

  /** Highlight the task `id`, holding the list, as a click on its row's menu does. */
  readonly click = (id: string): void => {
    this.#dispatch({ kind: "taskClicked", id });
  };

  /**
   * Edit the task `id`, or a new task on the `+ new task` row, if the list is active, as a click
   * on the TUI's active list does; else activate the list on that row, as a click on it does.
   */
  readonly pick = (id: string): void => {
    this.#dispatch({ kind: "taskPicked", id });
  };

  /** Highlight the task `id` and show why it ended, as a click on its `why?` does. */
  readonly why = (id: string): void => {
    this.#dispatch({ kind: "whyClicked", id });
  };

  /** Hold the list where the user scrolled it. */
  readonly hold = (): void => {
    this.#dispatch({ kind: "taskListHeld" });
  };

  /** Open the editor on the task `id`, or on a new task on the `+ new task` row. */
  readonly edit = (id: string): void => {
    this.#dispatch({ kind: "editorOpened", taskId: id === NEW_TASK_ROW ? null : id });
  };

  /** Ask to accept the task `id` of those `state` lists, as `decideAccept` decides. */
  accept(state: AppState, id: string): void {
    const command = decideAccept(state, id);
    if (command !== null) {
      this.#send(command);
    }
  }

  /** Ask to remove the task `id` of those `state` lists, if it's listed. */
  remove(state: AppState, id: string): void {
    if (listShownTasks(state).some((each) => each.id === id)) {
      this.#send({ type: "remove_task", task_id: id });
    }
  }

  /**
   * Send `command`, clearing the note under the list; awaiting nothing, a refusal shows in the
   * conversation, as the TUI's does.
   */
  #send(command: AcceptTask | RemoveTask): void {
    this.#dispatch({ kind: "taskListNoted", note: null });
    this.#desk.send(command);
  }

  /**
   * The keys bound in `state`: the why modal's while it shows; else, with the task list selected,
   * `enter` activates and holds it, and `esc` lets go of it
   * while it's held; while it's active `j`/`k` move its highlight, `f` shows why the highlighted
   * task ended, `L` narrows it to the next lane, and `esc` leaves it, still held.
   */
  keys(state: AppState): Binding[] {
    if (state.why !== null) {
      return this.#whyKeys(state.why);
    }
    if (state.selected !== "tasks") {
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
    const on = (act: (id: string) => void) => runOn(state.taskList.highlighted, act);
    return [
      { key: "enter", run: on(this.edit), description: "Edit" },
      { key: ACCEPT_TASK_KEY, run: on((id) => this.accept(state, id)), description: "Accept" },
      { key: "x", run: on((id) => this.remove(state, id)), description: "Remove" },
      { key: "f", run: () => dispatch({ kind: "whyOpened" }), description: "Why" },
      { key: "L", run: () => dispatch({ kind: "laneCycled" }), description: "Lanes" },
      { key: "esc", run: () => dispatch({ kind: "taskListEscaped" }), description: "Leave" },
      ...bindMoves((by) => dispatch({ kind: "taskMoved", by })),
    ];
  }

  /**
   * The keys of the why modal, showing `why`: `j`/`k` and the arrows scroll it, `y` copies why its
   * task ended, as the TUI's `ReasonScreen` does, and `esc` closes it.
   */
  #whyKeys(why: TaskState): Binding[] {
    return [
      { key: "esc", run: () => this.#dispatch({ kind: "whyClosed" }), description: "Close" },
      { key: "y", run: () => this.#copyWhy(why) },
      ...bindMoves(this.#scroller.scroll),
    ];
  }

  /** Copy why `why`'s task ended to the clipboard, a toast saying that it did, or why it couldn't. */
  #copyWhy(why: TaskState): void {
    const text = describeReason(why);
    const dispatch = this.#dispatch;
    this.#clipboard.writeText(text).then(
      () =>
        dispatch({
          kind: "toastShown",
          toast: { message: copiedNote(text), severity: "information" },
        }),
      (error: unknown) =>
        dispatch({
          kind: "toastShown",
          toast: { message: copyFailedNote(error), severity: "warning" },
        }),
    );
  }
}

/** What runs `act` on the task `highlighted`, or the `+ new task` row; nothing for none. */
function runOn(highlighted: string | null, act: (id: string) => void): () => void {
  return () => {
    if (highlighted !== null) {
      act(highlighted);
    }
  };
}
