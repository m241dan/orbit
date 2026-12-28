import { nameScenario } from "../../link/scenarios";
import type { FindingState, MergeHold, ScenarioChanged, TaskState } from "../../protocol";
import { clockTime, findOffset, findUtc, localTime } from "../clock";
import {
  buildIndexedStrip,
  FAIL_LOOK_STATUSES,
  isProver,
  LENSES,
  type LensLook,
  type LensSquare,
  type LensStrip,
  listIds,
  MERGE_PASS_ORIGIN,
  type ReviewIndex,
} from "../lensStrip";
import {
  extractTitle,
  findStatus,
  listWaitingToMerge,
  OPEN_STATUSES,
  QUEUED_STATUSES,
} from "../tasks";
import { filterTab } from "../taskTabs";
import { totalTokens } from "../usage";
import { countNoun, shortenCommit, wordByCount } from "../wording";
import type { FlowContext, FlowTasks } from "./filters";
import { LANDED_SPOKE } from "./orbital";
import {
  findScenarioGate,
  hasScenarios,
  listTaskScenarios,
  type ScenarioGate,
} from "./scenarioGate";
import { placeTask } from "./stages";
import {
  type AgedTask,
  buildHistory,
  type FlowHistory,
  type FlowWindow,
  findTaskAge,
  LIVE_WINDOW,
  readTime,
  splitLive,
  type TaskAge,
} from "./window";
import { wordFlowItem, wordLeftOut } from "./words";

type GateLook =
  | "passed"
  | "clean"
  | "finding"
  | "blocking"
  | "running"
  | "waiting"
  | "pending"
  | "failed"
  | "none";

interface GateCell {
  readonly look: GateLook;
  readonly label: string;
}

export interface GateRow {
  readonly id: string;
  readonly commit: string;
  readonly cells: readonly GateCell[];
}

export const GATE_COLUMNS: readonly string[] = [
  "Checks",
  ...LENSES.map(({ letter }) => letter),
  "Prove",
  "Merge",
];

const SCENARIO_COLUMN = "Scen.";

function listGateColumns(scenarios: readonly ScenarioChanged[]): readonly string[] {
  return hasScenarios(scenarios) ? [...GATE_COLUMNS, SCENARIO_COLUMN] : GATE_COLUMNS;
}

export const GATE_LEGEND: readonly { readonly look: GateLook; readonly label: string }[] = [
  { look: "passed", label: "passed / clean" },
  { look: "finding", label: "finding" },
  { look: "failed", label: "blocking / failed" },
  { look: "running", label: "running" },
  { look: "pending", label: "waiting" },
];

type SpanKind = "code" | "checks" | "review";

export const SPAN_LEGEND: readonly { readonly kind: SpanKind; readonly label: string }[] = [
  { kind: "code", label: "code" },
  { kind: "checks", label: "checks" },
  { kind: "review", label: "review" },
];

type SpanMark = "path" | "none";

/** `start` and `end` in milliseconds since the epoch. */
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

type TraceGroupKind = "task" | "review";

export type GroupShow = "open" | "collapsed";

interface TraceGroup {
  readonly key: string;
  readonly kind: TraceGroupKind;
  readonly head: TraceSpan;
  readonly children: readonly TraceSpan[];
  readonly initially: GroupShow;
}

type BuiltGroup = Omit<TraceGroup, "initially">;

/** `at` in milliseconds since the epoch. */
interface TraceTick {
  readonly at: number;
  readonly label: string;
}

/**
 * In milliseconds since the epoch; `end` is now, or the latest span's time if later, so every span
 * fits.
 */
export interface TraceAxis {
  readonly start: number;
  readonly end: number;
  readonly ticks: readonly TraceTick[];
}

type TraceMotion = "running" | "still";

/**
 * `items` are the ids `j`/`k` step through, in the waterfall's order; `columns` head the gates'
 * cells.
 */
export interface Trace {
  readonly columns: readonly string[];
  readonly gates: readonly GateRow[];
  readonly windowGates: readonly GateRow[] | null;
  readonly why: string | null;
  readonly history: FlowHistory | null;
  readonly groups: readonly TraceGroup[];
  readonly axis: TraceAxis | null;
  readonly leftOut: string | null;
  readonly untimed: string | null;
  readonly items: readonly string[];
  readonly motion: TraceMotion;
}

/**
 * Enough for a working stretch, few enough that redrawing each tick stays cheap and the bars stay
 * wide.
 */
const MAX_TRACE_TASKS = 30;

const MINUTE_MS = 60_000;
const DAY_MS = 1440 * MINUTE_MS;

const TICK_MINUTES: readonly number[] = [1, 2, 5, 10, 15, 30, 60, 120, 240, 480, 1440];
const MAX_TICKS = 6;

function isUntimed(task: TaskState): boolean {
  return readTime(task.started_at) === null && !QUEUED_STATUSES.has(findStatus(task));
}

const LENS_GATES: Readonly<Record<LensLook, GateLook>> = {
  ok: "clean",
  find: "finding",
  block: "blocking",
  run: "running",
  wait: "waiting",
  fail: "failed",
};

const MERGE_GATES: Readonly<Record<LensLook, GateLook>> = { ...LENS_GATES, ok: "passed" };

function lookChecks(task: TaskState): GateLook {
  const status = findStatus(task);
  if (status === "completed") {
    return "passed";
  }
  if (FAIL_LOOK_STATUSES.has(status)) {
    return "failed";
  }
  return status === "verifying" ? "running" : "pending";
}

function buildLensCells(strip: LensStrip | null): GateCell[] {
  return LENSES.map(({ letter, name }) => {
    const square = strip?.squares.find((each) => each.letter === letter);
    return square === undefined
      ? { look: "none", label: `${name}: none` }
      : { look: LENS_GATES[square.look], label: square.label };
  });
}

function buildStepCell(square: LensSquare | null, none: string): GateCell {
  return square === null
    ? { look: "none", label: none }
    : { look: MERGE_GATES[square.look], label: square.label };
}

const SCENARIO_GATES: Readonly<Record<ScenarioGate, GateLook>> = {
  none: "none",
  waiting: "waiting",
  failing: "failed",
  passing: "passed",
};

function wordScenarioCell(needing: readonly ScenarioChanged[]): string {
  if (needing.length === 0) {
    return "Scenarios: none";
  }
  return needing
    .map(
      (scenario) => `${nameScenario(scenario.scenario_id)} ${scenario.status}: ${scenario.title}`,
    )
    .join("\n");
}

function buildScenarioCells(taskId: string, scenarios: readonly ScenarioChanged[]): GateCell[] {
  if (!hasScenarios(scenarios)) {
    return [];
  }
  const look = SCENARIO_GATES[findScenarioGate(taskId, scenarios)];
  return [{ look, label: wordScenarioCell(listTaskScenarios(taskId, scenarios)) }];
}

function buildGateRow(
  task: TaskState,
  commit: string,
  index: ReviewIndex,
  scenarios: readonly ScenarioChanged[],
): GateRow {
  const strip = buildIndexedStrip(task.id, index);
  const checks = lookChecks(task);
  return {
    id: task.id,
    commit: shortenCommit(commit),
    cells: [
      { look: checks, label: `Checks: ${checks}` },
      ...buildLensCells(strip),
      buildStepCell(strip?.provers ?? null, "Provers: none"),
      buildStepCell(strip?.merge ?? null, "Merge pass: none"),
      ...buildScenarioCells(task.id, scenarios),
    ],
  };
}

function orderLandings(tasks: readonly TaskState[]): TaskState[] {
  const ended = (task: TaskState) => readTime(task.ended_at) ?? Number.NEGATIVE_INFINITY;
  return [...tasks].reverse().sort((first, second) => ended(second) - ended(first));
}

function buildGates(
  shown: readonly TaskState[],
  index: ReviewIndex,
  scenarios: readonly ScenarioChanged[],
): GateRow[] {
  return orderLandings(shown).flatMap((task) =>
    task.commit ? [buildGateRow(task, task.commit, index, scenarios)] : [],
  );
}

function wordWhyHeld(holds: readonly MergeHold[], waiting: readonly string[]): string | null {
  if (holds.length === 0) {
    return null;
  }
  const held = `Merges are held by ${holds.map(({ set, reason }) => `${set}: ${reason}`).join("; ")}.`;
  return waiting.length === 0 ? held : `${held} Waiting to merge: ${listIds(waiting)}.`;
}

function wordUntimed(count: number): string | null {
  if (count === 0) {
    return null;
  }
  const verbs = wordByCount(count, "has no times and isn't", "have no times and aren't");
  return `${countNoun(count, "earlier task")} ${verbs} shown.`;
}

function wordFindings(findings: readonly FindingState[]): string {
  return findings
    .map((finding) => (finding.blocking === true ? `${finding.id} blocking` : finding.id))
    .join(", ");
}

function listOpenBlockingFixes(tasks: readonly TaskState[], index: ReviewIndex): string[] {
  return tasks
    .filter((task) => OPEN_STATUSES.has(findStatus(task)))
    .filter((task) => (index.filed.get(task.id) ?? []).some(({ finding }) => finding.blocking))
    .map((task) => task.id);
}

interface SpanContext {
  readonly now: number;
  readonly path: ReadonlySet<string>;
}

function readSpanTask(task: TaskState, context: SpanContext) {
  return {
    task: task.id,
    tokens: totalTokens(task.usage ?? {}),
    mark: context.path.has(task.id) ? ("path" as const) : ("none" as const),
  };
}

function listTimedReviews(task: TaskState, index: ReviewIndex): readonly TaskState[] {
  return (index.reviews.get(task.id) ?? []).filter(
    (review) => readTime(review.started_at) !== null,
  );
}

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

function wordReviewNote(reviews: readonly TaskState[]): string {
  const lenses = reviews.filter(
    (review) => review.origin !== MERGE_PASS_ORIGIN && !isProver(review),
  ).length;
  const findings = reviews.flatMap((review) => review.findings ?? []).length;
  const counted = countNoun(lenses, "lens", "lenses");
  return findings === 0 ? counted : `${counted} · ${countNoun(findings, "finding")}`;
}

function buildReviewGroup(
  task: TaskState,
  reviews: readonly TaskState[],
  context: SpanContext,
): BuiltGroup {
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

function buildTaskGroup(task: TaskState, start: number, context: SpanContext): BuiltGroup {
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

interface AgedTrace extends AgedTask {
  readonly age: TaskAge;
}

interface TimedTask extends AgedTrace {
  readonly start: number;
}

function listTimedTasks(tasks: readonly AgedTrace[]): TimedTask[] {
  return tasks.flatMap((each) => {
    const start = readTime(each.task.started_at);
    return start === null ? [] : [{ ...each, start }];
  });
}

function sortByStart(tasks: readonly TimedTask[]): TimedTask[] {
  return [...tasks].sort((first, second) => first.start - second.start);
}

function showByAge(age: TaskAge): GroupShow {
  return age === "in flight" ? "open" : "collapsed";
}

export function listCollapsed(
  groups: readonly TraceGroup[],
  choices: ReadonlyMap<string, GroupShow>,
): ReadonlySet<string> {
  return new Set(
    groups
      .filter((group) => (choices.get(group.key) ?? group.initially) === "collapsed")
      .map((group) => group.key),
  );
}

function buildTaskGroups(
  { task, start, age }: TimedTask,
  index: ReviewIndex,
  context: SpanContext,
): TraceGroup[] {
  const reviews = listTimedReviews(task, index);
  const own = buildTaskGroup(task, start, context);
  const built = reviews.length === 0 ? [own] : [own, buildReviewGroup(task, reviews, context)];
  return built.map((group) => ({ ...group, initially: showByAge(age) }));
}

function clipSpan(span: TraceSpan, from: number): TraceSpan {
  return { ...span, start: Math.max(span.start, from), end: Math.max(span.end, from) };
}

function clipGroups(groups: readonly TraceGroup[], from: number | null): readonly TraceGroup[] {
  if (from === null) {
    return groups;
  }
  return groups.map((group) => ({
    ...group,
    head: clipSpan(group.head, from),
    children: group.children.map((span) => clipSpan(span, from)),
  }));
}

function countTicks(start: number, end: number, step: number): number {
  return Math.floor(end / step) - Math.ceil(start / step) + 1;
}

function findTickStep(start: number, end: number): number {
  const minutes = TICK_MINUTES.find(
    (each) => countTicks(start, end, each * MINUTE_MS) <= MAX_TICKS,
  );
  return minutes === undefined
    ? Math.ceil((end - start) / (DAY_MS * (MAX_TICKS - 1))) * DAY_MS
    : minutes * MINUTE_MS;
}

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

function readWalls(start: number, end: number, timeZone: string | undefined): [number, number] {
  return [start + findOffset(start, timeZone), end + findOffset(end, timeZone)];
}

function wordTick(at: number, step: number, timeZone?: string): TraceTick {
  const when = new Date(at).toISOString();
  const label = step >= DAY_MS ? localTime(when, timeZone) : clockTime(when, timeZone);
  return { at, label };
}

/** On `timeZone`'s clock, the local one by default. */
function listAxisTicks(start: number, end: number, timeZone?: string): TraceTick[] {
  const [wallStart, wallEnd] = readWalls(start, end, timeZone);
  const step = findTickStep(wallStart, wallEnd);
  return placeTicks(wallStart, wallEnd, step, timeZone).map((at) => wordTick(at, step, timeZone));
}

function findLatest(groups: readonly TraceGroup[]): number {
  const spans = groups.flatMap((group) => [group.head, ...group.children]);
  return Math.max(...spans.flatMap((span) => [span.start, span.end]));
}

function buildAxis(
  groups: readonly TraceGroup[],
  now: number,
  from: number | null,
  timeZone?: string,
): TraceAxis | null {
  if (groups.length === 0) {
    return null;
  }
  const start = from ?? Math.min(...groups.map((group) => group.head.start));
  const end = Math.max(now, findLatest(groups));
  return { start, end, ticks: listAxisTicks(start, end, timeZone) };
}

function listItems(groups: readonly TraceGroup[]): string[] {
  const ids = groups.flatMap((group) => [group.head, ...group.children].map((span) => span.task));
  return [...new Set(ids)];
}

function findMotion(tasks: readonly TaskState[], items: readonly string[]): TraceMotion {
  const drawn = new Set(items);
  const open = tasks.some((task) => drawn.has(task.id) && task.started_at && !task.ended_at);
  return open ? "running" : "still";
}

function listAgedTasks(
  shown: readonly TaskState[],
  index: ReviewIndex,
  context: FlowContext,
  now: number,
): AgedTrace[] {
  return shown.map((task) => {
    const place = placeTask(task, buildIndexedStrip(task.id, index), context);
    return { task, place, age: findTaskAge(task, place, now) };
  });
}

function findWindowStart(window: FlowWindow, now: number): number | null {
  return window === "live" ? now - LIVE_WINDOW : null;
}

function buildWindowGates(
  rest: readonly AgedTrace[],
  window: FlowWindow,
  index: ReviewIndex,
  scenarios: readonly ScenarioChanged[],
): GateRow[] | null {
  return window === "live"
    ? buildGates(
        rest.map(({ task }) => task),
        index,
        scenarios,
      )
    : null;
}

function listTraceItems(history: FlowHistory | null, groups: readonly TraceGroup[]): string[] {
  return [...(history === null ? [] : [LANDED_SPOKE]), ...listItems(groups)];
}

export function buildTrace(
  { tasks, kept, index }: FlowTasks,
  context: FlowContext,
  now: number,
  window: FlowWindow = "session",
  timeZone?: string,
): Trace {
  const shown = filterTab(kept, "work");
  const waiting = listWaitingToMerge(tasks, context.waitingToMerge);
  const path = new Set([...waiting, ...listOpenBlockingFixes(tasks, index)]);
  const { history: older, rest } = splitLive(
    listAgedTasks(shown, index, context, now),
    window,
    now,
  );
  const timed = listTimedTasks(rest);
  const latest = sortByStart(timed.slice(-MAX_TRACE_TASKS));
  const from = findWindowStart(window, now);
  const built = latest.flatMap((each) => buildTaskGroups(each, index, { now, path }));
  const groups = clipGroups(built, from);
  const history = buildHistory(older);
  const items = listTraceItems(history, groups);
  return {
    columns: listGateColumns(context.scenarios),
    gates: buildGates(shown, index, context.scenarios),
    windowGates: buildWindowGates(rest, window, index, context.scenarios),
    why: wordWhyHeld(context.mergeHolds, waiting),
    history,
    groups,
    axis: buildAxis(groups, now, from, timeZone),
    leftOut: wordLeftOut(timed.length - latest.length, "the waterfall", MAX_TRACE_TASKS),
    untimed: wordUntimed(rest.filter(({ task }) => isUntimed(task)).length),
    items,
    motion: findMotion(tasks, items),
  };
}

/** `depth` is 0 for a group's head and 1 under it. */
export interface TraceRow {
  readonly key: string;
  readonly span: TraceSpan;
  readonly depth: 0 | 1;
  readonly group: string | null;
  readonly heads: TraceGroupKind | null;
}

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
