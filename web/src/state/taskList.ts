import type { TaskState } from "../protocol";
import { moveWithin } from "../view/keptHighlight";
import { type Following, findActiveTask } from "../view/tasks";
import { describeTab, type TaskTab } from "../view/taskTabs";

export const NEW_TASK_ROW = "+";

export interface TaskList {
  readonly following: Following;
  readonly highlighted: string | null;
  readonly lane: string | null;
  readonly note: string | null;
}

export const NO_TASK_LIST: TaskList = {
  following: "following",
  highlighted: null,
  lane: null,
  note: null,
};

export function keepTaskList(list: TaskList, tasks: readonly TaskState[]): TaskList {
  const highlighted = list.highlighted;
  const kept = tasks.some((task) => task.id === highlighted) ? highlighted : null;
  return { ...NO_TASK_LIST, highlighted: kept };
}

function listRowKeys(visible: readonly TaskState[], tab: TaskTab | null): string[] {
  const newTask = tab !== null && describeTab(tab).newTask === "row";
  return [...visible.map((state) => state.id), ...(newTask ? [NEW_TASK_ROW] : [])];
}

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

function findEntryRow(
  list: TaskList,
  visible: readonly TaskState[],
  keys: readonly string[],
): string | null {
  const index = findActiveTask(visible) ?? findKeptRow(list, keys);
  return keys[index] ?? null;
}

function findKeptRow(list: TaskList, keys: readonly string[]): number {
  return Math.max(keys.indexOf(list.highlighted ?? ""), 0);
}

export function releaseTaskList(list: TaskList): TaskList {
  return list.following === "following" ? list : { ...list, following: "following" };
}

export function holdTaskList(list: TaskList): TaskList {
  return list.following === "following" ? { ...list, following: "held" } : list;
}

export function moveTaskHighlight(
  list: TaskList,
  visible: readonly TaskState[],
  by: 1 | -1,
  tab: TaskTab | null = "work",
): TaskList {
  const keys = listRowKeys(visible, tab);
  const at = keys.indexOf(list.highlighted ?? "");
  const index = moveWithin(at, by, keys.length);
  return { ...list, highlighted: keys[index] ?? null };
}

export function clickTask(list: TaskList, id: string): TaskList {
  return { ...list, following: "picked", highlighted: id };
}

export function noteTaskList(list: TaskList, note: string | null): TaskList {
  return list.note === note ? list : { ...list, note };
}

export function narrowTaskList(list: TaskList, lane: string | null): TaskList {
  return { ...list, lane };
}
