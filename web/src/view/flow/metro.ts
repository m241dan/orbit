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
import { type FlowPlace, type FlowReach, type FlowStation, placeTask } from "./stages";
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
 * and the column it has `reached`, its station's but at least `start`: a queued fix, standing at
 * Draft, has reached Code, where its line starts.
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
 * bottom, the `items` `j`/`k` step through, their tasks' ids in line order, its `chips`, and the
 * note on the earlier tasks left out past its limit, if any, `earlier`.
 */
export interface Metro {
  readonly columns: number;
  readonly rows: number;
  readonly lines: readonly MetroLine[];
  readonly items: readonly string[];
  readonly chips: MetroChips;
  readonly earlier: string | null;
}

/**
 * How many lines the map draws at most, the latest Work tasks in task order: enough for a working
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

/** The line of `task` at `row`, as the session's review `index` and the work `waiting` have it. */
function buildLine(
  task: TaskState,
  row: number,
  index: ReviewIndex,
  waiting: readonly string[],
  rows: ReadonlyMap<string, number>,
): MetroLine {
  const strip = buildIndexedStrip(task.id, index);
  const place = placeLine(task, placeTask(task, strip, waiting));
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
  };
}

/** Whether `line`'s track starts at Draft, as every line's but a branching fix's does. */
export function isDraftStart(line: MetroLine): boolean {
  return line.start === COLUMNS.draft;
}

/**
 * Whether `other`'s branch shares the column of `branch`, the branch of the fix line at `row`, and
 * turns later, above a lower row, while its vertical overlaps this one's: it leaves above `row`,
 * not at it, where this one's vertical ends.
 */
function isLaterNeighbour(branch: MetroBranch, row: number, other: MetroLine): boolean {
  return other.row > row && other.branch?.column === branch.column && other.branch.row < row;
}

/**
 * The lanes of `lines`' branches, by their fix rows: 0 for a branch whose vertical overlaps no
 * later-turning branch's at its column, else one outside the outermost of theirs, found from the
 * latest-turning branch up so each neighbour's lane is known first.
 */
function placeLanes(lines: readonly MetroLine[]): ReadonlyMap<number, number> {
  return lines
    .flatMap((line) => (line.branch === null ? [] : [{ row: line.row, branch: line.branch }]))
    .toSorted((a, b) => b.row - a.row)
    .reduce((lanes, { row, branch }) => {
      const outer = lines
        .filter((other) => isLaterNeighbour(branch, row, other))
        .map((other) => lanes.get(other.row) as number);
      return new Map(lanes).set(row, outer.length === 0 ? 0 : 1 + Math.max(...outer));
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

/**
 * The Metro map of `flow`'s tasks, the session's: a line per Work task its filter kept, the latest
 * `MAX_METRO_LINES` in task order, review tasks drawing none, each standing where it reached, as
 * `flow`'s review index and `context` have it, a fix branching from the line that filed it, the
 * capacity chips, and the note on the earlier tasks left out.
 */
export function buildMetro({ tasks, kept, index }: FlowTasks, context: FlowContext): Metro {
  const work = filterTab(kept, "work");
  const shown = work.slice(-MAX_METRO_LINES);
  const rows = new Map(shown.map((task, row) => [task.id, row]));
  const built = shown.map((task, row) => buildLine(task, row, index, context.waitingToMerge, rows));
  const lanes = placeLanes(built);
  const lines = built.map((line) => placeLane(line, lanes));
  return {
    columns: METRO_STATIONS.length,
    rows: lines.length,
    lines,
    items: lines.map((line) => line.id),
    chips: buildChips(tasks),
    earlier: wordEarlier(work.length - shown.length, "Metro", MAX_METRO_LINES),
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
 * A branch's route: down from `top` at its source column's left, `source`, along `turn`, above
 * its fix row, and down at the Code node's `end` to that node's top, `bottom`, its corners rounded
 * by `radius`; and its SVG `path`.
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
 * The route of `branch` to the fix line at `row`, laid on `frame`: down its lane left of its
 * source column, from under the source's node, across midway between the row above's lowest note
 * and the fix row's largest node, and down into that row's Code node.
 */
export function routeBranch(branch: MetroBranch, row: number, frame: MetroFrame): BranchRoute {
  const source = frame.x(branch.column) - (BRANCH_INSET + BRANCH_LANE_GAP * branch.lane);
  const top = frame.y(branch.row) + frame.ring;
  const bottom = frame.y(row) - frame.ring;
  const turn = (frame.y(row - 1) + frame.notesBottom + bottom) / 2;
  const end = frame.x(COLUMNS.code);
  const radius = Math.max(
    0,
    Math.min(BRANCH_CORNER, bottom - turn, turn - top, (source - end) / 2),
  );
  const path =
    `M${source},${top} V${turn - radius} Q${source},${turn} ${source - radius},${turn} ` +
    `H${end + radius} Q${end},${turn} ${end},${turn + radius} V${bottom}`;
  return { source, top, turn, end, bottom, radius, path };
}

/** `label` cut to `chars` characters, the last an ellipsis, when it's longer. */
export function cutLabel(label: string, chars: number): string {
  return label.length <= chars ? label : `${label.slice(0, Math.max(0, chars - 1))}…`;
}
