/**
 * What the task list shows of the session viewed: its rows, the groups it draws them in and the
 * task it follows, on the tab the right panel shows, and the counts of each tab and pipeline stage.
 */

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
import type { Place } from "./place";
import type { TaskList } from "./taskList";
import { findWorkspace } from "./workspaces";

/** What the task list's rows read of a workspace: its id, agents, sessions and mapped skills. */
export interface RowsWorkspace {
  readonly id: string;
  readonly agents: readonly AgentEntry[];
  readonly sessions: readonly SessionSummary[];
  readonly mappedSkills: readonly string[];
}

/**
 * The parts of the app's state the task list's rows come from: of the conversation, only its
 * tasks, so a transcript event that leaves them alone changes none of these parts.
 */
export interface TaskRowsState {
  readonly workspaces: readonly RowsWorkspace[];
  readonly place: Place;
  readonly triggers: readonly TriggerEntry[];
  readonly conversation: { readonly tasks: readonly TaskState[] };
  readonly taskList: TaskList;
  readonly waitingToMerge: readonly string[];
  readonly panelView: PanelView;
}

/** What the task list's rows read of the workspace while the app is on none. */
const NO_WORKSPACE: Omit<RowsWorkspace, "id"> = { agents: [], sessions: [], mappedSkills: [] };

/** The workspace the app is on in `state`, or what the rows read while it's on none. */
function findRowsWorkspace(state: TaskRowsState): Omit<RowsWorkspace, "id"> {
  return findWorkspace(state.workspaces, state.place.workspace) ?? NO_WORKSPACE;
}

/** The role of each of the agents of the workspace the app is on in `state`, with its lane. */
export function findRoleLanes(state: TaskRowsState): ReadonlyMap<string, string> {
  return mapRoleLanes(findRowsWorkspace(state).agents);
}

/** The tasks on the tab of the task list the right panel shows in `state`; none on Checks. */
export function listTabTasks(state: TaskRowsState): readonly TaskState[] {
  const tab = findViewTab(state.panelView);
  return tab === null ? [] : filterTab(state.conversation.tasks, tab);
}

/**
 * The tasks the task list shows in `state`, in the list's order: those on the tab shown, in the
 * lane it's narrowed to, else all of them.
 */
function filterShownTasks(state: TaskRowsState): readonly TaskState[] {
  return filterLane(listTabTasks(state), findRoleLanes(state), state.taskList.lane);
}

/**
 * The rows of the tasks the task list shows in `state`, each with its task, in the list's order:
 * those on the tab shown, in the lane it's narrowed to, else all of them.
 */
function listShownRows(state: TaskRowsState): ListedRow[] {
  return listRows(filterShownTasks(state), findRowContext(state));
}

/**
 * The tasks the task list shows in `state`, in the order it draws their rows, which its keys move
 * through: those on the tab shown, in the lane it's narrowed to, else all of them, group by group
 * where the tab groups them; none on Checks.
 */
export function listShownTasks(state: TaskRowsState): readonly TaskState[] {
  const tab = findViewTab(state.panelView);
  return tab === null ? [] : orderTabTasks(listShownRows(state), tab);
}

/**
 * The id of the task the task list follows in `state`: the topmost running or verifying of the
 * tasks it shows; `null` if none is, or while it's held.
 */
export function findFollowedTask(state: TaskRowsState): string | null {
  return buildShownTaskList(state).follows;
}

/**
 * The id of the task a list `following` or held follows among the tasks it `shown`, in the order
 * drawn: the topmost running or verifying; `null` if none is, or while it's held.
 */
function findFollowed(following: Following, shown: readonly TaskState[]): string | null {
  if (following === "held") {
    return null;
  }
  const index = findActiveTask(shown);
  return index === null ? null : (shown[index] as TaskState).id;
}

/**
 * What the task list's rows read in `state` beyond their tasks: the workspace's roles and mapped
 * skills, the waits of the session viewed, the tasks waiting to merge, and every task of the
 * session, whose review tasks the strips read.
 */
export function findRowContext(state: TaskRowsState): RowContext {
  const entry = findRowsWorkspace(state);
  const summary = entry.sessions.find((each) => each.id === state.place.session);
  return {
    agents: entry.agents,
    waits: findWaitRows(summary?.activity ?? []),
    waitingToMerge: state.waitingToMerge,
    mappedSkills: entry.mappedSkills,
    tasks: state.conversation.tasks,
  };
}

/**
 * The rows of the tasks the task list shows in `state`, on the tab shown, a fix indented only
 * under a task shown with it; none on Checks, which shows no task list.
 */
export function listTaskRows(state: TaskRowsState): TaskRow[] {
  return buildShownTaskList(state).rows;
}

/**
 * What the task list draws: its `rows`, in the order drawn, the `groups` it draws them in, `null`
 * when ungrouped, and the id of the task it `follows`, if any.
 */
export interface ShownTaskList {
  readonly rows: TaskRow[];
  readonly groups: ReviewGroup[] | null;
  readonly follows: string | null;
}

/**
 * What the task list draws in `state`, its rows built once: those of the tab shown, in the order
 * and groups the tab's description gives, and the task it follows among them; nothing on Checks.
 */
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

/** What each tab of the task list counts of the session's `tasks`: Work's tasks, the reviews. */
export function countTabs(tasks: readonly TaskState[]): Readonly<Record<TaskTab, number>> {
  return countTabTasks(tasks);
}

/**
 * Each stage of the pipeline row over the session's `tasks` on Work, in order, with how many of
 * them stand there: those `waitingToMerge` as Held, the rest by status.
 */
export function countStages(
  tasks: readonly TaskState[],
  waitingToMerge: readonly string[],
): StageCount[] {
  return countPipeline(filterTab(tasks, "work"), waitingToMerge);
}
