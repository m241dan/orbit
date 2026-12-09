/**
 * The Trace tab's view model: the gates each landed task passed, newest landing first, the
 * sentence saying why merges are held, and the waterfall of the tasks' spans on one time axis,
 * the path to the hold lifting marked, for its renderer to scale.
 */

import type { FindingState, MergeHold, TaskState } from "../../protocol";
import {
  buildIndexedStrip,
  buildReviewIndex,
  FAILED_STATUSES,
  LENSES,
  type LensLook,
  type LensStrip,
  listIds,
  MERGE_PASS_ORIGIN,
  type ReviewIndex,
} from "../lensStrip";
import { clockTime, localTime } from "../sessions";
import { extractTitle, findStatus } from "../tasks";
import { filterTab } from "../taskTabs";
import { totalTokens } from "../usage";
import { countNoun } from "../workspaces";
import { type FlowContext, type FlowFilter, filterFlowTasks } from "./filters";
import { wordFlowItem } from "./words";

/**
 * How a gate's cell looks: checks passed, failed, running or pending; a lens clean, with a
 * finding, blocking, running, waiting or failed; the merge pass passed; or `none`, no such gate.
 */
export type GateLook =
  | "passed"
  | "clean"
  | "finding"
  | "blocking"
  | "running"
  | "waiting"
  | "pending"
  | "failed"
  | "none";

/** A cell of the gates' grid: how it `look`s, and its tooltip, `Security: blocking`. */
export interface GateCell {
  readonly look: GateLook;
  readonly label: string;
}

/** A landed task's row of gates: its `id`, its short `commit`, and its `cells` by column. */
export interface GateRow {
  readonly id: string;
  readonly commit: string;
  readonly cells: readonly GateCell[];
}

/** The gates' columns in order: Checks, the lenses' letters, then Merge. */
export const GATE_COLUMNS: readonly string[] = [
  "Checks",
  ...LENSES.map(({ letter }) => letter),
  "Merge",
];

/** What the gates' legend names, each with the look its swatch takes. */
export const GATE_LEGEND: readonly { readonly look: GateLook; readonly label: string }[] = [
  { look: "passed", label: "passed / clean" },
  { look: "finding", label: "finding" },
  { look: "failed", label: "blocking / failed" },
  { look: "running", label: "running" },
  { look: "pending", label: "waiting" },
];

/** What a span draws: a task's `code`, its `checks`, or its `review`. */
export type SpanKind = "code" | "checks" | "review";

/** What the waterfall's legend names, each with the kind its swatch takes. */
export const SPAN_LEGEND: readonly { readonly kind: SpanKind; readonly label: string }[] = [
  { kind: "code", label: "code" },
  { kind: "checks", label: "checks" },
  { kind: "review", label: "review" },
];

/** Whether a span is on the path to the hold lifting, outlined, or not. */
export type SpanMark = "path" | "none";

/**
 * A bar of the waterfall: the `task` a click selects, its `label` and the `note` beside it, what
 * it draws, its `start` and `end` in milliseconds since the epoch, its task's total `tokens`,
 * and its `mark`.
 */
export interface TraceSpan {
  readonly task: string;
  readonly label: string;
  readonly note: string;
  readonly kind: SpanKind;
  readonly start: number;
  readonly end: number;
  readonly tokens: number;
  readonly mark: SpanMark;
}

/** Whether a group of the waterfall is a task's own or the review of one. */
export type TraceGroupKind = "task" | "review";

/**
 * A collapsible group of the waterfall: its `key`, its `kind`, its `head` span and the spans
 * under it.
 */
export interface TraceGroup {
  readonly key: string;
  readonly kind: TraceGroupKind;
  readonly head: TraceSpan;
  readonly children: readonly TraceSpan[];
}

/** A tick of the time axis: the time it's `at`, in milliseconds since the epoch, and its `label`. */
export interface TraceTick {
  readonly at: number;
  readonly label: string;
}

/**
 * The waterfall's time axis, from `start` to `end`, now or the latest span's time if later, with
 * `ticks` at round minutes.
 */
export interface TraceAxis {
  readonly start: number;
  readonly end: number;
  readonly ticks: readonly TraceTick[];
}

/** Whether the waterfall runs on to now, a span it shows being open, or stands `still`. */
export type TraceMotion = "running" | "still";

/**
 * The Trace tab: the `gates` by landing, the sentence saying `why` merges are held, if they are,
 * the waterfall's `groups` on its `axis` (none while no span has times), the note on the earlier
 * tasks left out past the waterfall's limit, if any, `earlier`, the note on the tasks left out
 * for want of times, if any, `untimed`, the `items` `j`/`k` step through, and whether the
 * waterfall is in `motion`.
 */
export interface Trace {
  readonly gates: readonly GateRow[];
  readonly why: string | null;
  readonly groups: readonly TraceGroup[];
  readonly axis: TraceAxis | null;
  readonly earlier: string | null;
  readonly untimed: string | null;
  readonly items: readonly string[];
  readonly motion: TraceMotion;
}

/**
 * How many tasks with times the waterfall draws at most, the latest in task order, each with its
 * verify and review: enough for a working stretch, few enough that redrawing it each tick stays
 * cheap and its bars stay wide.
 */
export const MAX_TRACE_TASKS = 30;

/** How many characters of a commit the gates show. */
const SHORT_COMMIT = 7;

/** A minute and a day, in milliseconds. */
const MINUTE_MS = 60_000;
const DAY_MS = 1440 * MINUTE_MS;

/**
 * The steps between the axis's ticks, in minutes, the smallest giving at most `MAX_TICKS`; past
 * the day, a whole number of days.
 */
const TICK_MINUTES: readonly number[] = [1, 2, 5, 10, 15, 30, 60, 120, 240, 480, 1440];
const MAX_TICKS = 6;

/** The statuses at which a task is still open: not yet ended. */
const OPEN_STATUSES: ReadonlySet<NonNullable<TaskState["status"]>> = new Set([
  "draft",
  "pending",
  "running",
  "verifying",
]);

/** The statuses at which a task is still queued: not yet started, so it will get times. */
const QUEUED_STATUSES: ReadonlySet<NonNullable<TaskState["status"]>> = new Set([
  "draft",
  "pending",
]);

/** Whether `task` ran without times: it has no `started_at`, yet isn't still queued. */
function isUntimed(task: TaskState): boolean {
  return readTime(task.started_at) === null && !QUEUED_STATUSES.has(findStatus(task));
}

/** How a lens square's look reads as a gate's. */
const LENS_GATES: Readonly<Record<LensLook, GateLook>> = {
  ok: "clean",
  find: "finding",
  block: "blocking",
  run: "running",
  wait: "waiting",
  fail: "failed",
};

/** How the merge pass's square's look reads as a gate's. */
const MERGE_GATES: Readonly<Record<LensLook, GateLook>> = { ...LENS_GATES, ok: "passed" };

/** The milliseconds since the epoch `time` names; none when there's no time. */
function readTime(time: string | null | undefined): number | null {
  return time ? Date.parse(time) : null;
}

/** How a landed `task`'s checks look, by its status. */
function lookChecks(task: TaskState): GateLook {
  const status = findStatus(task);
  if (status === "completed") {
    return "passed";
  }
  if (FAILED_STATUSES.has(status)) {
    return "failed";
  }
  return status === "verifying" ? "running" : "pending";
}

/** The lens cells of a landed task's `strip`, `none` for a lens that didn't review it. */
function buildLensCells(strip: LensStrip | null): GateCell[] {
  return LENSES.map(({ letter, name }) => {
    const square = strip?.squares.find((each) => each.letter === letter);
    return square === undefined
      ? { look: "none", label: `${name}: none` }
      : { look: LENS_GATES[square.look], label: square.label };
  });
}

/** The merge pass's cell of a landed task's `strip`; `none` without a merge pass. */
function buildMergeCell(strip: LensStrip | null): GateCell {
  const merge = strip?.merge ?? null;
  return merge === null
    ? { look: "none", label: "Merge pass: none" }
    : { look: MERGE_GATES[merge.look], label: merge.label };
}

/** The row of gates of the landed `task`, its review read from `index`. */
function buildGateRow(task: TaskState, commit: string, index: ReviewIndex): GateRow {
  const strip = buildIndexedStrip(task.id, index);
  const checks = lookChecks(task);
  return {
    id: task.id,
    commit: commit.slice(0, SHORT_COMMIT),
    cells: [
      { look: checks, label: `Checks: ${checks}` },
      ...buildLensCells(strip),
      buildMergeCell(strip),
    ],
  };
}

/** `tasks` newest landing first: by when each ended, the later in task order first on a tie. */
function orderLandings(tasks: readonly TaskState[]): TaskState[] {
  const ended = (task: TaskState) => readTime(task.ended_at) ?? Number.NEGATIVE_INFINITY;
  return [...tasks].reverse().sort((first, second) => ended(second) - ended(first));
}

/** The rows of gates of the landed tasks among `shown`, newest landing first. */
function buildGates(shown: readonly TaskState[], index: ReviewIndex): GateRow[] {
  return orderLandings(shown).flatMap((task) =>
    task.commit ? [buildGateRow(task, task.commit, index)] : [],
  );
}

/**
 * Why merges are held, by `holds`, with the work `waiting` to merge: `Merges are held by stress:
 * stress failed. Waiting to merge: #8, #14.`; none while nothing holds them.
 */
export function wordWhyHeld(
  holds: readonly MergeHold[],
  waiting: readonly string[],
): string | null {
  if (holds.length === 0) {
    return null;
  }
  const held = `Merges are held by ${holds.map(({ set, reason }) => `${set}: ${reason}`).join("; ")}.`;
  return waiting.length === 0 ? held : `${held} Waiting to merge: ${listIds(waiting)}.`;
}

/** The tasks left out for want of times, `count` of them: none for none. */
export function wordUntimed(count: number): string | null {
  if (count === 0) {
    return null;
  }
  const verbs = count === 1 ? "has no times and isn't" : "have no times and aren't";
  return `${countNoun(count, "earlier task")} ${verbs} shown.`;
}

/** The earlier tasks left out past the waterfall's limit, `count` of them: none for none. */
export function wordEarlier(count: number): string | null {
  if (count === 0) {
    return null;
  }
  const verb = count === 1 ? "isn't" : "aren't";
  return `${countNoun(count, "earlier task")} ${verb} shown; the waterfall keeps the latest ${MAX_TRACE_TASKS}.`;
}

/** The findings a review child's note names: `F1 blocking, F2`. */
function wordFindings(findings: readonly FindingState[]): string {
  return findings
    .map((finding) => (finding.blocking === true ? `${finding.id} blocking` : finding.id))
    .join(", ");
}

/** How many lenses, `1 lens`, `6 lenses`. */
function countLenses(count: number): string {
  return `${count} ${count === 1 ? "lens" : "lenses"}`;
}

/** The ids of the open tasks filed for blocking findings, as `index` has them. */
function listOpenBlockingFixes(tasks: readonly TaskState[], index: ReviewIndex): string[] {
  return tasks
    .filter((task) => OPEN_STATUSES.has(findStatus(task)))
    .filter((task) => (index.filed.get(task.id) ?? []).some(({ finding }) => finding.blocking))
    .map((task) => task.id);
}

/** What the spans of the waterfall read beyond their tasks: now, and the path's task ids. */
interface SpanContext {
  readonly now: number;
  readonly path: ReadonlySet<string>;
}

/** The parts of a span its task gives: its task, tokens and mark. */
function readSpanTask(task: TaskState, context: SpanContext) {
  return {
    task: task.id,
    tokens: totalTokens(task.usage ?? {}),
    mark: context.path.has(task.id) ? ("path" as const) : ("none" as const),
  };
}

/** The review tasks of `task` in `index` that started, in session order. */
function listTimedReviews(task: TaskState, index: ReviewIndex): readonly TaskState[] {
  return (index.reviews.get(task.id) ?? []).filter(
    (review) => readTime(review.started_at) !== null,
  );
}

/** The span of the review task `review`, labelled by its role, or as the merge pass. */
function buildReviewChild(review: TaskState, context: SpanContext): TraceSpan {
  const label = review.origin === MERGE_PASS_ORIGIN ? "merge pass" : (review.task.role ?? "review");
  return {
    ...readSpanTask(review, context),
    label,
    note: wordFindings(review.findings ?? []),
    kind: "review",
    start: readTime(review.started_at) as number,
    end: readTime(review.ended_at) ?? context.now,
  };
}

/** The note on a review's head span: `6 lenses · 2 findings`. */
function wordReviewNote(reviews: readonly TaskState[]): string {
  const lenses = reviews.filter((review) => review.origin !== MERGE_PASS_ORIGIN).length;
  const findings = reviews.flatMap((review) => review.findings ?? []).length;
  const counted = countLenses(lenses);
  return findings === 0 ? counted : `${counted} · ${countNoun(findings, "finding")}`;
}

/**
 * The group of the review of `task`, its timed review tasks `reviews`: a `review of #7` span from
 * their earliest start to their latest end, or now while one runs, each of them under it.
 */
function buildReviewGroup(
  task: TaskState,
  reviews: readonly TaskState[],
  context: SpanContext,
): TraceGroup {
  const children = reviews.map((review) => buildReviewChild(review, context));
  const open = reviews.some((review) => readTime(review.ended_at) === null);
  return {
    key: `review-${task.id}`,
    kind: "review",
    head: {
      ...readSpanTask(task, context),
      label: `review of #${task.id}`,
      note: wordReviewNote(reviews),
      kind: "review",
      start: Math.min(...children.map((child) => child.start)),
      end: open ? context.now : Math.max(...children.map((child) => child.end)),
      tokens: children.reduce((total, child) => total + child.tokens, 0),
    },
    children,
  };
}

/** The verify span of `task`, while it's timed. */
function buildVerifySpan(task: TaskState, context: SpanContext): TraceSpan[] {
  const start = readTime(task.verify_started_at);
  if (start === null) {
    return [];
  }
  const end = readTime(task.verify_ended_at) ?? readTime(task.ended_at) ?? context.now;
  return [
    { ...readSpanTask(task, context), label: "verify", note: "", kind: "checks", start, end },
  ];
}

/** The group of the timed `task`: its own span, from `start`, its verify span under it. */
function buildTaskGroup(task: TaskState, start: number, context: SpanContext): TraceGroup {
  return {
    key: `task-${task.id}`,
    kind: "task",
    head: {
      ...readSpanTask(task, context),
      label: wordFlowItem(task.id, extractTitle(task.task.prompt)),
      note: task.fixes ? `fix of #${task.fixes}` : "",
      kind: "code",
      start,
      end: readTime(task.ended_at) ?? context.now,
    },
    children: buildVerifySpan(task, context),
  };
}

/** A task with times, and when it started. */
interface TimedTask {
  readonly task: TaskState;
  readonly start: number;
}

/** The tasks of `tasks` with times, in their order, each with when it started. */
function listTimedTasks(tasks: readonly TaskState[]): TimedTask[] {
  return tasks.flatMap((task) => {
    const start = readTime(task.started_at);
    return start === null ? [] : [{ task, start }];
  });
}

/** The groups of the timed `task`: its own, then its review's, when it was reviewed. */
function buildTaskGroups(
  { task, start }: TimedTask,
  index: ReviewIndex,
  context: SpanContext,
): TraceGroup[] {
  const reviews = listTimedReviews(task, index);
  const own = buildTaskGroup(task, start, context);
  return reviews.length === 0 ? [own] : [own, buildReviewGroup(task, reviews, context)];
}

/** The formatters `findOffset` built, by time zone (`undefined` for the local one), to reuse. */
const OFFSET_FORMATS = new Map<string | undefined, Intl.DateTimeFormat>();

/** The formatter of the numeric date and time of day in `timeZone`, built once per zone. */
function buildOffsetFormat(timeZone: string | undefined): Intl.DateTimeFormat {
  const cached = OFFSET_FORMATS.get(timeZone);
  if (cached !== undefined) {
    return cached;
  }
  const format = new Intl.DateTimeFormat("en-US", {
    year: "numeric",
    month: "numeric",
    day: "numeric",
    hour: "numeric",
    minute: "numeric",
    second: "numeric",
    hourCycle: "h23",
    ...(timeZone === undefined ? {} : { timeZone }),
  });
  OFFSET_FORMATS.set(timeZone, format);
  return format;
}

/** How far `timeZone`'s clock runs ahead of UTC at `at`, in milliseconds. */
function findOffset(at: number, timeZone: string | undefined): number {
  const parts = Object.fromEntries(
    buildOffsetFormat(timeZone)
      .formatToParts(new Date(at))
      .map((part) => [part.type, Number(part.value)]),
  ) as Readonly<Record<"year" | "month" | "day" | "hour" | "minute" | "second", number>>;
  const wall = Date.UTC(
    parts.year,
    parts.month - 1,
    parts.day,
    parts.hour,
    parts.minute,
    parts.second,
  );
  return wall - (at - (((at % 1000) + 1000) % 1000));
}

/**
 * The time `wall` reads on `timeZone`'s clock, as milliseconds since the epoch; where a change of
 * clocks skips `wall`, the time it reads once the clock has jumped past it.
 */
function findUtc(wall: number, timeZone: string | undefined): number {
  const guess = wall - findOffset(wall - findOffset(wall, timeZone), timeZone);
  return guess + findOffset(guess, timeZone) === wall
    ? guess
    : Math.max(
        wall - findOffset(wall - DAY_MS, timeZone),
        wall - findOffset(wall + DAY_MS, timeZone),
      );
}

/** How many multiples of `step` there are from `start` to `end`. */
function countTicks(start: number, end: number, step: number): number {
  return Math.floor(end / step) - Math.ceil(start / step) + 1;
}

/**
 * The step between the axis's ticks from `start` to `end`, in milliseconds: the smallest of
 * `TICK_MINUTES` giving at most `MAX_TICKS`, else the fewest whole days that do.
 */
function findTickStep(start: number, end: number): number {
  const minutes = TICK_MINUTES.find(
    (each) => countTicks(start, end, each * MINUTE_MS) <= MAX_TICKS,
  );
  return minutes === undefined
    ? Math.ceil((end - start) / (DAY_MS * (MAX_TICKS - 1))) * DAY_MS
    : minutes * MINUTE_MS;
}

/**
 * The times `timeZone`'s clock reads multiples of `step` at, from `start` to `end`, both as that
 * clock reads them.
 */
function placeTicks(
  start: number,
  end: number,
  step: number,
  timeZone: string | undefined,
): number[] {
  const first = Math.ceil(start / step) * step;
  return Array.from({ length: countTicks(start, end, step) }, (_, n) =>
    findUtc(first + n * step, timeZone),
  );
}

/** What `timeZone`'s clock reads at `start` and at `end`, as milliseconds since the epoch. */
function readWalls(start: number, end: number, timeZone: string | undefined): [number, number] {
  return [start + findOffset(start, timeZone), end + findOffset(end, timeZone)];
}

/**
 * The round minutes from `start` to `end` on `timeZone`'s clock, the local one by default, as
 * many as `MAX_TICKS` at most: from an hour's step, round hours, and from a day's, midnights.
 */
export function listTicks(start: number, end: number, timeZone?: string): number[] {
  const [wallStart, wallEnd] = readWalls(start, end, timeZone);
  return placeTicks(wallStart, wallEnd, findTickStep(wallStart, wallEnd), timeZone);
}

/**
 * The tick `at`, `step` from the next, labelled in `timeZone`, the local one by default: its time
 * of day, `10:40`, under a day's step, and its date too, `Dec 10 00:00`, from a day's.
 */
function wordTick(at: number, step: number, timeZone?: string): TraceTick {
  const when = new Date(at).toISOString();
  const label = step >= DAY_MS ? localTime(when, timeZone) : clockTime(when, timeZone);
  return { at, label };
}

/** The latest time a span of `groups` starts or ends at. */
function findLatest(groups: readonly TraceGroup[]): number {
  const spans = groups.flatMap((group) => [group.head, ...group.children]);
  return Math.max(...spans.flatMap((span) => [span.start, span.end]));
}

/**
 * The axis of `groups`, from their earliest start to `now`, or to their latest start or end when
 * the control plane's clock runs ahead of `now`, so it's never inverted and every span fits; its
 * ticks labelled in `timeZone`; none while there are none.
 */
function buildAxis(
  groups: readonly TraceGroup[],
  now: number,
  timeZone?: string,
): TraceAxis | null {
  if (groups.length === 0) {
    return null;
  }
  const start = Math.min(...groups.map((group) => group.head.start));
  const end = Math.max(now, findLatest(groups));
  const [wallStart, wallEnd] = readWalls(start, end, timeZone);
  const step = findTickStep(wallStart, wallEnd);
  const ticks = placeTicks(wallStart, wallEnd, step, timeZone).map((at) =>
    wordTick(at, step, timeZone),
  );
  return { start, end, ticks };
}

/** The ids of the tasks of `groups`, each once, in the waterfall's order. */
function listItems(groups: readonly TraceGroup[]): string[] {
  const ids = groups.flatMap((group) => [group.head, ...group.children].map((span) => span.task));
  return [...new Set(ids)];
}

/** Whether a task of `tasks` drawn on the waterfall as one of `items` started and hasn't ended. */
function findMotion(tasks: readonly TaskState[], items: readonly string[]): TraceMotion {
  const drawn = new Set(items);
  const open = tasks.some((task) => drawn.has(task.id) && task.started_at && !task.ended_at);
  return open ? "running" : "still";
}

/**
 * The Trace of `tasks`, the session's, at `now`: the gates of the Work tasks `filter` keeps
 * under `context` that landed, newest landing first; why merges are held; and, of the latest
 * `MAX_TRACE_TASKS` of those tasks with times, in task order, the groups of their spans, their
 * reviews' and their verifies', on an axis from the earliest start to now, the spans of the tasks
 * waiting to merge and of the open fixes of blocking findings marked as the path to the hold
 * lifting; the note on the earlier tasks with times left out; the note on the tasks that ran
 * without times, queued ones left out of its count; and whether a drawn span is open. The axis's
 * ticks read in `timeZone`, the local one by default.
 */
export function buildTrace(
  tasks: readonly TaskState[],
  filter: FlowFilter,
  context: FlowContext,
  now: number,
  timeZone?: string,
): Trace {
  const shown = filterTab(filterFlowTasks(tasks, filter, context), "work");
  const index = buildReviewIndex(tasks);
  const path = new Set([...context.waitingToMerge, ...listOpenBlockingFixes(tasks, index)]);
  const timed = listTimedTasks(shown);
  const latest = timed.slice(-MAX_TRACE_TASKS);
  const groups = latest.flatMap((each) => buildTaskGroups(each, index, { now, path }));
  const items = listItems(groups);
  return {
    gates: buildGates(shown, index),
    why: wordWhyHeld(context.mergeHolds, context.waitingToMerge),
    groups,
    axis: buildAxis(groups, now, timeZone),
    earlier: wordEarlier(timed.length - latest.length),
    untimed: wordUntimed(shown.filter(isUntimed).length),
    items,
    motion: findMotion(tasks, items),
  };
}

/**
 * The ids `j`/`k` step through on Trace, of `tasks` under `filter` and `context`, as
 * `buildTrace`'s `items` order them; the order reads no clock.
 */
export function orderTrace(
  tasks: readonly TaskState[],
  filter: FlowFilter,
  context: FlowContext,
): readonly string[] {
  return buildTrace(tasks, filter, context, 0).items;
}

/**
 * Whether a span Trace draws of `tasks` under `filter` and `context` is still open, so the
 * waterfall's end moves with the clock; it reads no clock.
 */
export function isTraceOpen(
  tasks: readonly TaskState[],
  filter: FlowFilter,
  context: FlowContext,
): boolean {
  return buildTrace(tasks, filter, context, 0).motion === "running";
}

/**
 * A row of the waterfall: its `key`, its `span`, its `depth`, 0 for a group's head and 1 under
 * it, the key of the group a head's caret opens and closes, `group`, when it has children, and
 * the kind of the group a head heads, `heads`, none under it.
 */
export interface TraceRow {
  readonly key: string;
  readonly span: TraceSpan;
  readonly depth: 0 | 1;
  readonly group: string | null;
  readonly heads: TraceGroupKind | null;
}

/** The rows of `groups` as drawn, those under a group whose key is `collapsed` left out. */
export function listTraceRows(
  groups: readonly TraceGroup[],
  collapsed: ReadonlySet<string>,
): TraceRow[] {
  return groups.flatMap(({ key, kind, head, children }) => [
    { key, span: head, depth: 0 as const, group: children.length > 0 ? key : null, heads: kind },
    ...(collapsed.has(key) ? [] : children).map((span, index) => ({
      key: `${key}-${index}`,
      span,
      depth: 1 as const,
      group: null,
      heads: null,
    })),
  ]);
}
