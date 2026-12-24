import type { AgentEntry, SessionSummary, TaskState, TriggerEntry } from "../protocol";
import { findViewTab, type PanelView } from "../view/panels";
import type { ReviewGroup } from "../view/reviews";
import {
  type Following,
  filterLane,
  findActiveTask,
  findWaitRows,
  type ListedRow,
  mapRoleLanes,
  type RowContext,
  type TaskRow,
} from "../view/tasks";
import {
  countPipeline,
  countTabTasks,
  describeTab,
  filterTab,
  listRows,
  orderTabTasks,
  type StageCount,
  type TaskTab,
} from "../view/taskTabs";
import { findById } from "./ids";
import type { Place } from "./place";
import type { TaskList } from "./taskList";

export interface RowsWorkspace {
  readonly id: string;
  readonly agents: readonly AgentEntry[];
  readonly sessions: readonly SessionSummary[];
  readonly mappedSkills: readonly string[];
}

export interface TaskRowsState {
  readonly workspaces: readonly RowsWorkspace[];
  readonly place: Place;
  readonly triggers: readonly TriggerEntry[];
  readonly conversation: { readonly tasks: readonly TaskState[] };
  readonly taskList: TaskList;
  readonly waitingToMerge: readonly string[];
  readonly panelView: PanelView;
}

const NO_WORKSPACE: Omit<RowsWorkspace, "id"> = { agents: [], sessions: [], mappedSkills: [] };

function findRowsWorkspace(state: TaskRowsState): Omit<RowsWorkspace, "id"> {
  return findById(state.workspaces, state.place.workspace) ?? NO_WORKSPACE;
}

export function findRoleLanes(state: TaskRowsState): ReadonlyMap<string, string> {
  return mapRoleLanes(findRowsWorkspace(state).agents);
}

export function listTabTasks(state: TaskRowsState): readonly TaskState[] {
  const tab = findViewTab(state.panelView);
  return tab === null ? [] : filterTab(state.conversation.tasks, tab);
}

function filterShownTasks(state: TaskRowsState): readonly TaskState[] {
  return filterLane(listTabTasks(state), findRoleLanes(state), state.taskList.lane);
}

function listShownRows(state: TaskRowsState): ListedRow[] {
  return listRows(filterShownTasks(state), findRowContext(state));
}

export function listShownTasks(state: TaskRowsState): readonly TaskState[] {
  const tab = findViewTab(state.panelView);
  return tab === null ? [] : orderTabTasks(listShownRows(state), tab);
}

export function findFollowedTask(state: TaskRowsState): string | null {
  return buildShownTaskList(state).follows;
}

function findFollowed(following: Following, shown: readonly TaskState[]): string | null {
  if (following !== "following") {
    return null;
  }
  const index = findActiveTask(shown);
  return index === null ? null : (shown[index] as TaskState).id;
}

export function findRowContext(state: TaskRowsState): RowContext {
  const entry = findRowsWorkspace(state);
  const summary = findById(entry.sessions, state.place.session);
  return {
    agents: entry.agents,
    waits: findWaitRows(summary?.activity ?? []),
    waitingToMerge: state.waitingToMerge,
    mappedSkills: entry.mappedSkills,
    tasks: state.conversation.tasks,
  };
}

export function listTaskRows(state: TaskRowsState): TaskRow[] {
  return buildShownTaskList(state).rows;
}

export interface ShownTaskList {
  readonly rows: TaskRow[];
  readonly groups: ReviewGroup[] | null;
  readonly follows: string | null;
}

export function buildShownTaskList(state: TaskRowsState): ShownTaskList {
  const tab = findViewTab(state.panelView);
  if (tab === null) {
    return { rows: [], groups: null, follows: null };
  }
  const listed = listShownRows(state);
  const description = describeTab(tab);
  return {
    rows: description.listRows(listed),
    groups: description.listGroups(listed, state.conversation.tasks),
    follows: findFollowed(state.taskList.following, orderTabTasks(listed, tab)),
  };
}

export function countTabs(tasks: readonly TaskState[]): Readonly<Record<TaskTab, number>> {
  return countTabTasks(tasks);
}

export function countStages(
  tasks: readonly TaskState[],
  waitingToMerge: readonly string[],
): StageCount[] {
  return countPipeline(filterTab(tasks, "work"), waitingToMerge);
}
