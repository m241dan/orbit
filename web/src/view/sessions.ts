import type {
  ActivateSession,
  Activity,
  Attach,
  NewSession,
  SessionSummary,
  TaskState,
} from "../protocol";
import { findById } from "../state/ids";
import { clockTime, localTime, wordDate } from "./clock";
import { type ConfirmNotice, noticeConfirm } from "./confirm";
import { isSpent, usageLabel } from "./usage";
import { countNoun, joinInWords, wordByCount } from "./wording";
import { activeSession, coderPlace, findWait } from "./workspaces";

export const SESSIONS_TITLE = "Sessions";
export const NEW_SESSION_LABEL = "New session";
export const RESUME_PREFIX = "Resume ";
export const NAME_PLACEHOLDER = "Name (empty: the date and time)";
export const NAME_LABEL = "Session name";
export const START_LABEL = "Start";
export const SAVE_LABEL = "Save";
export const CURRENT_MARK = "● ";
export const LOCKED_NOTE = "open in another orbit";
export const ACTIVE_NOTE = "active";
export const RUNNING_NOTE = "running";
export const PAUSED_PREFIX = "run paused";
export const RENAME_LABEL = "Rename";
export const DELETE_LABEL = "Delete";
export const DELETE_TITLE = "Delete session";
export const DELETE_YES = "delete";
export const OPEN_UNDELETABLE = "Can't delete the open session.";
export const LIST_HINT = "j/k move · enter open · r rename · x delete · esc close";
export const STARTUP_HINT = "j/k move · enter open · r rename · x delete · esc back";
export const NAME_HINT = "enter start · esc back";
export const RENAME_HINT = "enter rename · esc back";
export const DEFAULT_RUNTIME = "claude";

const PAUSED_REASONS: Readonly<Record<string, (runtime: string) => string>> = {
  api_unavailable: (runtime) => `: ${runtime}'s API isn't answering; trying again at`,
  usage_limit: (runtime) => `: usage limit on ${runtime}; starts again at`,
};
const PAUSED_UNKNOWN = "; starts again at";

export type CountedStatus = NonNullable<TaskState["status"]>;

const COUNT_ORDER: readonly CountedStatus[] = [
  "completed",
  "unverified",
  "gave_up",
  "cancelled",
  "error",
  "verifying",
  "running",
  "pending",
  "draft",
];

export interface TaskCount {
  readonly status: CountedStatus;
  readonly count: number;
}

export interface SessionWork {
  readonly counts: readonly TaskCount[];
  readonly cost: string;
}

export const NO_WORK: SessionWork = { counts: [], cost: "" };

export const NOTE_SEPARATOR = " · ";

type WaitKind = "waiting_for_coder" | "waiting_for_checks" | "waiting_for_memory";

export type Work = Activity & { readonly kind: Exclude<Activity["kind"], WaitKind> };

const ACTIVITY_WORDS: Readonly<Record<Work["kind"], string>> = {
  task_run: "a task",
  review: "the review of a task",
  planner: "the planner",
  startup_check: "the startup check",
};

const WAIT_KINDS: readonly string[] = [
  "waiting_for_coder",
  "waiting_for_checks",
  "waiting_for_memory",
];

const GIGABYTE = 10 ** 9;

/** Until `joined`, the app views no session there, and `attached` is the active one to resume. */
export interface Viewing {
  readonly workspace: string;
  readonly attached: string | null;
  readonly joined: boolean;
}

export function findViewing(
  workspace: string,
  sessions: readonly SessionSummary[],
  place: { readonly workspace: string | null; readonly session: string | null },
): Viewing {
  if (place.workspace === workspace && place.session !== null) {
    return { workspace, attached: place.session, joined: true };
  }
  return { workspace, attached: activeSession(sessions)?.id ?? null, joined: false };
}

export interface SessionRow {
  readonly kind: "session";
  readonly summary: SessionSummary;
  readonly attached: boolean;
  readonly resume: boolean;
}

export interface NewSessionRow {
  readonly kind: "new";
}

export type PickerRow = SessionRow | NewSessionRow;

export const NEW_SESSION_ROW: NewSessionRow = { kind: "new" };

export interface RowChanges {
  readonly renamable: boolean;
  readonly deletable: boolean;
}

export interface ListedRow {
  readonly key: string;
  readonly label: string;
  readonly active: boolean;
  readonly work: SessionWork;
  readonly openable: boolean;
  readonly changes: RowChanges | null;
}

export function describeListedRow(row: PickerRow): ListedRow {
  if (row.kind === "new") {
    return {
      key: "",
      label: NEW_SESSION_LABEL,
      active: false,
      work: NO_WORK,
      openable: true,
      changes: null,
    };
  }
  const { summary, attached } = row;
  return {
    key: summary.id,
    label: sessionLabel(row),
    active: summary.active === true,
    work: describeWork(summary),
    openable: canOpen(summary),
    changes: {
      renamable: findRenameRefusal(summary) === null,
      deletable: findDeleteRefusal(summary, attached) === null,
    },
  };
}

export function pickerRows(
  sessions: readonly SessionSummary[],
  viewing: Viewing,
  startup: boolean,
): PickerRow[] {
  const attached = viewing.attached;
  const resuming = startup || !viewing.joined;
  const first = sessions.filter((summary) => summary.id === attached);
  const others = sessions.filter((summary) => summary.id !== attached);
  const rows = [...first, ...others].map(
    (summary): SessionRow => ({
      kind: "session",
      summary,
      attached: viewing.joined && summary.id === attached,
      resume: resuming && summary.id === attached,
    }),
  );
  return [...rows, NEW_SESSION_ROW];
}

export function sessionLabel(row: SessionRow, timeZone?: string): string {
  const { summary, attached, resume } = row;
  const mark = attached ? CURRENT_MARK : "";
  const name = resume ? RESUME_PREFIX + summary.name : summary.name;
  return mark + [name, ...details(summary, attached, timeZone)].join(NOTE_SEPARATOR);
}

export interface LabelPart {
  readonly text: string;
  readonly active: boolean;
}

/** The parts join back into `label`, the note that the session is active its own part. */
export function splitSessionLabel(label: string, active: boolean): LabelPart[] {
  const [name = "", ...notes] = label.split(NOTE_SEPARATOR);
  const at = active ? notes.indexOf(ACTIVE_NOTE) : -1;
  if (at < 0) {
    return [{ text: label, active: false }];
  }
  const before = [name, ...notes.slice(0, at)].join(NOTE_SEPARATOR) + NOTE_SEPARATOR;
  const after = notes.slice(at + 1).map((note) => NOTE_SEPARATOR + note);
  return [
    { text: before, active: false },
    { text: ACTIVE_NOTE, active: true },
    ...(after.length === 0 ? [] : [{ text: after.join(""), active: false }]),
  ];
}

export function describeWork(summary: SessionSummary): SessionWork {
  if (!canOpen(summary)) {
    return NO_WORK;
  }
  return { counts: taskCounts(summary.counts ?? {}), cost: wordSessionCost(summary) };
}

function wordSessionCost(summary: SessionSummary): string {
  const usage = summary.usage ?? {};
  return isSpent(usage) ? usageLabel(usage) : "";
}

export function canOpen(summary: SessionSummary): boolean {
  return summary.locked !== true && (summary.unreadable ?? null) === null;
}

/** The backend's refusal, in its words, if it would refuse. */
export function findRenameRefusal(summary: SessionSummary): string | null {
  const unreadable = summary.unreadable ?? null;
  if (unreadable !== null) {
    return `Can't rename the session ${summary.id}: ${unreadable}.`;
  }
  return summary.locked === true ? wordLocked(summary.name, "rename") : null;
}

/** The backend's refusal, in its words, if it would refuse. */
export function findDeleteRefusal(summary: SessionSummary, attached: boolean): string | null {
  if (summary.active === true) {
    return OPEN_UNDELETABLE;
  }
  if (summary.locked === true) {
    return wordLocked(summary.name, "delete");
  }
  const others = otherViewers(summary, attached);
  if (others === 0) {
    return null;
  }
  const frontends = countNoun(others, "other frontend");
  return `Can't delete "${summary.name}": ${frontends} ${wordByCount(others, "views", "view")} it.`;
}

function wordLocked(name: string, action: string): string {
  return `Can't ${action} "${name}": it's open in another orbit.`;
}

export function confirmDelete(name: string): ConfirmNotice {
  const message = `Delete "${name}"? Its tasks and review state are gone for good.`;
  return noticeConfirm({ title: DELETE_TITLE, message, yes: DELETE_YES });
}

function details(summary: SessionSummary, attached: boolean, timeZone?: string): string[] {
  if ((summary.unreadable ?? null) !== null) {
    return [`unreadable: ${summary.unreadable}`];
  }
  const when = summary.last_active ? [localTime(summary.last_active, timeZone)] : [];
  if (summary.locked === true) {
    return [...when, LOCKED_NOTE];
  }
  return [...when, ...stateNotes(summary, attached, timeZone)];
}

export function stateNotes(
  summary: SessionSummary,
  attached: boolean,
  timeZone?: string,
): string[] {
  return [
    summary.active === true ? ACTIVE_NOTE : "",
    runningNote(summary),
    pausedWords(summary, timeZone) ?? "",
    viewedNote(summary, attached),
  ].filter(Boolean);
}

function viewedNote(summary: SessionSummary, attached: boolean): string {
  const others = otherViewers(summary, attached);
  return others > 0 ? `viewed by ${others}` : "";
}

function runningNote(summary: SessionSummary): string {
  if (summary.state !== "running") {
    return "";
  }
  const wait = findWait(summary.activity ?? []);
  return wait === null ? RUNNING_NOTE : describeWait(wait);
}

function otherViewers(summary: SessionSummary, attached: boolean): number {
  return Math.max((summary.viewers ?? 0) - (attached ? 1 : 0), 0);
}

export function describeWait(wait: Activity): string {
  if (wait.kind === "waiting_for_memory") {
    return memoryWait(wait);
  }
  const what = wait.kind === "waiting_for_coder" ? "waiting for a coder" : "waiting for checks";
  const place = coderPlace(wait.position ?? null);
  return place === null ? what : `${what}: ${place} in line`;
}

function memoryWait(wait: Activity): string {
  const { free_bytes: free = null, needed_bytes: needed = null } = wait;
  if (free === null || needed === null) {
    return "waiting for memory";
  }
  return `waiting for memory: ${gigabytes(free)} free, needs ${gigabytes(needed)}`;
}

export function gigabytes(count: number): string {
  const tenths = Math.round((count * 10) / GIGABYTE);
  const whole = Math.floor(tenths / 10);
  return tenths % 10 === 0 ? `${whole} GB` : `${whole}.${tenths % 10} GB`;
}

export function pausedWords(summary: SessionSummary, timeZone?: string): string | null {
  const until = summary.paused_until ?? null;
  if (until === null) {
    return null;
  }
  return `${PAUSED_PREFIX}${pausedReason(summary)} ${clockTime(until, timeZone)}`;
}

function pausedReason(summary: SessionSummary): string {
  const reason = PAUSED_REASONS[summary.paused_for ?? ""];
  return reason === undefined ? PAUSED_UNKNOWN : reason(summary.paused_runtime || DEFAULT_RUNTIME);
}

const AGE_UNITS: readonly (readonly [number, string])[] = [
  [24 * 60 * 60_000, "d"],
  [60 * 60_000, "h"],
  [60_000, "m"],
];

const AGE_WEEK_MS = 7 * 24 * 60 * 60_000;

export function wordAge(
  lastActive: string | null | undefined,
  now: number,
  timeZone?: string,
): string | null {
  const when = Date.parse(lastActive ?? "");
  if (Number.isNaN(when)) {
    return null;
  }
  const age = now - when;
  if (age >= AGE_WEEK_MS) {
    return wordDate(when, now, timeZone);
  }
  const unit = AGE_UNITS.find(([length]) => age >= length);
  return unit === undefined ? "now" : `${Math.floor(age / unit[0])}${unit[1]}`;
}

export function taskCounts(counts: Readonly<Record<string, number>>): TaskCount[] {
  return COUNT_ORDER.map((status) => ({ status, count: counts[status] ?? 0 })).filter(
    ({ count }) => count > 0,
  );
}

export function pickedCommands(
  picked: SessionSummary,
  sessions: readonly SessionSummary[],
  attached: string | null,
  workspace: string,
): (Attach | ActivateSession)[] {
  if (picked.id === attached) {
    return [];
  }
  const attach: Attach = { type: "attach", workspace, session: picked.id };
  if (picked.active === true || !isFree(sessions, attached)) {
    return [attach];
  }
  return [attach, { type: "activate_session", session: picked.id }];
}

function isFree(sessions: readonly SessionSummary[], attached: string | null): boolean {
  const active = activeSession(sessions);
  if (active === null) {
    return true;
  }
  return (active.state ?? "idle") === "idle" && otherViewers(active, active.id === attached) === 0;
}

export function isViewedOnly(
  commands: readonly (Attach | ActivateSession | NewSession)[],
  sessions: readonly SessionSummary[],
): boolean {
  const [only, ...rest] = commands;
  return only?.type === "attach" && rest.length === 0 && isReadOnly(sessions, only.session);
}

export function startingCommands(name: string | null, viewing: Viewing): (Attach | NewSession)[] {
  const start: NewSession = { type: "new_session", name };
  if (viewing.joined || viewing.attached === null) {
    return [start];
  }
  return [{ type: "attach", workspace: viewing.workspace, session: viewing.attached }, start];
}

export type SessionsBoxKind = "list" | "naming" | "renaming" | "deleting";

export function sessionsHint(startup: boolean, box: SessionsBoxKind): string {
  if (box === "naming") {
    return NAME_HINT;
  }
  if (box === "renaming") {
    return RENAME_HINT;
  }
  return startup ? STARTUP_HINT : LIST_HINT;
}

export function labelNameBox(box: SessionsBoxKind): string {
  return box === "renaming" ? SAVE_LABEL : START_LABEL;
}

export function isReadOnly(sessions: readonly SessionSummary[], session: string | null): boolean {
  const summary = findById(sessions, session);
  return summary !== null && summary.active !== true;
}

export function viewingMark(name: string, active: string | null, running: string | null): string {
  if (active === null) {
    return `viewing ${name}, not the active session (enter to switch)`;
  }
  if (running === null) {
    return `viewing ${name}; ${active} is idle (enter to switch)`;
  }
  return `viewing ${name}; ${active} is ${running} (enter to switch when it's idle)`;
}

export const ACTIVATION_TITLE = "Not the active session";
export const ACTIVATE_CHOICE = "Make this the active session";
export const JUST_LOOK_CHOICE = "Just look";

export interface ActivationOffer extends ConfirmNotice {
  readonly session: string;
}

export function wordActivation(viewed: string, open: string, running: string | null): string {
  if (running !== null) {
    return `${open} is ${running}; you can switch once it's idle.`;
  }
  return `${viewed} is a read-only view; ${open} is the active session, which runs work.`;
}

export function offerActivation(
  session: string,
  viewed: string,
  open: string,
  running: string | null,
): ActivationOffer {
  const choices = running === null ? [ACTIVATE_CHOICE, JUST_LOOK_CHOICE] : [JUST_LOOK_CHOICE];
  const message = wordActivation(viewed, open, running);
  return { session, title: ACTIVATION_TITLE, message, choices };
}

export function offerIdleNow(session: string, open: string): ActivationOffer {
  const choices = [ACTIVATE_CHOICE, JUST_LOOK_CHOICE];
  return { session, title: ACTIVATION_TITLE, message: `${open} is idle now.`, choices };
}

export function findTurnedIdle(sessions: readonly SessionSummary[], held: string): string | null {
  const active = activeSession(sessions);
  if (active === null || active.id === held || active.state !== "idle") {
    return null;
  }
  return active.name;
}

export function runningWords(sessions: readonly SessionSummary[]): string | null {
  const active = activeSession(sessions);
  if (active === null || active.state !== "running") {
    return null;
  }
  return stateWords(active.activity ?? []);
}

export interface RunPill {
  readonly words: string;
  readonly title: string;
}

export function wordRunPill(agents: number): RunPill {
  const run = "Run in progress";
  if (agents === 0) {
    return { words: run, title: run };
  }
  const counted = countNoun(agents, "agent");
  return { words: counted, title: `${run} · ${counted}` };
}

export function stateWords(activity: readonly Activity[]): string {
  const wait = findWait(activity);
  const work = activity.filter(isWork);
  if (wait === null) {
    return `running ${activityWords(work)}`;
  }
  const others = work.filter((each) => each.kind !== "task_run");
  const waiting = describeWait(wait);
  return others.length > 0 ? `running ${activityWords(others)} and ${waiting}` : waiting;
}

export function activityWords(activity: readonly Work[]): string {
  const words = activity.map((each) => ACTIVITY_WORDS[each.kind]);
  return words.length > 0 ? joinInWords(words) : "work";
}

function isWork(activity: Activity): activity is Work {
  return !WAIT_KINDS.includes(activity.kind);
}
