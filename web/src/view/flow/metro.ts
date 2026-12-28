import type { ScenarioChanged, TaskState } from "../../protocol";
import {
  buildIndexedStrip,
  FAIL_LOOK_STATUSES,
  LENSES,
  type LensStrip,
  MERGE_PASS_ORIGIN,
  type ReviewIndex,
} from "../lensStrip";
import { pickRoleHue } from "../roles";
import { ACTIVE_STATUSES, extractTitle, findStatus } from "../tasks";
import { filterTab } from "../taskTabs";
import { countNoun } from "../wording";
import type { FlowContext, FlowTasks } from "./filters";
import { LANDED_SPOKE } from "./orbital";
import { hasScenarios } from "./scenarioGate";
import { type FlowPlace, type FlowReach, type FlowStation, placeTask } from "./stages";
import {
  buildHistory,
  type FlowHistory,
  type FlowWindow,
  fadeInWindow,
  readTime,
  splitLive,
  stepFadeByAge,
} from "./window";
import { wordLeftOut } from "./words";

type MetroStation = FlowStation;

interface MetroStationHead {
  readonly station: MetroStation;
  readonly label: string;
}

export const METRO_STATIONS: readonly MetroStationHead[] = [
  { station: "draft", label: "Draft" },
  { station: "code", label: "Code" },
  { station: "checks", label: "Checks" },
  { station: "land", label: "Land" },
  { station: "lenses", label: "Lenses" },
  { station: "prove", label: "Prove" },
  { station: "merge", label: "Merge pass" },
  { station: "done", label: "Done" },
];

const SCENARIOS_STATION: MetroStationHead = { station: "scenarios", label: "Scenarios" };

export function listMetroStations(
  scenarios: readonly ScenarioChanged[],
): readonly MetroStationHead[] {
  return hasScenarios(scenarios)
    ? [...METRO_STATIONS.slice(0, -1), SCENARIOS_STATION, ...METRO_STATIONS.slice(-1)]
    : METRO_STATIONS;
}

type MetroReach = FlowReach | "drafted";

interface MetroPlace extends Omit<FlowPlace, "reach"> {
  readonly reach: MetroReach;
}

/**
 * `lane` counts out from 0, nearest `column`: an earlier-turning branch runs outside the later ones
 * its vertical overlaps, so none cross.
 */
interface MetroBranch {
  readonly from: string;
  readonly row: number;
  readonly column: number;
  readonly label: string;
  readonly lane: number;
}

export interface MetroNote {
  readonly text: string;
  readonly column: number;
}

type MetroTier = "beside" | "below";

interface MetroReason extends MetroNote {
  readonly tier: MetroTier;
}

/**
 * `start` is Code for a branching fix, else Draft, and `reached` is at least `start`. `started` and
 * `ended` are milliseconds since the epoch.
 */
export interface MetroLine extends MetroPlace {
  readonly id: string;
  readonly title: string;
  readonly row: number;
  readonly hue: number;
  readonly column: number;
  readonly start: number;
  readonly reached: number;
  readonly reason: MetroReason | null;
  readonly lenses: MetroNote | null;
  readonly mergeNote: MetroNote | null;
  readonly branch: MetroBranch | null;
  readonly fade: number;
  readonly started: number | null;
  readonly ended: number | null;
}

interface MetroChips {
  readonly checks: MetroNote;
  readonly reviews: MetroNote;
}

/**
 * `items` are the lines' task ids in order, then `LANDED_SPOKE` when there is a `history` stub.
 */
export interface Metro {
  readonly stations: readonly MetroStationHead[];
  readonly columns: number;
  readonly rows: number;
  readonly lines: readonly MetroLine[];
  readonly items: readonly string[];
  readonly chips: MetroChips;
  readonly leftOut: string | null;
  readonly history: FlowHistory | null;
  readonly window: FlowWindow;
}

const MAX_METRO_LINES = 30;

const CHECKS_BUSY = "checks busy";
const CHECKS_FREE = "checks free";

const SCENARIO_FAILING = "scenario failing";
const MERGE_PASS_FAILED = "merge pass failed";
const LENS_FAILED = "lens failed";

const REVIEW_FAILURES: Readonly<Partial<Record<MetroStation, string>>> = {
  lenses: LENS_FAILED,
  merge: MERGE_PASS_FAILED,
};

const FIX_OF_CHECKS = "fix of checks";

type MetroColumns = Readonly<Record<MetroStation, number>>;

function mapColumns(stations: readonly MetroStationHead[]): MetroColumns {
  return Object.fromEntries(stations.map(({ station }, column) => [station, column])) as Record<
    MetroStation,
    number
  >;
}

const COLUMNS = mapColumns(METRO_STATIONS);

function findFailedReview(
  station: MetroStation,
  reviews: readonly TaskState[],
): TaskState | undefined {
  if (station === "merge") {
    return reviews.findLast((each) => each.origin === MERGE_PASS_ORIGIN);
  }
  return LENSES.map(({ role }) => reviews.findLast((each) => each.task.role === role)).find(
    (each) => each !== undefined && FAIL_LOOK_STATUSES.has(findStatus(each)),
  );
}

function findReason(task: TaskState, place: MetroPlace, index: ReviewIndex): string {
  if (place.station === "scenarios") {
    return SCENARIO_FAILING;
  }
  const fallback = REVIEW_FAILURES[place.station];
  if (fallback === undefined) {
    return task.reason ?? "";
  }
  const failed = findFailedReview(
    place.station,
    index.reviews.get(task.id) as readonly TaskState[],
  );
  return failed?.reason || fallback;
}

function wordMergeNote(strip: LensStrip | null): MetroNote | null {
  if (strip === null || strip.count === 0) {
    return null;
  }
  const text = `${countNoun(strip.count, "finding")} → ${countNoun(strip.fixes.length, "fix", "fixes")}`;
  return { text, column: COLUMNS.merge };
}

function wordLenses(strip: LensStrip | null): MetroNote | null {
  if (strip === null) {
    return null;
  }
  return { text: strip.squares.map((square) => square.letter).join(" "), column: COLUMNS.lenses };
}

function buildBranch(
  from: string,
  station: MetroStation,
  label: string,
  rows: ReadonlyMap<string, number>,
): MetroBranch | null {
  const row = rows.get(from);
  return row === undefined ? null : { from, row, column: COLUMNS[station], label, lane: 0 };
}

function findBranch(
  task: TaskState,
  index: ReviewIndex,
  rows: ReadonlyMap<string, number>,
): MetroBranch | null {
  const filed = index.filed.get(task.id) ?? [];
  const reviewed = filed.flatMap((each) => each.reviewed);
  if (reviewed.length > 0) {
    const label = `fix ${filed.map(({ finding }) => finding.id).join(", ")}`;
    return buildBranch(reviewed[0] as string, "merge", label, rows);
  }
  return task.fixes ? buildBranch(task.fixes, "checks", FIX_OF_CHECKS, rows) : null;
}

function placeReason(
  { task, column }: PlacedTask,
  place: MetroPlace,
  index: ReviewIndex,
  notes: readonly (MetroNote | null)[],
): MetroReason | null {
  if (place.reach !== "failed") {
    return null;
  }
  const shared = notes.some((note) => note?.column === column);
  return { text: findReason(task, place, index), column, tier: shared ? "below" : "beside" };
}

function placeLine(task: TaskState, place: FlowPlace): MetroPlace {
  return findStatus(task) === "draft" ? { ...place, reach: "drafted" } : place;
}

interface PlacedTask {
  readonly task: TaskState;
  readonly strip: LensStrip | null;
  readonly place: FlowPlace;
  readonly column: number;
}

function placeTasks(
  work: readonly TaskState[],
  index: ReviewIndex,
  context: FlowContext,
  columns: MetroColumns,
): PlacedTask[] {
  return work.map((task) => {
    const strip = buildIndexedStrip(task.id, index);
    const place = placeTask(task, strip, context);
    return { task, strip, place, column: columns[place.station] };
  });
}

function buildLine(
  placed: PlacedTask,
  row: number,
  index: ReviewIndex,
  rows: ReadonlyMap<string, number>,
  fade: number,
): MetroLine {
  const { task, strip, column } = placed;
  const place = placeLine(task, placed.place);
  const lenses = wordLenses(strip);
  const mergeNote = wordMergeNote(strip);
  const branch = findBranch(task, index, rows);
  const start = branch === null ? COLUMNS.draft : COLUMNS.code;
  return {
    ...place,
    id: task.id,
    title: extractTitle(task.task.prompt),
    row,
    hue: pickRoleHue(task.id),
    column,
    start,
    reached: Math.max(column, start),
    reason: placeReason(placed, place, index, [lenses, mergeNote]),
    lenses,
    mergeNote,
    branch,
    fade,
    started: readTime(task.started_at),
    ended: readTime(task.ended_at),
  };
}

export function isDraftStart(line: MetroLine): boolean {
  return line.start === COLUMNS.draft;
}

interface BranchAt {
  readonly row: number;
  readonly branch: MetroBranch;
}

function isRising(branch: MetroBranch, row: number): boolean {
  return branch.row > row;
}

function findTurnRow({ row, branch }: BranchAt): number {
  return isRising(branch, row) ? row + 0.5 : row - 0.5;
}

function isCrossedBy(at: BranchAt, other: BranchAt): boolean {
  const turn = findTurnRow(at);
  const [low, high] = [other.branch.row, findTurnRow(other)].toSorted((a, b) => a - b) as [
    number,
    number,
  ];
  return other.branch.column === at.branch.column && low < turn && turn < high;
}

function orderTurns(branches: readonly BranchAt[]): BranchAt[] {
  const rank = ({ row, branch }: BranchAt) =>
    isRising(branch, row) ? branches.length + row : -row;
  return branches.toSorted((a, b) => rank(a) - rank(b));
}

function placeLanes(lines: readonly MetroLine[]): ReadonlyMap<number, number> {
  const branches = lines.flatMap((line) =>
    line.branch === null ? [] : [{ row: line.row, branch: line.branch }],
  );
  return orderTurns(branches).reduce((lanes, at) => {
    const outer = branches
      .filter((other) => lanes.has(other.row) && isCrossedBy(at, other))
      .map((other) => lanes.get(other.row) as number);
    return new Map(lanes).set(at.row, outer.length === 0 ? 0 : 1 + Math.max(...outer));
  }, new Map<number, number>());
}

function placeLane(line: MetroLine, lanes: ReadonlyMap<number, number>): MetroLine {
  const branch = line.branch;
  if (branch === null) {
    return line;
  }
  return { ...line, branch: { ...branch, lane: lanes.get(line.row) as number } };
}

function buildChips(tasks: readonly TaskState[]): MetroChips {
  const reviews = filterTab(tasks, "reviews").filter((task) =>
    ACTIVE_STATUSES.has(findStatus(task)),
  );
  const busy = tasks.some((task) => findStatus(task) === "verifying");
  return {
    checks: { text: busy ? CHECKS_BUSY : CHECKS_FREE, column: COLUMNS.checks },
    reviews: { text: `${countNoun(reviews.length, "review")} running`, column: COLUMNS.lenses },
  };
}

function findLastActive(task: TaskState, now: number): number {
  return readTime(task.ended_at) ?? readTime(task.started_at) ?? now;
}

function orderByActivity(placed: readonly PlacedTask[], now: number): PlacedTask[] {
  return placed
    .map((each, at) => ({ each, at, active: findLastActive(each.task, now) }))
    .toSorted((a, b) => b.active - a.active || b.at - a.at)
    .map(({ each }) => each);
}

function orderLines(rest: readonly PlacedTask[], window: FlowWindow, now: number): PlacedTask[] {
  return window === "live" ? orderByActivity(rest, now) : [...rest];
}

function fadeLine({ task, place }: PlacedTask, window: FlowWindow, now: number): number {
  return fadeInWindow(task, place, window, now, stepFadeByAge);
}

function capLines(rest: readonly PlacedTask[], window: FlowWindow): PlacedTask[] {
  return window === "live" ? rest.slice(0, MAX_METRO_LINES) : rest.slice(-MAX_METRO_LINES);
}

/**
 * In Session, the latest `MAX_METRO_LINES` in task order. In Live, history folds into the stub and
 * the rest run by last activity, the first `MAX_METRO_LINES` drawn.
 */
export function buildMetro(
  { tasks, kept, index }: FlowTasks,
  context: FlowContext,
  window: FlowWindow = "session",
  now = 0,
): Metro {
  const stations = listMetroStations(context.scenarios);
  const placed = placeTasks(filterTab(kept, "work"), index, context, mapColumns(stations));
  const { history: older, rest: unordered } = splitLive(placed, window, now);
  const rest = orderLines(unordered, window, now);
  const shown = capLines(rest, window);
  const rows = new Map(shown.map(({ task }, row) => [task.id, row]));
  const built = shown.map((each, row) =>
    buildLine(each, row, index, rows, fadeLine(each, window, now)),
  );
  const lanes = placeLanes(built);
  const lines = built.map((line) => placeLane(line, lanes));
  const history = buildHistory(older);
  return {
    stations,
    columns: stations.length,
    rows: lines.length,
    lines,
    items: [...lines.map((line) => line.id), ...(history === null ? [] : [LANDED_SPOKE])],
    chips: buildChips(tasks),
    leftOut: wordLeftOut(rest.length - shown.length, "Metro", MAX_METRO_LINES),
    history,
    window,
  };
}

/**
 * `ring` is how far above a row's centre its largest node reaches, `notesBottom` how far below it
 * its lowest note reaches.
 */
export interface MetroFrame {
  readonly x: (column: number) => number;
  readonly y: (row: number) => number;
  readonly ring: number;
  readonly notesBottom: number;
}

/** A falling branch has `top` above `bottom`; a rising one, in Live, below. */
interface BranchRoute {
  readonly source: number;
  readonly top: number;
  readonly turn: number;
  readonly end: number;
  readonly bottom: number;
  readonly radius: number;
  readonly path: string;
}

const BRANCH_INSET = 4;
const BRANCH_LANE_GAP = 6;
const BRANCH_CORNER = 12;

function findTurn(row: number, way: 1 | -1, frame: MetroFrame): number {
  return way > 0
    ? (frame.y(row - 1) + frame.notesBottom + frame.y(row) - frame.ring) / 2
    : (frame.y(row) + frame.notesBottom + frame.y(row + 1) - frame.ring) / 2;
}

export function routeBranch(branch: MetroBranch, row: number, frame: MetroFrame): BranchRoute {
  const source = frame.x(branch.column) - (BRANCH_INSET + BRANCH_LANE_GAP * branch.lane);
  const end = frame.x(COLUMNS.code);
  const way = isRising(branch, row) ? -1 : (1 as const);
  const top = frame.y(branch.row) + way * frame.ring;
  const bottom = frame.y(row) - way * frame.ring;
  const turn = findTurn(row, way, frame);
  const radius = Math.max(
    0,
    Math.min(BRANCH_CORNER, way * (bottom - turn), way * (turn - top), (source - end) / 2),
  );
  const bend = way * radius;
  const path =
    `M${source},${top} V${turn - bend} Q${source},${turn} ${source - radius},${turn} ` +
    `H${end + radius} Q${end},${turn} ${end},${turn + bend} V${bottom}`;
  return { source, top, turn, end, bottom, radius, path };
}
