/**
 * How the user holds and moves through the task list, as the TUI's `TaskBoard` and `TaskList`
 * do: following the active task or held, activated or left, the row highlighted, and the lane
 * it's narrowed to.
 */

import type { TaskState } from "../protocol";
import type { Focus } from "../view/browsing";
import { findActiveTask } from "../view/tasks";

/** Whether the list keeps the active task in view by itself, or stays where the user put it. */
export type Following = "following" | "held";

/** What the task list's highlight is on for its trailing `+ new task` row, which no task's id is. */
export const NEW_TASK_ROW = "+";

/**
 * The task list as the user has it: `following` or held, its `focus`, active while `j`/`k` move
 * its highlight, the id of the task `highlighted`, or `NEW_TASK_ROW`, if any, the `lane` it's
 * narrowed to, if any, and the `note` under it, such as why accepting a task was refused.
 */
export interface TaskList {
  readonly following: Following;
  readonly focus: Focus;
  readonly highlighted: string | null;
  readonly lane: string | null;
  readonly note: string | null;
}

/** The task list of a session just opened: following, left, all its tasks shown. */
export const NO_TASK_LIST: TaskList = {
  following: "following",
  focus: "left",
  highlighted: null,
  lane: null,
  note: null,
};

/** The keys of the list's rows over the `shown` tasks: their ids, then the `+ new task` row's. */
function listRowKeys(shown: readonly TaskState[]): string[] {
  return [...shown.map((state) => state.id), NEW_TASK_ROW];
}

/**
 * `list` activated and held over the `shown` tasks, the highlight on the active task if there is
 * one, else where it was, if that's still shown, else on the first row.
 */
export function enterTaskList(list: TaskList, shown: readonly TaskState[]): TaskList {
  const keys = listRowKeys(shown);
  const kept = keys.indexOf(list.highlighted ?? "");
  const index = findActiveTask(shown) ?? Math.max(kept, 0);
  return { ...list, following: "held", focus: "active", highlighted: keys[index] as string };
}

/** `list` once the user presses `esc` on it: left, still held, if active; else let go. */
export function escapeTaskList(list: TaskList): TaskList {
  if (list.focus === "active") {
    return { ...list, focus: "left" };
  }
  return list.following === "held" ? { ...list, following: "following" } : list;
}

/** `list` left, as it is when it isn't active. */
export function leaveTaskList(list: TaskList): TaskList {
  return list.focus === "left" ? list : { ...list, focus: "left" };
}

/** `list` held where it is, as scrolling it does; the very same if it's held already. */
export function holdTaskList(list: TaskList): TaskList {
  return list.following === "held" ? list : { ...list, following: "held" };
}

/**
 * `list` with its highlight moved `by` rows among the `shown` tasks and the `+ new task` row after
 * them, kept within them.
 */
export function moveTaskHighlight(
  list: TaskList,
  shown: readonly TaskState[],
  by: 1 | -1,
): TaskList {
  const keys = listRowKeys(shown);
  const at = keys.indexOf(list.highlighted ?? "");
  const index = at === -1 ? 0 : Math.max(0, Math.min(at + by, keys.length - 1));
  return { ...list, highlighted: keys[index] as string };
}

/** `list` activated and held with the task `id` highlighted, as a click on its row does. */
export function clickTask(list: TaskList, id: string): TaskList {
  return { ...list, following: "held", focus: "active", highlighted: id };
}

/** `list` saying `note` under it, or nothing for `null`. */
export function noteTaskList(list: TaskList, note: string | null): TaskList {
  return list.note === note ? list : { ...list, note };
}

/** `list` narrowed to `lane`, or widened to every lane for `null`. */
export function narrowTaskList(list: TaskList, lane: string | null): TaskList {
  return { ...list, lane };
}
