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

export type TaskStatus = NonNullable<TaskState["status"]>;

export type Following = "following" | "held" | "picked";

export const TASK_LIST_TITLE = "Task list";
export const NEW_TASK_LABEL = "New task";
export const HELD_NOTE = "held";
export const USAGE_UNKNOWN = "usage unknown";
export const WAITING_TO_MERGE = "waiting to merge";
export const CODER_WAIT = "waiting for a coder";
export const REASON_HINT = "j/k scroll · y copy · esc close";

export const CLOSE_WHY_LABEL = "Close";

export const ACCEPT_LABEL = "Accept";
export const REMOVE_LABEL = "Remove";
export const EDIT_LABEL = "Edit";

export const WHY_LABEL = "why?";

export const BLOCKING_NOTE = "blocking";

const WORK_LANE = "work";
export const DEFAULT_ROLE = "coder";
const DEFAULT_LEVEL = "read";

const WAITS_FOR_CODER: readonly TaskStatus[] = ["pending"];

export const ACTIVE_STATUSES: ReadonlySet<TaskStatus> = new Set(["running", "verifying"]);

const WAITS_FOR_CHECKS: readonly TaskStatus[] = [...ACTIVE_STATUSES];
const WAITS_FOR_MEMORY: readonly TaskStatus[] = [...WAITS_FOR_CODER, ...WAITS_FOR_CHECKS];

export const QUEUED_STATUSES: ReadonlySet<TaskStatus> = new Set(["draft", "pending"]);

export const OPEN_STATUSES: ReadonlySet<TaskStatus> = new Set([
  ...QUEUED_STATUSES,
  ...ACTIVE_STATUSES,
]);

/** The note shows only while the task stands at one of `statuses`, so a stale wait says nothing. */
export interface TaskWait {
  readonly taskId: string;
  readonly note: string;
  readonly statuses: readonly TaskStatus[];
}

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

/** `tasks` is every task of the session, whose reviews the strips and fixes' origins read. */
export interface RowContext {
  readonly agents: readonly AgentEntry[];
  readonly waits: readonly TaskWait[];
  readonly waitingToMerge: readonly string[];
  readonly mappedSkills: readonly string[];
  readonly tasks: readonly TaskState[];
}

export function findStatus(state: TaskState): TaskStatus {
  return state.status ?? "pending";
}

/** Completed only, as orbit holds nothing but verified, completed work to merge. */
export function isWaitingToMerge(state: TaskState, waitingToMerge: readonly string[]): boolean {
  return findStatus(state) === "completed" && waitingToMerge.includes(state.id);
}

export function listWaitingToMerge(
  tasks: readonly TaskState[],
  waitingToMerge: readonly string[],
): string[] {
  const waiting = new Set(
    tasks.filter((task) => isWaitingToMerge(task, waitingToMerge)).map((task) => task.id),
  );
  return waitingToMerge.filter((id) => waiting.has(id));
}

export function isExplained(state: TaskState): boolean {
  return Boolean(state.reason);
}

export function isAcceptable(state: TaskState): boolean {
  return findStatus(state) === "draft";
}

export function findRole(state: TaskState): string {
  return state.task.role ?? DEFAULT_ROLE;
}

export function extractTitle(text: string): string {
  return text.trim().split(/\r?\n/, 1).join("").trim();
}

export interface TitledTask {
  readonly id: string;
  readonly title: string;
}

export function listTitles(tasks: readonly TaskState[]): TitledTask[] {
  return tasks.map((task) => ({ id: task.id, title: extractTitle(task.task.prompt) }));
}

export function settingsFields(settings: Settings = {}): [string, string] {
  const level = settings.workspace_level ?? DEFAULT_LEVEL;
  const web = (settings.web ?? true) ? " + web" : "";
  return [settings.model ?? "default", `${level}${web}`];
}

export function tagLane(lane: string | null): string {
  return lane === null || lane === WORK_LANE ? "" : lane;
}

export function tagRole(role: string, lane: string | null): string {
  return [role, tagLane(lane)].filter((part) => part !== "").join(" · ");
}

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

function describeLead(state: TaskState, filedFrom: FiledFrom | null): string {
  return filedFrom === null
    ? settingsFields(state.task.settings).join(" · ")
    : wordReviewedFrom(filedFrom.reviewed);
}

function describeFix(state: TaskState): string {
  const attempt = state.attempt ?? 0;
  return attempt ? ` · fix ${attempt}/${state.max_attempts ?? 0}` : "";
}

function describeSpent(state: TaskState, unknown: boolean): string {
  if (unknown) {
    return ` · ${USAGE_UNKNOWN}`;
  }
  const usage = state.usage ?? {};
  return isSpent(usage) ? ` · ${usageLabel(usage)}` : "";
}

function describeWaiting(state: TaskState, notes: RowNotes): string {
  const note = notes.waiting;
  return note !== null && notes.waitsWhile.includes(findStatus(state)) ? ` · ${note}` : "";
}

export function describeEdited(state: TaskState): string {
  const edited = state.edited === true && findStatus(state) === "draft";
  return edited ? ` · edited by ${state.proposed_by ?? ""}` : "";
}

function listOnce(items: readonly string[]): string[] {
  return [...new Set(items)];
}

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

const SLOT_WAITS: readonly [Activity["kind"], readonly TaskStatus[]][] = [
  ["waiting_for_checks", WAITS_FOR_CHECKS],
  ["waiting_for_memory", WAITS_FOR_MEMORY],
];

function findCoderWaitRow(activity: readonly Activity[]): TaskWait | null {
  const wait = activity.find((each) => each.kind === "waiting_for_coder");
  const taskId = activity.find((each) => each.kind === "task_run")?.task_id ?? null;
  if (wait === undefined || taskId === null) {
    return null;
  }
  return { taskId, note: describeCoderWait(wait.busy), statuses: WAITS_FOR_CODER };
}

function describeCoderWait(busy: number | null | undefined): string {
  return busy === null || busy === undefined
    ? CODER_WAIT
    : `waiting: ${countNoun(busy, "coder")} busy`;
}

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

function findRoleNotes(agent: AgentEntry): Pick<RowNotes, "lane" | "usageUnknown" | "roleSkills"> {
  return {
    lane: agent.lane ?? WORK_LANE,
    usageUnknown: agent.usage_known === false,
    roleSkills: agent.skills ?? [],
  };
}

export function buildTaskRows(tasks: readonly TaskState[], context: RowContext): TaskRow[] {
  const index = buildReviewIndex(context.tasks);
  return tasks.map((state) => buildTaskRow(state, noteRow(state, context, index)));
}

export function findRoleLane(state: TaskState, agents: readonly AgentEntry[]): string | null {
  const agent = agents.find((each) => each.name === findRole(state));
  return agent === undefined ? null : findRoleNotes(agent).lane;
}

export interface ListedRow {
  readonly task: TaskState;
  readonly row: TaskRow;
  readonly lane: string | null;
}

export function fitFixIndents(listed: readonly ListedRow[]): ListedRow[] {
  const ids = new Set(listed.map(({ task }) => task.id));
  return listed.map(({ task, row, lane }) => ({
    task,
    lane,
    row: row.fix && !ids.has(task.fixes as string) ? { ...row, fix: false } : row,
  }));
}

export function mapRoleLanes(agents: readonly AgentEntry[]): ReadonlyMap<string, string> {
  return new Map(agents.map((agent) => [agent.name, agent.lane ?? WORK_LANE]));
}

export function listLanesPresent(
  tasks: readonly TaskState[],
  lanes: ReadonlyMap<string, string>,
): string[] {
  const used = new Set(tasks.map((state) => lanes.get(findRole(state))));
  return listOnce([...lanes.values()].filter((lane) => used.has(lane)));
}

export function filterLane(
  tasks: readonly TaskState[],
  lanes: ReadonlyMap<string, string>,
  lane: string | null,
): readonly TaskState[] {
  return lane === null ? tasks : tasks.filter((state) => lanes.get(findRole(state)) === lane);
}

export function stepLane(lane: string | null, present: readonly string[]): string | null {
  const cycle = [null, ...present];
  const index = cycle.indexOf(lane);
  return index === -1 ? null : (cycle[(index + 1) % cycle.length] ?? null);
}

export function findActiveTask(tasks: readonly TaskState[]): number | null {
  const index = tasks.findIndex((state) => ACTIVE_STATUSES.has(findStatus(state)));
  return index === -1 ? null : index;
}

export function titleTaskList(
  following: Following,
  lane: string | null,
  holds: readonly MergeHold[] = [],
): string {
  const notes = [
    ...(holds.length > 0 ? [wordMergesHeld(holds)] : []),
    ...(following === "following" ? [] : [HELD_NOTE]),
    ...(lane === null ? [] : [lane]),
  ];
  return [TASK_LIST_TITLE, ...notes].join(" · ");
}

/** Unlike the title, it leaves out the merge holds, which the top bar's pill shows instead. */
export function wordTaskListSub(
  following: Following,
  follows: string | null,
  lane: string | null,
): string {
  const notes = [
    ...(following === "following" ? [] : [HELD_NOTE]),
    ...(following === "following" && follows !== null ? [`following #${follows}`] : []),
    ...(lane === null ? [] : [lane]),
  ];
  return notes.join(" · ");
}

export function wordMergesHeld(holds: readonly MergeHold[]): string {
  return `merges held: ${wordHoldReason(holds)}`;
}

/** Joined with commas rather than words, as the title has little room. */
export function wordHoldReason(holds: readonly MergeHold[]): string {
  const sets = holds.filter((hold) => !hasFinding(hold)).map((hold) => hold.set);
  const findings = holds.filter(hasFinding).length;
  const parts = [
    ...(sets.length > 0 ? [`${sets.join(", ")} failed`] : []),
    ...(findings > 0 ? [wordByCount(findings, "blocking finding")] : []),
  ];
  return parts.join(", ");
}

export function wordHoldPill(holds: readonly MergeHold[]): string | null {
  return holds.length === 0 ? null : `Merges held: ${wordHoldReason(holds)}`;
}

export function subtitleTaskList(usage: Usage): string {
  return isSpent(usage) ? usageLabel(usage) : "";
}

/**
 * `rows` holds each row's top and height. Brings row `index` into view with the row above it where
 * there's room; `null` while it's in view already.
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

export function titleReason(state: TaskState): string {
  const ending = findStatus(state) === "cancelled" ? "stopped" : "failed";
  return `Why task ${state.id} ${ending}`;
}

export function describeReason(state: TaskState): string {
  const reason = state.reason ?? "";
  return state.reason_detail ? `${reason}\n\n${state.reason_detail}` : reason;
}

export function wordTaskActions(id: string): string {
  return `Actions for task ${id}`;
}

export function wordTaskMenu(id: string): string {
  return `Task ${id}`;
}
