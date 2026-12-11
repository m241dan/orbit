/**
 * The task list's rules, ported from `orbit.tui.view.tasks`, `orbit.tui.view.common`'s waits and
 * `orbit.tui.view.reason`: what each row says, the lanes it narrows to, the task it follows, its
 * title and subtitle, and the modal saying why a task ended.
 */

import type { Activity, AgentEntry, MergeHold, Settings, TaskState, Usage } from "../protocol";
import { hasFinding } from "./confirm";
import {
  buildIndexedStrip,
  buildReviewIndex,
  type FiledFrom,
  findIndexedFiledFrom,
  type LensStrip,
  type ReviewIndex,
  wordReviewedFrom,
} from "./lensStrip";
import { describeWait } from "./sessions";
import { isSpent, usageLabel } from "./usage";
import { countNoun, shortenCommit, wordByCount } from "./wording";

/** Where a task stands, as its `TaskState` has it, pending when it says nothing. */
export type TaskStatus = NonNullable<TaskState["status"]>;

/** Whether the task list keeps the active task in view by itself, or stays where the user put it. */
export type Following = "following" | "held";

export const TASK_LIST_TITLE = "Task list";
/** The task list's trailing row, to add a task. */
export const NEW_TASK_LABEL = "New task";
export const HELD_NOTE = "held";
export const USAGE_UNKNOWN = "usage unknown";
export const WAITING_TO_MERGE = "waiting to merge";
/** A wait for a coder, in words, where nothing more is known about it. */
export const CODER_WAIT = "waiting for a coder";
/** The hint of the modal saying why a task ended. */
export const REASON_HINT = "j/k scroll · y copy · esc close";

/** The label of the modal's close button. */
export const CLOSE_WHY_LABEL = "Close";

/** The labels of a row's menu's items. */
export const ACCEPT_LABEL = "Accept";
export const REMOVE_LABEL = "Remove";
export const EDIT_LABEL = "Edit";

/** The link after a row's reason, opening the why modal as `f` does. */
export const WHY_LABEL = "why?";

/** What marks a blocking finding, and a fix filed for one until it lands. */
export const BLOCKING_NOTE = "blocking";

const WORK_LANE = "work";
/** The role a task takes when it names none. */
export const DEFAULT_ROLE = "coder";
const DEFAULT_LEVEL = "read";

/** The statuses a task stands at while it waits for a coder: it hasn't started. */
const WAITS_FOR_CODER: readonly TaskStatus[] = ["pending"];

/** The statuses at which a task runs: an agent works on it, or orbit verifies it. */
export const ACTIVE_STATUSES: ReadonlySet<TaskStatus> = new Set(["running", "verifying"]);

/** The statuses a task stands at while its checks wait for a slot: as it runs, or verifies. */
const WAITS_FOR_CHECKS: readonly TaskStatus[] = [...ACTIVE_STATUSES];
/** The statuses a task stands at while a run of it waits for free memory. */
const WAITS_FOR_MEMORY: readonly TaskStatus[] = [...WAITS_FOR_CODER, ...WAITS_FOR_CHECKS];

/** The statuses at which a task is still queued: not yet started. */
export const QUEUED_STATUSES: ReadonlySet<TaskStatus> = new Set(["draft", "pending"]);

/** The statuses at which a task is still open: not yet ended, so queued or running. */
export const OPEN_STATUSES: ReadonlySet<TaskStatus> = new Set([
  ...QUEUED_STATUSES,
  ...ACTIVE_STATUSES,
]);

/**
 * The task `taskId` waiting, and what its row says of it, `note`, while the task stands at one
 * of `statuses`, so a note that's out of date says nothing.
 */
export interface TaskWait {
  readonly taskId: string;
  readonly note: string;
  readonly statuses: readonly TaskStatus[];
}

/**
 * What a task's row says that its task doesn't: that it's `waiting`, as this note says, while it
 * stands at one of `waitsWhile`, the `lane` its role runs in, if known, whether what its role's
 * agents spend is unknown (`usageUnknown`), that its work waits for the holds on merges to lift
 * (`merging`), as this note says, the skills its role gives its agents (`roleSkills`), those
 * the project's `[[skills]]` entries map (`mappedSkills`), the lens strip of its review, if it was
 * reviewed (`strip`), and the review it was filed from, if it's a fix filed for findings
 * (`filedFrom`).
 */
export interface RowNotes {
  readonly waiting: string | null;
  readonly waitsWhile: readonly TaskStatus[];
  readonly lane: string | null;
  readonly usageUnknown: boolean;
  readonly merging: string | null;
  readonly roleSkills: readonly string[];
  readonly mappedSkills: readonly string[];
  readonly strip: LensStrip | null;
  readonly filedFrom: FiledFrom | null;
}

export const NO_NOTES: RowNotes = {
  waiting: null,
  waitsWhile: WAITS_FOR_CODER,
  lane: null,
  usageUnknown: false,
  merging: null,
  roleSkills: [],
  mappedSkills: [],
  strip: null,
  filedFrom: null,
};

/**
 * A task's row: its `id`, whether it's a `fix` task, indented under the task it fixes, whether it's a draft that can be accepted
 * (`acceptable`), the `status` its icon shows, its `title`, the `tag` naming its role and lane,
 * the `details` line under it, whether that line ends `blocking`, in red, as a fix filed for a
 * blocking finding's does until it lands (`blocking`), the lens `strip` under it, if its task was
 * reviewed, and the `reason` line under that (`↳ Unit tests failed`), if the why modal can say
 * why it ended, as `isExplained` decides.
 */
export interface TaskRow {
  readonly id: string;
  readonly acceptable: boolean;
  readonly fix: boolean;
  readonly status: TaskStatus;
  readonly title: string;
  readonly tag: string;
  readonly details: string;
  readonly blocking: boolean;
  readonly strip: LensStrip | null;
  readonly reason: string | null;
}

/**
 * What the rows read beyond their tasks: the catalog's roles, the waits, the merges, the skills,
 * and every task of the session, `tasks`, whose review tasks the strips and fixes' origins read.
 */
export interface RowContext {
  readonly agents: readonly AgentEntry[];
  readonly waits: readonly TaskWait[];
  readonly waitingToMerge: readonly string[];
  readonly mappedSkills: readonly string[];
  readonly tasks: readonly TaskState[];
}

/** Where `state` stands: pending when it says nothing. */
export function findStatus(state: TaskState): TaskStatus {
  return state.status ?? "pending";
}

/**
 * Whether `state`'s task waits to merge: whether it completed and is listed in `waitingToMerge`,
 * as orbit only holds verified, completed work there.
 */
export function isWaitingToMerge(state: TaskState, waitingToMerge: readonly string[]): boolean {
  return findStatus(state) === "completed" && waitingToMerge.includes(state.id);
}

/**
 * The ids `waitingToMerge` lists, in its order, of those whose task among `tasks` waits to merge,
 * as `isWaitingToMerge` has it: a listed id with no task among them, or whose task isn't
 * completed, left out.
 */
export function listWaitingToMerge(
  tasks: readonly TaskState[],
  waitingToMerge: readonly string[],
): string[] {
  const waiting = new Set(
    tasks.filter((task) => isWaitingToMerge(task, waitingToMerge)).map((task) => task.id),
  );
  return waitingToMerge.filter((id) => waiting.has(id));
}

/** Whether the why modal can say why `state`'s task ended: whether it has a reason. */
export function isExplained(state: TaskState): boolean {
  return Boolean(state.reason);
}

/** Whether `state`'s task can be accepted: only while it's a draft. */
export function isAcceptable(state: TaskState): boolean {
  return findStatus(state) === "draft";
}

/** The role `state`'s task takes: the coder when it says nothing. */
export function findRole(state: TaskState): string {
  return state.task.role ?? DEFAULT_ROLE;
}

/** The title of `text`, such as a task's prompt: its first line that isn't blank, trimmed. */
export function extractTitle(text: string): string {
  return text.trim().split(/\r?\n/, 1).join("").trim();
}

/** A task by its `id` and its `title`, as the cards listing tasks show it. */
export interface TitledTask {
  readonly id: string;
  readonly title: string;
}

/** Each of `tasks` by its id and its prompt's title, in order. */
export function listTitles(tasks: readonly TaskState[]): TitledTask[] {
  return tasks.map((task) => ({ id: task.id, title: extractTitle(task.task.prompt) }));
}

/** How `settings` show their model and their tools: `default`, `read + web`. */
export function settingsFields(settings: Settings = {}): [string, string] {
  const level = settings.workspace_level ?? DEFAULT_LEVEL;
  const web = (settings.web ?? true) ? " + web" : "";
  return [settings.model ?? "default", `${level}${web}`];
}

/** The part of a row's tag naming the `lane` its role runs in: none for the work lane, or a lane not known. */
export function tagLane(lane: string | null): string {
  return lane === null || lane === WORK_LANE ? "" : lane;
}

/**
 * The tag after a row's title naming its `role` and the `lane` that role runs in; just the role
 * for the work lane, or a lane not known.
 */
export function tagRole(role: string, lane: string | null): string {
  return [role, tagLane(lane)].filter((part) => part !== "").join(" · ");
}

/** `state`'s row, saying what `notes` say beyond its task. */
export function buildTaskRow(state: TaskState, notes: RowNotes = NO_NOTES): TaskRow {
  const fix = (state.fixes ?? null) !== null;
  return {
    id: state.id,
    acceptable: isAcceptable(state),
    fix,
    status: findStatus(state),
    title: extractTitle(state.task.prompt),
    tag: tagRole(findRole(state), notes.lane),
    details: describeDetails(state, notes),
    blocking: !state.commit && notes.filedFrom?.blocking === true,
    strip: notes.strip,
    reason: isExplained(state) ? `↳ ${state.reason}` : null,
  };
}

/**
 * What a row says under its title: once it landed, its short commit and what it spent
 * (`landed 8e41c2a · $0.22`); else the review it was filed from (`from review of #7`), or its
 * settings, then the fix it's on, what it spent, or that that's unknown, that it waits, that a role
 * edited it, the skills its agent gets, and that its work waits to merge, each as `notes` say and
 * only where it applies.
 */
export function describeDetails(state: TaskState, notes: RowNotes = NO_NOTES): string {
  if (state.commit) {
    return `landed ${shortenCommit(state.commit)}${describeSpent(state, notes.usageUnknown)}`;
  }
  return [
    describeLead(state, notes.filedFrom),
    describeFix(state),
    describeSpent(state, notes.usageUnknown),
    describeWaiting(state, notes),
    describeEdited(state),
    describeSkills(notes.roleSkills, state.task.skills ?? [], notes.mappedSkills),
    notes.merging === null ? "" : ` · ${notes.merging}`,
  ].join("");
}

/** What the details open with: the review `filedFrom` says, if any, else `state`'s settings. */
function describeLead(state: TaskState, filedFrom: FiledFrom | null): string {
  return filedFrom === null
    ? settingsFields(state.task.settings).join(" · ")
    : wordReviewedFrom(filedFrom.reviewed);
}

/** What the details say of the fix `state` is on: ` · fix 1/3`; nothing before its first. */
function describeFix(state: TaskState): string {
  const attempt = state.attempt ?? 0;
  return attempt ? ` · fix ${attempt}/${state.max_attempts ?? 0}` : "";
}

/** What the details say `state` spent: that it's `unknown`, if it is, else its usage, if any. */
function describeSpent(state: TaskState, unknown: boolean): string {
  if (unknown) {
    return ` · ${USAGE_UNKNOWN}`;
  }
  const usage = state.usage ?? {};
  return isSpent(usage) ? ` · ${usageLabel(usage)}` : "";
}

/** What the details say while `state` waits as `notes` say, at a status the wait is for. */
function describeWaiting(state: TaskState, notes: RowNotes): string {
  const note = notes.waiting;
  return note !== null && notes.waitsWhile.includes(findStatus(state)) ? ` · ${note}` : "";
}

/** What the details say of the role that edited `state`, if it's a draft that role edited. */
export function describeEdited(state: TaskState): string {
  const edited = state.edited === true && findStatus(state) === "draft";
  return edited ? ` · edited by ${state.proposed_by ?? ""}` : "";
}

/** `items`, each once, where it's first named. */
function listOnce(items: readonly string[]): string[] {
  return [...new Set(items)];
}

/**
 * What the details end with for the skills the agent gets: its `role`'s, then, after a `+`, its
 * `task`'s and the `mapped` ones, each once (` · skills: code-style + python, layers`); just one
 * side when the other has none, and nothing when neither has any.
 */
export function describeSkills(
  role: readonly string[],
  task: readonly string[],
  mapped: readonly string[],
): string {
  const given = listOnce([...role, ...task, ...mapped]);
  const split = listOnce(role).length;
  const sides = [given.slice(0, split), given.slice(split)].filter((side) => side.length > 0);
  const shown = sides.map((side) => side.join(", ")).join(" + ");
  return shown ? ` · skills: ${shown}` : "";
}

/**
 * The tasks waiting in a session's `activity` and what their rows say: the task about to run
 * while it waits for a coder, then each task whose checks wait for a slot, then each task one of
 * whose runs waits for free memory; a wait whose task isn't known says nothing.
 */
export function findWaitRows(activity: readonly Activity[]): TaskWait[] {
  const coder = findCoderWaitRow(activity);
  const others = SLOT_WAITS.flatMap(([kind, statuses]) =>
    activity.flatMap((wait) => {
      const taskId = wait.task_id ?? null;
      return wait.kind === kind && taskId !== null
        ? [{ taskId, note: describeWait(wait), statuses }]
        : [];
    }),
  );
  return [...(coder === null ? [] : [coder]), ...others];
}

/** The waits a task's own run makes, in the order rows note them, with the statuses they're for. */
const SLOT_WAITS: readonly [Activity["kind"], readonly TaskStatus[]][] = [
  ["waiting_for_checks", WAITS_FOR_CHECKS],
  ["waiting_for_memory", WAITS_FOR_MEMORY],
];

/**
 * The task about to run while `activity`'s task run waits for a coder, and what its row says:
 * `waiting: 3 coders busy`, or `waiting for a coder` while how many are busy isn't known.
 */
function findCoderWaitRow(activity: readonly Activity[]): TaskWait | null {
  const wait = activity.find((each) => each.kind === "waiting_for_coder");
  const taskId = activity.find((each) => each.kind === "task_run")?.task_id ?? null;
  if (wait === undefined || taskId === null) {
    return null;
  }
  return { taskId, note: describeCoderWait(wait.busy), statuses: WAITS_FOR_CODER };
}

/** A wait for a coder while `busy` coders hold the slots, or while that isn't known. */
function describeCoderWait(busy: number | null | undefined): string {
  return busy === null || busy === undefined
    ? CODER_WAIT
    : `waiting: ${countNoun(busy, "coder")} busy`;
}

/** What `state`'s row says beyond its task, as `context` has it, its review tasks by `index`. */
function noteRow(state: TaskState, context: RowContext, index: ReviewIndex): RowNotes {
  const wait = context.waits.find((each) => each.taskId === state.id);
  const agent = context.agents.find((each) => each.name === findRole(state));
  return {
    ...NO_NOTES,
    ...(wait === undefined ? {} : { waiting: wait.note, waitsWhile: wait.statuses }),
    ...(agent === undefined ? {} : findRoleNotes(agent)),
    merging: isWaitingToMerge(state, context.waitingToMerge) ? WAITING_TO_MERGE : null,
    mappedSkills: context.mappedSkills,
    strip: buildIndexedStrip(state.id, index),
    filedFrom: findIndexedFiledFrom(state.id, index),
  };
}

/** What a row says of its role, `agent`: the lane it runs in, its usage, its skills. */
function findRoleNotes(agent: AgentEntry): Pick<RowNotes, "lane" | "usageUnknown" | "roleSkills"> {
  return {
    lane: agent.lane ?? WORK_LANE,
    usageUnknown: agent.usage_known === false,
    roleSkills: agent.skills ?? [],
  };
}

/** The rows of `tasks`, each saying what `context` has of it, the session indexed once for all. */
export function buildTaskRows(tasks: readonly TaskState[], context: RowContext): TaskRow[] {
  const index = buildReviewIndex(context.tasks);
  return tasks.map((state) => buildTaskRow(state, noteRow(state, context, index)));
}

/** The lane `state`'s role runs in, as the catalog's `agents` say; none for a role not listed. */
export function findRoleLane(state: TaskState, agents: readonly AgentEntry[]): string | null {
  const agent = agents.find((each) => each.name === findRole(state));
  return agent === undefined ? null : findRoleNotes(agent).lane;
}

/** A row of the task list with the `task` it's of and the `lane` its role runs in, if known. */
export interface ListedRow {
  readonly task: TaskState;
  readonly row: TaskRow;
  readonly lane: string | null;
}

/** `listed`, in their order, a fix indented only under a task among them. */
export function fitFixIndents(listed: readonly ListedRow[]): ListedRow[] {
  const ids = new Set(listed.map(({ task }) => task.id));
  return listed.map(({ task, row, lane }) => ({
    task,
    lane,
    row: row.fix && !ids.has(task.fixes as string) ? { ...row, fix: false } : row,
  }));
}

/** Each role among the catalog's `agents`, with the lane it runs in, in their order. */
export function mapRoleLanes(agents: readonly AgentEntry[]): ReadonlyMap<string, string> {
  return new Map(agents.map((agent) => [agent.name, agent.lane ?? WORK_LANE]));
}

/**
 * The lanes some of `tasks` run in, as `lanes` gives each role's, in its order; a role it doesn't
 * list has no lane.
 */
export function listLanesPresent(
  tasks: readonly TaskState[],
  lanes: ReadonlyMap<string, string>,
): string[] {
  const used = new Set(tasks.map((state) => lanes.get(findRole(state))));
  return listOnce([...lanes.values()].filter((lane) => used.has(lane)));
}

/** Those of `tasks` whose role runs in `lane`, as `lanes` gives each role's; all for none. */
export function filterLane(
  tasks: readonly TaskState[],
  lanes: ReadonlyMap<string, string>,
  lane: string | null,
): readonly TaskState[] {
  return lane === null ? tasks : tasks.filter((state) => lanes.get(findRole(state)) === lane);
}

/**
 * The lane filter after `lane`: the first of the lanes `present` after all (none), each in turn,
 * then all again after the last; all, too, after a lane no longer present.
 */
export function stepLane(lane: string | null, present: readonly string[]): string | null {
  const cycle = [null, ...present];
  const index = cycle.indexOf(lane);
  return index === -1 ? null : (cycle[(index + 1) % cycle.length] ?? null);
}

/** The index of the topmost of `tasks` that's running or verifying; `null` if none is. */
export function findActiveTask(tasks: readonly TaskState[]): number | null {
  const index = tasks.findIndex((state) => ACTIVE_STATUSES.has(findStatus(state)));
  return index === -1 ? null : index;
}

/**
 * The task list's title, which says which sets and how many blocking findings of `holds` hold
 * merges, if any, whether it's held from `following`, and the `lane` it's narrowed to, if any:
 * `Task list · merges held: stress failed · held · review`, as the TUI's border title says.
 */
export function titleTaskList(
  following: Following,
  lane: string | null,
  holds: readonly MergeHold[] = [],
): string {
  const notes = [
    ...(holds.length > 0 ? [wordMergesHeld(holds)] : []),
    ...(following === "held" ? [HELD_NOTE] : []),
    ...(lane === null ? [] : [lane]),
  ];
  return [TASK_LIST_TITLE, ...notes].join(" · ");
}

/**
 * The muted note beside the task list card's head: the task it `follows` while `following`
 * (`following #8`), or that it's held, then the `lane` it's narrowed to, if any:
 * `held · review`. Empty while it follows no task and isn't narrowed. The merge hold the title
 * names shows in the top bar's pill instead.
 */
export function wordTaskListSub(
  following: Following,
  follows: string | null,
  lane: string | null,
): string {
  const notes = [
    ...(following === "held" ? [HELD_NOTE] : []),
    ...(following === "following" && follows !== null ? [`following #${follows}`] : []),
    ...(lane === null ? [] : [lane]),
  ];
  return notes.join(" · ");
}

/**
 * What the task list's title says while `holds` hold merges, as `orbit.tui.view.tasks.merges_held`
 * says it: `merges held: stress failed`, several sets joined with commas, then `blocking finding`,
 * or `blocking findings` for several. Commas rather than words, as the title has little room.
 */
export function wordMergesHeld(holds: readonly MergeHold[]): string {
  return `merges held: ${wordHoldReason(holds)}`;
}

/**
 * Why `holds` hold merges, as the task list's title words it after `merges held: `:
 * `stress failed`, several sets joined with commas, then `blocking finding` or `blocking findings`.
 */
export function wordHoldReason(holds: readonly MergeHold[]): string {
  const sets = holds.filter((hold) => !hasFinding(hold)).map((hold) => hold.set);
  const findings = holds.filter(hasFinding).length;
  const parts = [
    ...(sets.length > 0 ? [`${sets.join(", ")} failed`] : []),
    ...(findings > 0 ? [wordByCount(findings, "blocking finding")] : []),
  ];
  return parts.join(", ");
}

/**
 * The top bar's amber pill while `holds` hold merges, `Merges held: stress failed`; none while
 * nothing holds them.
 */
export function wordHoldPill(holds: readonly MergeHold[]): string | null {
  return holds.length === 0 ? null : `Merges held: ${wordHoldReason(holds)}`;
}

/**
 * What the session has spent, its `usage` (`1.2M tok · $0.84`), which the right panel's header
 * shows; empty when it has spent nothing.
 */
export function subtitleTaskList(usage: Usage): string {
  return isSpent(usage) ? usageLabel(usage) : "";
}

/**
 * The scroll position that brings row `index` just into view, with the row above it too where
 * there's room; `null` when it's in view already. `rows` are each row's top and height, and the
 * view shows `viewHeight` of them from `viewTop`.
 */
export function followTop(
  rows: readonly (readonly [number, number])[],
  index: number,
  viewTop: number,
  viewHeight: number,
): number | null {
  const [top, height] = rows[index] ?? [0, 0];
  const bottom = top + height;
  if (viewTop <= top && bottom <= viewTop + viewHeight) {
    return null;
  }
  if (top >= viewTop) {
    return Math.min(bottom - viewHeight, top);
  }
  const context = rows[index - 1]?.[0] ?? top;
  return bottom - context <= viewHeight ? context : top;
}

/** The title of the modal saying why `state` ended, by its id: stopped if cancelled, else failed. */
export function titleReason(state: TaskState): string {
  const ending = findStatus(state) === "cancelled" ? "stopped" : "failed";
  return `Why task ${state.id} ${ending}`;
}

/** Why `state` ended, in full: its reason, then a blank line and its detail, if it has one. */
export function describeReason(state: TaskState): string {
  const reason = state.reason ?? "";
  return state.reason_detail ? `${reason}\n\n${state.reason_detail}` : reason;
}

/** The accessible name of the button opening the menu of actions on the task `id`. */
export function wordTaskActions(id: string): string {
  return `Actions for task ${id}`;
}

/** The accessible name of the menu of actions on the task `id`. */
export function wordTaskMenu(id: string): string {
  return `Task ${id}`;
}
