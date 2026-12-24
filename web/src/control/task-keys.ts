import type { Clipboard } from "../link/clipboard";
import type { AcceptTask, RemoveTask, TaskState } from "../protocol";
import { type AppEvent, type AppState, decideAccept, findHeldTaskRow } from "../state/app";
import { NEW_TASK_ROW } from "../state/taskList";
import { listShownTasks } from "../state/taskRows";
import { copiedNote, copyFailedNote } from "../view/detail";
import { describeReason } from "../view/tasks";
import type { Binding } from "./bindings";
import type { CommandDesk } from "./desk";
import { bindMoves } from "./moves";
import { HeldScroller } from "./scroller";

export const ACCEPT_TASK_KEY = "a";

interface TaskListDeps {
  readonly desk: Pick<CommandDesk, "send">;
  readonly dispatch: (event: AppEvent) => void;
  readonly clipboard: Clipboard;
  readonly read: () => AppState;
}

export class TaskListControl {
  readonly #dispatch: (event: AppEvent) => void;
  readonly #desk: Pick<CommandDesk, "send">;
  readonly #clipboard: Clipboard;
  readonly #read: () => AppState;
  readonly #scroller = new HeldScroller();

  constructor(deps: TaskListDeps) {
    this.#dispatch = deps.dispatch;
    this.#desk = deps.desk;
    this.#clipboard = deps.clipboard;
    this.#read = deps.read;
  }

  readonly attach = this.#scroller.attach;

  readonly click = (id: string): void => {
    this.#dispatch({ kind: "taskClicked", id });
  };

  /**
   * Edits the task, or a new one on the `+ new task` row, if a held list highlights it; else holds
   * the list on that row.
   */
  readonly pick = (id: string): void => {
    this.#dispatch({ kind: "taskPicked", id });
  };

  readonly why = (id: string): void => {
    this.#dispatch({ kind: "whyClicked", id });
  };

  readonly hold = (): void => {
    this.#dispatch({ kind: "taskListHeld" });
  };

  readonly edit = (id: string): void => {
    this.#dispatch({ kind: "editorOpened", taskId: id === NEW_TASK_ROW ? null : id });
  };

  readonly load = (id: string): void => {
    const { session } = this.#read().place;
    if (session !== null) {
      this.#desk.send(
        { type: "show_task", session, task: id },
        { why: (why) => this.#dispatch({ kind: "taskLoadRefused", taskId: id, why }) },
      );
    }
  };

  readonly accept = (id: string): void => {
    const command = decideAccept(this.#read(), id);
    if (command !== null) {
      this.#send(command);
    }
  };

  readonly remove = (id: string): void => {
    if (listShownTasks(this.#read()).some((each) => each.id === id)) {
      this.#send({ type: "remove_task", task_id: id });
    }
  };

  #send(command: AcceptTask | RemoveTask): void {
    this.#dispatch({ kind: "taskListNoted", note: null });
    this.#desk.send(command);
  }

  keys(): Binding[] {
    const state = this.#read();
    if (state.why !== null) {
      return this.#whyKeys(state.why);
    }
    const held = findHeldTaskRow(state);
    return held === null ? [] : this.#heldKeys(held);
  }

  #heldKeys(held: string): Binding[] {
    const dispatch = this.#dispatch;
    return [
      { key: "enter", run: () => this.edit(held), description: "Edit" },
      { key: ACCEPT_TASK_KEY, run: () => this.accept(held), description: "Accept" },
      { key: "x", run: () => this.remove(held), description: "Remove" },
      { key: "f", run: () => dispatch({ kind: "whyOpened" }), description: "Why" },
      { key: "L", run: () => dispatch({ kind: "laneCycled" }), description: "Lanes" },
      { key: "esc", run: () => dispatch({ kind: "taskListEscaped" }), description: "Follow" },
      ...bindMoves((by) => dispatch({ kind: "taskMoved", by })),
    ];
  }

  #whyKeys(why: TaskState): Binding[] {
    return [
      { key: "esc", run: () => this.#dispatch({ kind: "whyClosed" }), description: "Close" },
      { key: "y", run: () => this.#copyWhy(why) },
      ...bindMoves(this.#scroller.scroll),
    ];
  }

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
