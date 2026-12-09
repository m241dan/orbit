/**
 * The session picker's rules, ported from `orbit.tui.view.sessions`: which rows it lists, what
 * each says, and what picking one or starting a new session sends.
 */

import type {
  ActivateSession,
  Activity,
  Attach,
  NewSession,
  SessionSummary,
  TaskState,
} from "../protocol";
import { CONFIRM_NO, type ConfirmNotice, confirmHint, joinInWords } from "./confirm";
import { isSpent, usageLabel } from "./usage";
import { activeSession, coderPlace, countNoun, findWait } from "./workspaces";

export const SESSIONS_TITLE = "Sessions";
export const NEW_SESSION_LABEL = "New session";
export const RESUME_PREFIX = "Resume ";
export const NAME_PLACEHOLDER = "Name (empty: the date and time)";
export const NAME_LABEL = "Session name";
export const START_LABEL = "Start";
/** What the name box's button says while renaming a session. */
export const SAVE_LABEL = "Save";
export const CURRENT_MARK = "● ";
export const LOCKED_NOTE = "open in another orbit";
export const ACTIVE_NOTE = "active";
export const RUNNING_NOTE = "running";
export const PAUSED_PREFIX = "run paused";
export const RENAME_LABEL = "Rename";
export const DELETE_LABEL = "Delete";
export const DELETE_TITLE = "Delete session";
/** What `y` does in the delete's confirmation. */
export const DELETE_YES = "delete";
/** Why the open session can't be deleted, as the backend says. */
export const OPEN_UNDELETABLE = "Can't delete the open session.";
/** The picker's hint while `esc` closes it, keeping the session viewed. */
export const LIST_HINT = "j/k move · enter open · r rename · x delete · esc close";
/** The picker's hint at startup, where `esc` goes back to the workspace picker. */
export const STARTUP_HINT = "j/k move · enter open · r rename · x delete · esc back";
/** The name box's hint, naming a new session. */
export const NAME_HINT = "enter start · esc back";
/** The name box's hint, renaming a session. */
export const RENAME_HINT = "enter rename · esc back";
/** The runtime a paused run is on when it doesn't say, the protocol's default. */
export const DEFAULT_RUNTIME = "claude";

/** What a paused run says of why it's paused, by reason, before the time it starts again. */
const PAUSED_REASONS: Readonly<Record<string, (runtime: string) => string>> = {
  api_unavailable: (runtime) => `: ${runtime}'s API isn't answering; trying again at`,
  usage_limit: (runtime) => `: usage limit on ${runtime}; starts again at`,
};
const PAUSED_UNKNOWN = "; starts again at";

/** A status a session counts its tasks at. */
export type CountedStatus = NonNullable<TaskState["status"]>;

/** The order a session's task counts are shown in: finished work first, then what's to do. */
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

/** How many of a session's tasks, `count`, stand at `status`. */
export interface TaskCount {
  readonly status: CountedStatus;
  readonly count: number;
}

/**
 * What a session's row says of its work after the rest: how many of its tasks stand at each
 * status, `counts`, and what they cost, `cost`, empty while nothing's spent.
 */
export interface SessionWork {
  readonly counts: readonly TaskCount[];
  readonly cost: string;
}

/** The work of a row that says none: no tasks counted, nothing spent. */
export const NO_WORK: SessionWork = { counts: [], cost: "" };

/** What separates the notes of a session's row: `main · active · running`. */
export const NOTE_SEPARATOR = " · ";

/** The kinds of activity that are waits rather than work. */
type WaitKind = "waiting_for_coder" | "waiting_for_checks" | "waiting_for_memory";

/** Activity that's work rather than a wait. */
export type Work = Activity & { readonly kind: Exclude<Activity["kind"], WaitKind> };

/** What each kind of work in a session's activity is, in words; tasks go unnumbered. */
const ACTIVITY_WORDS: Readonly<Record<Work["kind"], string>> = {
  task_run: "a task",
  review: "the review of a task",
  planner: "the planner",
  startup_check: "the startup check",
};

/** The kinds of activity that are waits, as a list to look in. */
const WAIT_KINDS: readonly string[] = [
  "waiting_for_coder",
  "waiting_for_checks",
  "waiting_for_memory",
];

/** The bytes in a GB, as memory is worded. */
const GIGABYTE = 10 ** 9;

/**
 * Which session, `attached`, of the workspace `workspace` the app views; unless it has
 * `joined` the workspace, it views none there yet, and `attached` is the active session it
 * would resume.
 */
export interface Viewing {
  readonly workspace: string;
  readonly attached: string | null;
  readonly joined: boolean;
}

/**
 * What the picker of the workspace `workspace`, with `sessions`, views: the session `session`
 * if the app is `on` that workspace viewing one, else its active session to resume, unjoined.
 */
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

/**
 * A session's row of the picker: the session `summary`, marked if it's the one the app views,
 * `attached`, and saying `Resume` if it's to be `resume`d.
 */
export interface SessionRow {
  readonly kind: "session";
  readonly summary: SessionSummary;
  readonly attached: boolean;
  readonly resume: boolean;
}

/** The picker's last row, `New session`, which names a new session. */
export interface NewSessionRow {
  readonly kind: "new";
}

/** A row of the picker: a session's, or `New session`. */
export type PickerRow = SessionRow | NewSessionRow;

/** The `New session` row. */
export const NEW_SESSION_ROW: NewSessionRow = { kind: "new" };

/** Whether a saved session's row can be renamed and deleted, as its buttons offer. */
export interface RowChanges {
  readonly renamable: boolean;
  readonly deletable: boolean;
}

/**
 * A row the session picker lists: its key, what it says, whether it's the active session, then
 * its work, whether it can be opened, and, for a saved session's, whether it can be renamed and
 * deleted; none for `New session`.
 */
export interface ListedRow {
  readonly key: string;
  readonly label: string;
  readonly active: boolean;
  readonly work: SessionWork;
  readonly openable: boolean;
  readonly changes: RowChanges | null;
}

/**
 * What the session picker lists of `row`: its key, what it says, whether it's the active session,
 * whether it can be opened, and whether a saved session's can be renamed and deleted.
 */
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

/**
 * The rows the picker lists of `sessions` from `viewing`: the session attached first, marked
 * once the app has joined the workspace, and to resume at `startup` or before it has joined,
 * then the others as `sessions` has them, the most recently active first, and `New session`
 * last.
 */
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

/**
 * Where the highlight on row `highlighted` of rows listing the sessions `shown`, then `New
 * session`, goes once the rows list the sessions `keys` instead, as
 * `orbit.tui.view.common.kept_highlight` says: on the session it was on, or, once that's gone,
 * on the row where it was, kept within the sessions; on `New session` if it was there, or once
 * no session is left.
 */
export function keptHighlight(
  shown: readonly string[],
  highlighted: number,
  keys: readonly string[],
): number {
  const key = shown[highlighted];
  if (key === undefined) {
    return keys.length;
  }
  const index = keys.indexOf(key);
  return index >= 0 ? index : Math.max(0, Math.min(highlighted, keys.length - 1));
}

/**
 * What `row` says before its work: the mark of the session attached, then `Resume` if it's to be
 * resumed, the name and what's known of the session, times in `timeZone`, the local one by
 * default.
 */
export function sessionLabel(row: SessionRow, timeZone?: string): string {
  const { summary, attached, resume } = row;
  const mark = attached ? CURRENT_MARK : "";
  const name = resume ? RESUME_PREFIX + summary.name : summary.name;
  return mark + [name, ...details(summary, attached, timeZone)].join(NOTE_SEPARATOR);
}

/** A part of a session row's label: its words, and whether they're the note that it's active. */
export interface LabelPart {
  readonly text: string;
  readonly active: boolean;
}

/**
 * The parts of a session row's `label`, the note that the session is active its own part while
 * it's `active`, the notes' separators kept in the parts around it, so the parts make the label.
 */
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

/**
 * What `summary`'s row says of its work after its label: how many of its tasks stand at each
 * status, and what they cost; none for a session that's unreadable or open in another orbit.
 */
export function describeWork(summary: SessionSummary): SessionWork {
  if (!canOpen(summary)) {
    return NO_WORK;
  }
  return { counts: taskCounts(summary.counts ?? {}), cost: wordSessionCost(summary) };
}

/** What `summary`'s tasks cost, while it has spent some. */
function wordSessionCost(summary: SessionSummary): string {
  const usage = summary.usage ?? {};
  return isSpent(usage) ? usageLabel(usage) : "";
}

/** Whether `summary`'s session can be opened: it's readable and no other orbit has it. */
export function canOpen(summary: SessionSummary): boolean {
  return summary.locked !== true && (summary.unreadable ?? null) === null;
}

/**
 * Why `summary`'s session can't be renamed, as the backend says, if it can't: it's unreadable,
 * or open in another orbit.
 */
export function findRenameRefusal(summary: SessionSummary): string | null {
  const unreadable = summary.unreadable ?? null;
  if (unreadable !== null) {
    return `Can't rename the session ${summary.id}: ${unreadable}.`;
  }
  return summary.locked === true ? wordLocked(summary.name, "rename") : null;
}

/**
 * Why `summary`'s session can't be deleted, as the backend says, if it can't: it's the open
 * session, it's open in another orbit, or another frontend views it, besides this one if
 * `attached`. An unreadable one can be deleted.
 */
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
  const frontends = others === 1 ? "1 other frontend views" : `${others} other frontends view`;
  return `Can't delete "${summary.name}": ${frontends} it.`;
}

/** Why the user can't `action` the session `name` while another orbit has it open. */
function wordLocked(name: string, action: string): string {
  return `Can't ${action} "${name}": it's open in another orbit.`;
}

/**
 * The modal asking before deleting the session `name`, with the keys it takes, cancelling first,
 * so `esc` and a stray `enter` cancel.
 */
export function confirmDelete(name: string): ConfirmNotice {
  const message = `Delete "${name}"? Its tasks and review state are gone for good.`;
  return {
    title: DELETE_TITLE,
    message: `${message} (${confirmHint(DELETE_YES)})`,
    choices: [CONFIRM_NO, DELETE_YES],
    primary: DELETE_YES,
  };
}

/** What the row says after the name, of a session the app views if `attached`. */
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

/**
 * Whether `summary`'s session is the active one, whether it runs work or waits, whether its run
 * is paused, until a time in `timeZone`, and how many other frontends view it, besides this one
 * if `attached`: `active · running · viewed by 2`.
 */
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

/** How many other frontends view `summary`'s session, `viewed by 2`, if any do. */
function viewedNote(summary: SessionSummary, attached: boolean): string {
  const others = otherViewers(summary, attached);
  return others > 0 ? `viewed by ${others}` : "";
}

/** What `summary`'s session says while it runs: `running`, or the wait it waits in. */
function runningNote(summary: SessionSummary): string {
  if (summary.state !== "running") {
    return "";
  }
  const wait = findWait(summary.activity ?? []);
  return wait === null ? RUNNING_NOTE : describeWait(wait);
}

/** How many frontends view `summary`'s session besides this one, which views it if `attached`. */
function otherViewers(summary: SessionSummary, attached: boolean): number {
  return Math.max((summary.viewers ?? 0) - (attached ? 1 : 0), 0);
}

/**
 * `wait`, for a coder or for checks, at its position in line, in words: `waiting for a coder:
 * 2nd in line`, `waiting for checks: next in line` at 1, and just `waiting for checks` without
 * a position; for free memory, how much is free and how much is needed: `waiting for memory:
 * 1.2 GB free, needs 2 GB`.
 */
export function describeWait(wait: Activity): string {
  if (wait.kind === "waiting_for_memory") {
    return memoryWait(wait);
  }
  const what = wait.kind === "waiting_for_coder" ? "waiting for a coder" : "waiting for checks";
  const place = coderPlace(wait.position ?? null);
  return place === null ? what : `${what}: ${place} in line`;
}

/** `wait` for free memory in words, with how much is free and needed if known. */
function memoryWait(wait: Activity): string {
  const { free_bytes: free = null, needed_bytes: needed = null } = wait;
  if (free === null || needed === null) {
    return "waiting for memory";
  }
  return `waiting for memory: ${gigabytes(free)} free, needs ${gigabytes(needed)}`;
}

/** `count` bytes in GB, to one decimal, dropped when it's 0: `1.2 GB`, `2 GB`. */
export function gigabytes(count: number): string {
  const tenths = Math.round((count * 10) / GIGABYTE);
  const whole = Math.floor(tenths / 10);
  return tenths % 10 === 0 ? `${whole} GB` : `${whole}.${tenths % 10} GB`;
}

/**
 * What `summary`'s session says of its run while it's paused, until a time in `timeZone`:
 * `run paused: usage limit on claude; starts again at 18:01`; none while it isn't paused.
 */
export function pausedWords(summary: SessionSummary, timeZone?: string): string | null {
  const until = summary.paused_until ?? null;
  if (until === null) {
    return null;
  }
  return `${PAUSED_PREFIX}${pausedReason(summary)} ${clockTime(until, timeZone)}`;
}

/** Why `summary`'s run is paused, on its runtime, the default one if it names none. */
function pausedReason(summary: SessionSummary): string {
  const reason = PAUSED_REASONS[summary.paused_for ?? ""];
  return reason === undefined ? PAUSED_UNKNOWN : reason(summary.paused_runtime || DEFAULT_RUNTIME);
}

/** The formatters `timeParts` built, by time zone (`undefined` for the local one), to reuse. */
const TIME_FORMATS = new Map<string | undefined, Intl.DateTimeFormat>();

/** The formatter of month, day, hour and minute in `timeZone`, built once per zone. */
function timeFormat(timeZone: string | undefined): Intl.DateTimeFormat {
  const cached = TIME_FORMATS.get(timeZone);
  if (cached !== undefined) {
    return cached;
  }
  const format = new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    ...(timeZone === undefined ? {} : { timeZone }),
  });
  TIME_FORMATS.set(timeZone, format);
  return format;
}

/** The parts of the time `when` in `timeZone`, the local one by default, by type. */
function timeParts(when: string, timeZone?: string): Readonly<Record<string, string>> {
  const parts = timeFormat(timeZone).formatToParts(new Date(when));
  return Object.fromEntries(parts.map((part) => [part.type, part.value]));
}

/** `when` in `timeZone`, the local one by default, such as `Oct 16 18:02`. */
export function localTime(when: string, timeZone?: string): string {
  const parts = timeParts(when, timeZone);
  return `${parts.month} ${parts.day} ${parts.hour}:${parts.minute}`;
}

/** The units a session's age is counted in under a week, each with its length and suffix. */
const AGE_UNITS: readonly (readonly [number, string])[] = [
  [24 * 60 * 60_000, "d"],
  [60 * 60_000, "h"],
  [60_000, "m"],
];

/** How old an age may be and still be counted in days, rather than dated. */
const AGE_WEEK_MS = 7 * 24 * 60 * 60_000;

/**
 * How long ago a session was `lastActive`, by `now`, as the nav's row says it: `now` under a
 * minute, then `12m`, `3h`, `2d` under a week, then its date in `timeZone`, the local one by
 * default, `Nov 28`, with the year once it isn't `now`'s: `Nov 28, 2025`. Nothing for a missing
 * or unreadable time.
 */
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

/** The date `when` in `timeZone`, `Nov 28`, with its year when it isn't `now`'s: `Nov 28, 2025`. */
function wordDate(when: number, now: number, timeZone?: string): string {
  const parts = timeParts(new Date(when).toISOString(), timeZone);
  const year = new Intl.DateTimeFormat("en-US", {
    year: "numeric",
    ...(timeZone === undefined ? {} : { timeZone }),
  });
  const thisYear = year.format(now) === year.format(when);
  return thisYear
    ? `${parts.month} ${parts.day}`
    : `${parts.month} ${parts.day}, ${year.format(when)}`;
}

/** The time of day of `when` in `timeZone`, the local one by default, such as `18:02`. */
export function clockTime(when: string, timeZone?: string): string {
  const parts = timeParts(when, timeZone);
  return `${parts.hour}:${parts.minute}`;
}

/** How many tasks stand at each status, in the order they're shown, leaving out the statuses at none. */
export function taskCounts(counts: Readonly<Record<string, number>>): TaskCount[] {
  return COUNT_ORDER.map((status) => ({ status, count: counts[status] ?? 0 })).filter(
    ({ count }) => count > 0,
  );
}

/**
 * What picking `picked` among `sessions` of the workspace `workspace` sends: nothing for the
 * session `attached`; else `Attach`, then `ActivateSession` too unless `picked` is the active
 * session already or the active one runs or is viewed by another frontend.
 */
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

/**
 * Whether the active session among `sessions`, if any, is idle with no frontend viewing it but
 * this one, which views the session `attached`.
 */
function isFree(sessions: readonly SessionSummary[], attached: string | null): boolean {
  const active = activeSession(sessions);
  if (active === null) {
    return true;
  }
  return (active.state ?? "idle") === "idle" && otherViewers(active, active.id === attached) === 0;
}

/**
 * Whether picking sends `commands` to view a session of `sessions` without activating it: an
 * `Attach` alone, to one that isn't the active session, as `orbit.tui.view.sessions.viewed_only`
 * says.
 */
export function isViewedOnly(
  commands: readonly (Attach | ActivateSession | NewSession)[],
  sessions: readonly SessionSummary[],
): boolean {
  const [only, ...rest] = commands;
  return only?.type === "attach" && rest.length === 0 && isReadOnly(sessions, only.session);
}

/**
 * What starting a new session called `name` (the date and time if none) sends from `viewing`:
 * `NewSession`, after attaching to the workspace's active session if the app hasn't joined it.
 */
export function startingCommands(name: string | null, viewing: Viewing): (Attach | NewSession)[] {
  const start: NewSession = { type: "new_session", name };
  if (viewing.joined || viewing.attached === null) {
    return [start];
  }
  return [{ type: "attach", workspace: viewing.workspace, session: viewing.attached }, start];
}

/**
 * What the session picker shows over its list: nothing, its name box naming a new session or
 * renaming one, or the confirmation asking before a delete.
 */
export type SessionsBoxKind = "list" | "naming" | "renaming" | "deleting";

/** The keys the picker shows in `box`: the name box's while it's shown, else the list's, as at `startup`. */
export function sessionsHint(startup: boolean, box: SessionsBoxKind): string {
  if (box === "naming") {
    return NAME_HINT;
  }
  if (box === "renaming") {
    return RENAME_HINT;
  }
  return startup ? STARTUP_HINT : LIST_HINT;
}

/** What the name box's button says in `box`: saving while renaming a session, else starting one. */
export function labelNameBox(box: SessionsBoxKind): string {
  return box === "renaming" ? SAVE_LABEL : START_LABEL;
}

/** Whether the session `session` among `sessions` is listed and isn't the active one. */
export function isReadOnly(sessions: readonly SessionSummary[], session: string | null): boolean {
  const summary = sessions.find((each) => each.id === session);
  return summary !== undefined && summary.active !== true;
}

/**
 * The banner over the composer while the app views the session `name`, which isn't the active one:
 * what the session `active` is doing, `running`, or that it's idle while that's none, as
 * `orbit.tui.view.sessions.viewing_mark` says: `enter` on the prompt offers the switch.
 */
export function viewingMark(name: string, active: string | null, running: string | null): string {
  if (active === null) {
    return `viewing ${name}, not the active session (enter to switch)`;
  }
  if (running === null) {
    return `viewing ${name}; ${active} is idle (enter to switch)`;
  }
  return `viewing ${name}; ${active} is ${running} (enter to switch when it's idle)`;
}

/** The title of the offer to make the session viewed the active one. */
export const ACTIVATION_TITLE = "Not the active session";
/** The offer's choice making the session viewed the active one. */
export const ACTIVATE_CHOICE = "Make this the active session";
/** The offer's choice keeping the view, which escape picks. */
export const JUST_LOOK_CHOICE = "Just look";

/** The offer to make the session `session`, viewed read-only, the active one, as its modal shows. */
export interface ActivationOffer extends ConfirmNotice {
  readonly session: string;
}

/**
 * What the offer to make the session `viewed` the active one says, while the session `open` is,
 * doing what `running` says, or idle while that's none, as
 * `orbit.tui.view.sessions.activation_message` says.
 */
export function wordActivation(viewed: string, open: string, running: string | null): string {
  if (running !== null) {
    return `${open} is ${running}; you can switch once it's idle.`;
  }
  return `${viewed} is a read-only view; ${open} is the active session, which runs work.`;
}

/**
 * The offer to make the session `session`, named `viewed`, the active one, while the session
 * `open` is, doing what `running` says: making it the active one, unless that runs, then just
 * looking, as `orbit.tui.view.sessions.activation_choices` offers.
 */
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

/**
 * The offer made again to make the session `session` the active one once the session `open`,
 * which held it back by running, turns idle, as `orbit.tui.view.sessions.idle_now_message` says.
 */
export function offerIdleNow(session: string, open: string): ActivationOffer {
  const choices = [ACTIVATE_CHOICE, JUST_LOOK_CHOICE];
  return { session, title: ACTIVATION_TITLE, message: `${open} is idle now.`, choices };
}

/**
 * The name of the active session among `sessions`, if it's idle and isn't the session `held`;
 * none otherwise, as `orbit.tui.view.sessions.session_turned_idle` finds it.
 */
export function findTurnedIdle(sessions: readonly SessionSummary[], held: string): string | null {
  const active = activeSession(sessions);
  if (active === null || active.id === held || active.state !== "idle") {
    return null;
  }
  return active.name;
}

/** What the active session among `sessions` is doing, in words; none while it's idle or none is. */
export function runningWords(sessions: readonly SessionSummary[]): string | null {
  const active = activeSession(sessions);
  if (active === null || active.state !== "running") {
    return null;
  }
  return stateWords(active.activity ?? []);
}

/**
 * What the top bar's running pill says while the session viewed runs with `agents` agents:
 * `Run in progress · 2 agents`, `· 1 agent`, or `Run in progress` alone while none runs.
 */
export function wordRunPill(agents: number): string {
  const run = "Run in progress";
  return agents === 0 ? run : `${run} · ${countNoun(agents, "agent")}`;
}

/**
 * What a session running `activity` is doing, in words: `running a task`, or `waiting for a
 * coder: 2nd in line` while its task run waits for one, or another wait it waits in, after what
 * else runs: `running the planner and waiting for a coder: 2nd in line`.
 */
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

/**
 * What `activity` is, in words: `a task`, `the planner`, several joined as `the planner and a
 * task`; `work` when there's none.
 */
export function activityWords(activity: readonly Work[]): string {
  const words = activity.map((each) => ACTIVITY_WORDS[each.kind]);
  return words.length > 0 ? joinInWords(words) : "work";
}

/** Whether `activity` is work rather than a wait. */
function isWork(activity: Activity): activity is Work {
  return !WAIT_KINDS.includes(activity.kind);
}
