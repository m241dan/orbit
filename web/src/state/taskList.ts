/**
 * How the user holds and moves through the task list, as the TUI's `TaskBoard` and `TaskList`
 * do: following the active task or held, activated or left, the row highlighted, and the lane
 * it's narrowed to.
 */

import type { TaskState } from "../protocol";
import type { Focus } from "../view/browsing";
import { type Following, findActiveTask } from "../view/tasks";
import { describeTab, type TaskTab } from "../view/taskTabs";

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

/**
 * The task list of a session a Snapshot just showed, over its `tasks`: following, left, all of
 * them shown, still highlighting the task `list` highlighted if it's one of them, so Flow, whose
 * selection the highlight is, keeps it.
 */
export function keepTaskList(list: TaskList, tasks: readonly TaskState[]): TaskList {
  const highlighted = list.highlighted;
  const kept = tasks.some((task) => task.id === highlighted) ? highlighted : null;
  return { ...NO_TASK_LIST, highlighted: kept };
}

/**
 * The keys of the list's rows over the `visible` tasks of `tab`: their ids, then, on a tab with
 * the `+ new task` row, its.
 */
function listRowKeys(visible: readonly TaskState[], tab: TaskTab | null): string[] {
  const newTask = tab !== null && describeTab(tab).newTask === "row";
  return [...visible.map((state) => state.id), ...(newTask ? [NEW_TASK_ROW] : [])];
}

/**
 * `list` activated and held over the `visible` tasks of `tab`, the highlight on the active task
 * if there is one, else where it was, if that's still visible, else on the first row, if any.
 */
export function enterTaskList(
  list: TaskList,
  visible: readonly TaskState[],
  tab: TaskTab | null = "work",
): TaskList {
  const highlighted = findEntryRow(list, visible, listRowKeys(visible, tab));
  return { ...list, following: "held", focus: "active", highlighted };
}

/**
 * `list` once the tab shown changes to `tab`, over its `visible` tasks: the highlight on the row
 * of `tab` entering it would put it on, the active task's, else where it was, else the first;
 * the very same on a view with no task list, such as Checks, so Flow keeps its selection there.
 */
export function fitTaskListToTab(
  list: TaskList,
  visible: readonly TaskState[],
  tab: TaskTab | null,
): TaskList {
  if (tab === null) {
    return list;
  }
  const highlighted = findEntryRow(list, visible, listRowKeys(visible, tab));
  return { ...list, highlighted };
}

/**
 * The key of the row of `keys` over the `visible` tasks that entering `list` highlights: the
 * active task's, else where it was, if still there, else the first; none while there are none.
 */
function findEntryRow(
  list: TaskList,
  visible: readonly TaskState[],
  keys: readonly string[],
): string | null {
  const index = findActiveTask(visible) ?? findKeptRow(list, keys);
  return keys[index] ?? null;
}

/** The index among `keys` of the row `list` highlights, if it's still there, else the first's. */
function findKeptRow(list: TaskList, keys: readonly string[]): number {
  return Math.max(keys.indexOf(list.highlighted ?? ""), 0);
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
 * `list` with its highlight moved `by` rows among the `visible` tasks of `tab` and, on Work, the
 * `+ new task` row after them, kept within them; on none while there are none.
 */
export function moveTaskHighlight(
  list: TaskList,
  visible: readonly TaskState[],
  by: 1 | -1,
  tab: TaskTab | null = "work",
): TaskList {
  const keys = listRowKeys(visible, tab);
  const at = keys.indexOf(list.highlighted ?? "");
  const index = at === -1 ? 0 : Math.max(0, Math.min(at + by, keys.length - 1));
  return { ...list, highlighted: keys[index] ?? null };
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
