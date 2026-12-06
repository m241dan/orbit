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

/**
 * The task list as the user has it: `following` or held, its `focus`, active while `j`/`k` move
 * its highlight, the id of the task `highlighted`, if any, and the `lane` it's narrowed to, if
 * any.
 */
export interface TaskList {
  readonly following: Following;
  readonly focus: Focus;
  readonly highlighted: string | null;
  readonly lane: string | null;
}

/** The task list of a session just opened: following, left, all its tasks shown. */
export const NO_TASK_LIST: TaskList = {
  following: "following",
  focus: "left",
  highlighted: null,
  lane: null,
};

/**
 * `list` activated and held over the `shown` tasks, the highlight on the active task if there is
 * one, else where it was, if that's still shown, else on the first.
 */
export function enterTaskList(list: TaskList, shown: readonly TaskState[]): TaskList {
  const kept = shown.findIndex((state) => state.id === list.highlighted);
  const index = findActiveTask(shown) ?? Math.max(kept, 0);
  const highlighted = shown[index]?.id ?? null;
  return { ...list, following: "held", focus: "active", highlighted };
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

/** `list` with its highlight moved `by` rows among the `shown` tasks, kept within them. */
export function moveTaskHighlight(
  list: TaskList,
  shown: readonly TaskState[],
  by: 1 | -1,
): TaskList {
  const at = shown.findIndex((state) => state.id === list.highlighted);
  const index = at === -1 ? 0 : Math.max(0, Math.min(at + by, shown.length - 1));
  return { ...list, highlighted: shown[index]?.id ?? null };
}

/** `list` activated and held with the task `id` highlighted, as a click on its row does. */
export function clickTask(list: TaskList, id: string): TaskList {
  return { ...list, following: "held", focus: "active", highlighted: id };
}

/** `list` narrowed to `lane`, or widened to every lane for `null`. */
export function narrowTaskList(list: TaskList, lane: string | null): TaskList {
  return { ...list, lane };
}
