/**
 * The Metro tab's view model: a line per Work task through the stations Draft, Code, Checks,
 * Land, Lenses, Merge pass and Done, where each line stands and how it got there, the fix lines'
 * branches, and the capacity chips, laid out in abstract units for its renderer to scale.
 */

import type { TaskState } from "../../protocol";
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
import { LANDED_SPOKE, type OrbitalTask } from "./orbital";
import { type FlowPlace, type FlowReach, type FlowStation, placeTask } from "./stages";
import {
  type FlowWindow,
  findAxisEnd,
  findTaskAge,
  listHistory,
  readTime,
  stepFadeByAge,
} from "./window";
import { wordEarlier } from "./words";

/** A station of the Metro map, a column of its own. */
export type MetroStation = FlowStation;

/** The stations in their columns' order, each with its head's label. */
export const METRO_STATIONS: readonly { readonly station: MetroStation; readonly label: string }[] =
  [
    { station: "draft", label: "Draft" },
    { station: "code", label: "Code" },
    { station: "checks", label: "Checks" },
    { station: "land", label: "Land" },
    { station: "lenses", label: "Lenses" },
    { station: "merge", label: "Merge pass" },
    { station: "done", label: "Done" },
  ];

/**
 * How a line reached its station: `passed` it, done; stands there `here` now; `failed` there;
 * `held` there, waiting to merge; or, a draft waiting on the user to accept it, `drafted` at Draft.
 */
export type MetroReach = FlowReach | "drafted";

/** Where a line stands: its `station`, and how it reached it. */
export interface MetroPlace extends Omit<FlowPlace, "reach"> {
  readonly reach: MetroReach;
}

/**
 * Where a fix line branches from: the line of the task `from`, at `row`, at the station `column`,
 * with its `label`, `fix F1` or `fix of checks`, and its `lane` among the branches at the same
 * column whose verticals, from source row to fix row, overlap its own: one outside the outermost
 * lane of the later-turning branches its vertical overlaps, or 0, nearest the column, when it
 * overlaps none, so an earlier one, turning first, runs outside the later ones without crossing
 * them.
 */
export interface MetroBranch {
  readonly from: string;
  readonly row: number;
  readonly column: number;
  readonly label: string;
  readonly lane: number;
}

/** Words under a station: their `text`, and the `column` of the station they sit under. */
export interface MetroNote {
  readonly text: string;
  readonly column: number;
}

/**
 * Which line of notes under a row a note sits on: `beside` the lens letters and the merge note,
 * or `below` them, where a failure's reason goes when another note shares its column.
 */
export type MetroTier = "beside" | "below";

/** Why a line failed: its `text`, under the station's `column` it failed at, on its `tier`. */
export interface MetroReason extends MetroNote {
  readonly tier: MetroTier;
}

/**
 * A task's line: its task's `id` and `title`, its `row`, its role `hue` from 1 to 6, the station
 * it reached, that station's `column`, how it reached it, the `reason` it failed, if it did, the
 * lens letters under Lenses, `F B T L S P`, and the note under Merge pass, `2 findings → 2 fixes`,
 * if it was reviewed and reported findings, where it branches from, if it's a fix, the column
 * its track starts at, `start`: Code for a fix that branches, where its branch joins it, else Draft,
 * the column it has `reached`, its station's but at least `start`: a queued fix, standing at
 * Draft, has reached Code, where its line starts, its `fade`, how strongly it's drawn: 1 in
 * flight and in Session, fainter as Live's recent work ages, and when its task `started` and
 * `ended`, in milliseconds since the epoch, none while it hasn't.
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

/**
 * The capacity chips: whether the checks are busy, `checks busy`, under Checks, and
 * `2 reviews running`, under Lenses.
 */
export interface MetroChips {
  readonly checks: MetroNote;
  readonly reviews: MetroNote;
}

/**
 * The Metro map: its `columns`, a station each, its `rows`, a line each, the `lines` top to
 * bottom, the `items` `j`/`k` step through, their tasks' ids in line order, then the stub's
 * `LANDED_SPOKE` if there is one, its `chips`, the note on the earlier tasks left out past its
 * limit, if any, `earlier`, and in Live, how many tasks landed before the window, `stub`, one
 * `<n> landed earlier` row at the foot below the lines, or none, those tasks, `folded`, in
 * task order, as the Landed card lists them, the `window` it was built in, and the instant its 3D
 * time axis ends at, `axisEnd`, the end of the `METRO_AXIS_STEP` the time it was built at falls in.
 */
export interface Metro {
  readonly columns: number;
  readonly rows: number;
  readonly lines: readonly MetroLine[];
  readonly items: readonly string[];
  readonly chips: MetroChips;
  readonly earlier: string | null;
  readonly stub: number | null;
  readonly folded: readonly OrbitalTask[];
  readonly window: FlowWindow;
  readonly axisEnd: number;
}

/**
 * How many lines the map draws at most, the latest Work tasks in task order, or in Live the
 * latest active: enough for a working
 * stretch, few enough that the 3D tunnel's lanes, spread around one ring, stay apart.
 */
export const MAX_METRO_LINES = 30;

/** What the chips say of the checks while a task verifies, and while none does. */
export const CHECKS_BUSY = "checks busy";
export const CHECKS_FREE = "checks free";

/** What a line failed at Merge pass, or at Lenses, says when its review task gave no reason. */
export const MERGE_PASS_FAILED = "merge pass failed";
export const LENS_FAILED = "lens failed";

/** What a line failed at each review station says without its review task's reason. */
const REVIEW_FAILURES: Readonly<Partial<Record<MetroStation, string>>> = {
  lenses: LENS_FAILED,
  merge: MERGE_PASS_FAILED,
};

/** The label of a branch from a fixed task's failed checks. */
export const FIX_OF_CHECKS = "fix of checks";

/** The column of each station. */
const COLUMNS: Readonly<Record<MetroStation, number>> = Object.fromEntries(
  METRO_STATIONS.map(({ station }, column) => [station, column]),
) as Record<MetroStation, number>;

/** The review task among `reviews` a line failed at `station` failed by: its merge pass, or a lens. */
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

/**
 * Why `task`'s line failed at `place`: at Lenses or Merge pass, the failed review task's reason
 * among `index`'s, else saying which failed; elsewhere, the task's own reason.
 */
function findReason(task: TaskState, place: MetroPlace, index: ReviewIndex): string {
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

/** The note under Merge pass of a reviewed task's `strip`: `2 findings → 2 fixes`; none for none. */
function wordMergeNote(strip: LensStrip | null): MetroNote | null {
  if (strip === null || strip.count === 0) {
    return null;
  }
  const text = `${countNoun(strip.count, "finding")} → ${countNoun(strip.fixes.length, "fix", "fixes")}`;
  return { text, column: COLUMNS.merge };
}

/** The lens letters under Lenses of a reviewed task's `strip`, `F B T L S P`; none unreviewed. */
function wordLenses(strip: LensStrip | null): MetroNote | null {
  if (strip === null) {
    return null;
  }
  return { text: strip.squares.map((square) => square.letter).join(" "), column: COLUMNS.lenses };
}

/** A branch from the line of `from`, at `station`, labelled `label`; none while it isn't drawn. */
function buildBranch(
  from: string,
  station: MetroStation,
  label: string,
  rows: ReadonlyMap<string, number>,
): MetroBranch | null {
  const row = rows.get(from);
  return row === undefined ? null : { from, row, column: COLUMNS[station], label, lane: 0 };
}

/**
 * Where `task`'s line branches from, its `rows` the lines drawn: a fix filed from a reviewed
 * task's finding from that task's Merge pass, labelled with its findings, `fix F1`; another fix
 * from its fixed task's Checks; none for a task that fixes nothing.
 */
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

/**
 * Why `task`'s line at `place` failed, under its station, on its own tier below the `notes` when
 * one of them shares its column, beside them otherwise; none for a line that didn't fail.
 */
function placeReason(
  task: TaskState,
  place: MetroPlace,
  index: ReviewIndex,
  notes: readonly (MetroNote | null)[],
): MetroReason | null {
  if (place.reach !== "failed") {
    return null;
  }
  const column = COLUMNS[place.station];
  const shared = notes.some((note) => note?.column === column);
  return { text: findReason(task, place, index), column, tier: shared ? "below" : "beside" };
}

/** Where `task`'s line stands, its stage `place`: a draft `drafted`, others as `place` has it. */
function placeLine(task: TaskState, place: FlowPlace): MetroPlace {
  return findStatus(task) === "draft" ? { ...place, reach: "drafted" } : place;
}

/** A Work task with its lens `strip` and where it stands on Flow's stages, its `place`. */
interface PlacedTask {
  readonly task: TaskState;
  readonly strip: LensStrip | null;
  readonly place: FlowPlace;
}

/** The tasks of `work`, each with its strip from `index` and its place, as `waiting` has it. */
function placeTasks(
  work: readonly TaskState[],
  index: ReviewIndex,
  waiting: readonly string[],
): PlacedTask[] {
  return work.map((task) => {
    const strip = buildIndexedStrip(task.id, index);
    return { task, strip, place: placeTask(task, strip, waiting) };
  });
}

/**
 * The line of `placed`'s task at `row`, as the session's review `index` has it, branching from
 * the `rows` drawn, drawn as strongly as `fade`.
 */
function buildLine(
  { task, strip, place: stage }: PlacedTask,
  row: number,
  index: ReviewIndex,
  rows: ReadonlyMap<string, number>,
  fade: number,
): MetroLine {
  const place = placeLine(task, stage);
  const lenses = wordLenses(strip);
  const mergeNote = wordMergeNote(strip);
  const branch = findBranch(task, index, rows);
  const column = COLUMNS[place.station];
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
    reason: placeReason(task, place, index, [lenses, mergeNote]),
    lenses,
    mergeNote,
    branch,
    fade,
    started: readTime(task.started_at),
    ended: readTime(task.ended_at),
  };
}

/** Whether `line`'s track starts at Draft, as every line's but a branching fix's does. */
export function isDraftStart(line: MetroLine): boolean {
  return line.start === COLUMNS.draft;
}

/** A fix line's `row` and its `branch`. */
interface BranchAt {
  readonly row: number;
  readonly branch: MetroBranch;
}

/**
 * Whether the branch to the fix at `row` runs up to it, from a source drawn below, as in Live,
 * where a fix's line, active later than its source's, runs above it; else it runs down.
 */
function isRising(branch: MetroBranch, row: number): boolean {
  return branch.row > row;
}

/** Where a branch to the fix at `row` turns, in rows: half a row on its source's side of `row`. */
function findTurnRow({ row, branch }: BranchAt): number {
  return isRising(branch, row) ? row + 0.5 : row - 0.5;
}

/**
 * Whether `other`'s branch shares the column of `at`'s and its vertical, from its source row to
 * where it turns, runs past where `at`'s turns, so `at`'s, turning across it, runs outside it.
 */
function isCrossedBy(at: BranchAt, other: BranchAt): boolean {
  const turn = findTurnRow(at);
  const [low, high] = [other.branch.row, findTurnRow(other)].toSorted((a, b) => a - b) as [
    number,
    number,
  ];
  return other.branch.column === at.branch.column && low < turn && turn < high;
}

/**
 * The order lanes are found in: falling branches from the latest-turning up, then rising ones
 * from the earliest-turning down, so each one crossed is placed first.
 */
function orderTurns(branches: readonly BranchAt[]): BranchAt[] {
  const rank = ({ row, branch }: BranchAt) =>
    isRising(branch, row) ? branches.length + row : -row;
  return branches.toSorted((a, b) => rank(a) - rank(b));
}

/**
 * The lanes of `lines`' branches, by their fix rows: 0 for a branch whose turn crosses no other
 * branch's vertical at its column, else one outside the outermost of those it crosses, found in
 * `orderTurns`' order so each one crossed is placed first.
 */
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

/** `line` with its branch's lane from `lanes`, by fix row. */
function placeLane(line: MetroLine, lanes: ReadonlyMap<number, number>): MetroLine {
  const branch = line.branch;
  if (branch === null) {
    return line;
  }
  return { ...line, branch: { ...branch, lane: lanes.get(line.row) as number } };
}

/** The capacity chips of `tasks`, the session's: the checks busy or free, the reviews running. */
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

/** When `task` was last active: its end, else its start, else `now`, as a queued task counts. */
function findLastActive(task: TaskState, now: number): number {
  return readTime(task.ended_at) ?? readTime(task.started_at) ?? now;
}

/** `placed` by when each was last active at `now`, the latest first, the newer task on a tie. */
function orderByActivity(placed: readonly PlacedTask[], now: number): PlacedTask[] {
  return placed
    .map((each, at) => ({ each, at, active: findLastActive(each.task, now) }))
    .toSorted((a, b) => b.active - a.active || b.at - a.at)
    .map(({ each }) => each);
}

/**
 * The lines Metro draws of `placed` in `window` at `now`, before those past its limit are left
 * out, and the tasks folded into its stub: in Live, the landed ones whose work is history fold,
 * and the rest run by last activity; in Session, every task, in task order, and none fold.
 */
function splitHistory(
  placed: readonly PlacedTask[],
  window: FlowWindow,
  now: number,
): [rest: PlacedTask[], history: PlacedTask[]] {
  if (window === "session") {
    return [[...placed], []];
  }
  const history = new Set(listHistory(placed, now));
  return [
    orderByActivity(
      placed.filter((each) => !history.has(each)),
      now,
    ),
    [...history],
  ];
}

/**
 * How strongly `placed`'s line is drawn in `window` at `now`: faded with age in steps if it's
 * Live's recent work, so the map changes only as a line steps.
 */
function fadeLine({ task, place }: PlacedTask, window: FlowWindow, now: number): number {
  return window === "live" && findTaskAge(task, place, now) === "recent"
    ? stepFadeByAge(task, now)
    : 1;
}

/**
 * The lines `MAX_METRO_LINES` keeps of `rest` in `window`: the first in Live, the latest active;
 * the last in Session, the latest in task order.
 */
function capLines(rest: readonly PlacedTask[], window: FlowWindow): PlacedTask[] {
  return window === "live" ? rest.slice(0, MAX_METRO_LINES) : rest.slice(-MAX_METRO_LINES);
}

/**
 * The Metro map of `flow`'s tasks, the session's, in `window` at `now`: a line per Work task its
 * filter kept, review tasks drawing none, each standing where it reached, as `flow`'s review index
 * and `context` have it, a fix branching from the line that filed it, the capacity chips, and the
 * note on the earlier tasks left out. In Session, the latest `MAX_METRO_LINES` in task order, at
 * full strength. In Live, the landed tasks whose work is history fold into the stub at the foot;
 * the rest run by last activity, the latest at the top, the first `MAX_METRO_LINES` of them drawn,
 * recent work fading with age.
 */
export function buildMetro(
  { tasks, kept, index }: FlowTasks,
  context: FlowContext,
  window: FlowWindow = "session",
  now = 0,
): Metro {
  const placed = placeTasks(filterTab(kept, "work"), index, context.waitingToMerge);
  const [rest, history] = splitHistory(placed, window, now);
  const shown = capLines(rest, window);
  const rows = new Map(shown.map(({ task }, row) => [task.id, row]));
  const built = shown.map((each, row) =>
    buildLine(each, row, index, rows, fadeLine(each, window, now)),
  );
  const lanes = placeLanes(built);
  const lines = built.map((line) => placeLane(line, lanes));
  const stub = history.length > 0 ? history.length : null;
  return {
    columns: METRO_STATIONS.length,
    rows: lines.length,
    lines,
    items: [...lines.map((line) => line.id), ...(stub === null ? [] : [LANDED_SPOKE])],
    chips: buildChips(tasks),
    earlier: wordEarlier(rest.length - shown.length, "Metro", MAX_METRO_LINES),
    stub,
    folded: history.map(({ task }) => ({ id: task.id, title: extractTitle(task.task.prompt) })),
    window,
    axisEnd: findAxisEnd(now),
  };
}

/**
 * Where a map's marks land: each column's `x`, each row's `y`, how far above a row's centre its
 * largest node reaches, `ring`, and how far below it its lowest note reaches, `notesBottom`.
 */
export interface MetroFrame {
  readonly x: (column: number) => number;
  readonly y: (row: number) => number;
  readonly ring: number;
  readonly notesBottom: number;
}

/**
 * A branch's route: from its source node's edge, `top`, at its source column's left, `source`,
 * along `turn`, beside its fix row, and at the Code node's `end` to that node's edge, `bottom`, its
 * corners rounded by `radius`; and its SVG `path`. A falling branch runs down, `top` above
 * `bottom`; a rising one, in Live, up, `top` below `bottom`.
 */
export interface BranchRoute {
  readonly source: number;
  readonly top: number;
  readonly turn: number;
  readonly end: number;
  readonly bottom: number;
  readonly radius: number;
  readonly path: string;
}

/** How far left of its column a branch's first lane runs, how far apart lanes run, its corners. */
export const BRANCH_INSET = 4;
export const BRANCH_LANE_GAP = 6;
export const BRANCH_CORNER = 12;

/**
 * Where a branch turns beside the fix row `row` on `frame`, running down, `way` 1, or up, -1:
 * midway between the row above's lowest note and the fix row's largest node, or between the fix
 * row's lowest note and the row below's largest node.
 */
function findTurn(row: number, way: 1 | -1, frame: MetroFrame): number {
  return way > 0
    ? (frame.y(row - 1) + frame.notesBottom + frame.y(row) - frame.ring) / 2
    : (frame.y(row) + frame.notesBottom + frame.y(row + 1) - frame.ring) / 2;
}

/**
 * The route of `branch` to the fix line at `row`, laid on `frame`: down its lane left of its
 * source column, from under the source's node, across midway between the row above's lowest note
 * and the fix row's largest node, and down into that row's Code node; or, rising from a source
 * below, up from above the source's node, across midway between the fix row's lowest note and the
 * row below's largest node, and up into the Code node.
 */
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
