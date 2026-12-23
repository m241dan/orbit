import type { TaskState } from "../protocol";
import type { Focus } from "../view/browsing";
import { type Following, findActiveTask } from "../view/tasks";
import { describeTab, type TaskTab } from "../view/taskTabs";

export const NEW_TASK_ROW = "+";

export interface TaskList {
  readonly following: Following;
  readonly focus: Focus;
  readonly highlighted: string | null;
  readonly lane: string | null;
  readonly note: string | null;
}

export const NO_TASK_LIST: TaskList = {
  following: "following",
  focus: "left",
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

export function enterTaskList(
  list: TaskList,
  visible: readonly TaskState[],
  tab: TaskTab | null = "work",
): TaskList {
  const highlighted = findEntryRow(list, visible, listRowKeys(visible, tab));
  return { ...list, following: "held", focus: "active", highlighted };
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

export function escapeTaskList(list: TaskList): TaskList {
  if (list.focus === "active") {
    return { ...list, focus: "left" };
  }
  return list.following === "held" ? { ...list, following: "following" } : list;
}

export function leaveTaskList(list: TaskList): TaskList {
  return list.focus === "left" ? list : { ...list, focus: "left" };
}

export function holdTaskList(list: TaskList): TaskList {
  return list.following === "held" ? list : { ...list, following: "held" };
}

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

export function clickTask(list: TaskList, id: string): TaskList {
  return { ...list, following: "held", focus: "active", highlighted: id };
}

export function noteTaskList(list: TaskList, note: string | null): TaskList {
  return list.note === note ? list : { ...list, note };
}

export function narrowTaskList(list: TaskList, lane: string | null): TaskList {
  return { ...list, lane };
}
