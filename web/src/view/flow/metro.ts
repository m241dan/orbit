/**
 * The Metro tab's view model: a line per Work task through the stations Draft, Code, Checks,
 * Land, Lenses, Merge pass and Done, where each line stands and how it got there, the fix lines'
 * branches, and the capacity chips, laid out in abstract units for its renderer to scale.
 */

import type { TaskState } from "../../protocol";
import {
  buildIndexedStrip,
  buildReviewIndex,
  FAILED_STATUSES,
  LENSES,
  type LensLook,
  type LensStrip,
  MERGE_PASS_ORIGIN,
  type ReviewIndex,
} from "../lensStrip";
import { pickRoleHue } from "../roles";
import { extractTitle, findStatus } from "../tasks";
import { filterTab } from "../taskTabs";
import { countNoun } from "../workspaces";
import { type FlowContext, type FlowFilter, filterFlowTasks } from "./filters";

/** A station of the Metro map, a column of its own. */
export type MetroStation = "draft" | "code" | "checks" | "land" | "lenses" | "merge" | "done";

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
 * How a line reached its station: `passed` it, done; stands there `here` now; `failed` there; or
 * `held` there, waiting to merge.
 */
export type MetroReach = "passed" | "here" | "failed" | "held";

/** Where a line stands: its `station`, and how it reached it. */
export interface MetroPlace {
  readonly station: MetroStation;
  readonly reach: MetroReach;
}

/**
 * Where a fix line branches from: the line of the task `from`, at `row`, at the station `column`,
 * with its `label`, `fix F1` or `fix of checks`.
 */
export interface MetroBranch {
  readonly from: string;
  readonly row: number;
  readonly column: number;
  readonly label: string;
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
 * if it was reviewed and reported findings, and where it branches from, if it's a fix.
 */
export interface MetroLine extends MetroPlace {
  readonly id: string;
  readonly title: string;
  readonly row: number;
  readonly hue: number;
  readonly column: number;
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
 * bottom, the `items` `j`/`k` step through, their tasks' ids in line order, and its `chips`.
 */
export interface Metro {
  readonly columns: number;
  readonly rows: number;
  readonly lines: readonly MetroLine[];
  readonly items: readonly string[];
  readonly chips: MetroChips;
}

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

/** Where a task at each status that neither failed nor completed stands. */
const PLACES: Readonly<Partial<Record<NonNullable<TaskState["status"]>, MetroPlace>>> = {
  draft: { station: "draft", reach: "here" },
  pending: { station: "draft", reach: "here" },
  running: { station: "code", reach: "here" },
  verifying: { station: "checks", reach: "here" },
};

/** The statuses at which a task runs. */
const RUNNING_STATUSES: ReadonlySet<NonNullable<TaskState["status"]>> = new Set([
  "running",
  "verifying",
]);

/** A landed line at Done. */
const DONE: MetroPlace = { station: "done", reach: "passed" };

/** A line standing at the merge pass. */
const AT_MERGE: MetroPlace = { station: "merge", reach: "here" };

/** Where a line stands by its merge pass's look: Done once done, failed there, else there. */
const MERGE_PLACES: Readonly<Record<LensLook, MetroPlace>> = {
  ok: DONE,
  find: AT_MERGE,
  block: AT_MERGE,
  run: AT_MERGE,
  wait: AT_MERGE,
  fail: { station: "merge", reach: "failed" },
};

/**
 * Where a reviewed, landed task with no merge pass stands by its `strip`: at Merge pass when its
 * lenses reported findings, as one is queued for them; else failed at Lenses when a lens failed;
 * else Done.
 */
function placeUnmerged(strip: LensStrip): MetroPlace {
  if (strip.count > 0) {
    return AT_MERGE;
  }
  return strip.squares.some((square) => square.look === "fail")
    ? { station: "lenses", reach: "failed" }
    : DONE;
}

/**
 * Where a reviewed, landed task stands by its `strip`: at Lenses while a lens runs or waits; as
 * its merge pass has it when it has one; else as `placeUnmerged` has it.
 */
function placeReviewed(strip: LensStrip): MetroPlace {
  if (strip.squares.some((square) => square.look === "run" || square.look === "wait")) {
    return { station: "lenses", reach: "here" };
  }
  return strip.merge === null ? placeUnmerged(strip) : MERGE_PLACES[strip.merge.look];
}

/**
 * Where a completed `task` stands: held at Land while `waiting` to merge, else Done once landed
 * with no review, else as its review's `strip` has it.
 */
function placeCompleted(
  task: TaskState,
  strip: LensStrip | null,
  waiting: readonly string[],
): MetroPlace {
  if (waiting.includes(task.id)) {
    return { station: "land", reach: "held" };
  }
  return strip === null ? DONE : placeReviewed(strip);
}

/** Where `task` stands, its review's `strip` and the tasks `waiting` to merge read. */
function placeTask(
  task: TaskState,
  strip: LensStrip | null,
  waiting: readonly string[],
): MetroPlace {
  const status = findStatus(task);
  if (status === "completed") {
    return placeCompleted(task, strip, waiting);
  }
  if (FAILED_STATUSES.has(status)) {
    return { station: task.verify_started_at ? "checks" : "code", reach: "failed" };
  }
  return PLACES[status] as MetroPlace;
}

/** The review task among `reviews` a line failed at `station` failed by: its merge pass, or a lens. */
function findFailedReview(
  station: MetroStation,
  reviews: readonly TaskState[],
): TaskState | undefined {
  if (station === "merge") {
    return reviews.findLast((each) => each.origin === MERGE_PASS_ORIGIN);
  }
  return LENSES.map(({ role }) => reviews.findLast((each) => each.task.role === role)).find(
    (each) => each !== undefined && FAILED_STATUSES.has(findStatus(each)),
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

/** How many fixes: `1 fix`, `2 fixes`. */
function countFixes(count: number): string {
  return `${count} ${count === 1 ? "fix" : "fixes"}`;
}

/** The note under Merge pass of a reviewed task's `strip`: `2 findings → 2 fixes`; none for none. */
function wordMergeNote(strip: LensStrip | null): MetroNote | null {
  if (strip === null || strip.count === 0) {
    return null;
  }
  const text = `${countNoun(strip.count, "finding")} → ${countFixes(strip.fixes.length)}`;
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
  return row === undefined ? null : { from, row, column: COLUMNS[station], label };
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

/** The line of `task` at `row`, as the session's review `index` and the work `waiting` have it. */
function buildLine(
  task: TaskState,
  row: number,
  index: ReviewIndex,
  waiting: readonly string[],
  rows: ReadonlyMap<string, number>,
): MetroLine {
  const strip = buildIndexedStrip(task.id, index);
  const place = placeTask(task, strip, waiting);
  const lenses = wordLenses(strip);
  const mergeNote = wordMergeNote(strip);
  return {
    ...place,
    id: task.id,
    title: extractTitle(task.task.prompt),
    row,
    hue: pickRoleHue(task.id),
    column: COLUMNS[place.station],
    reason: placeReason(task, place, index, [lenses, mergeNote]),
    lenses,
    mergeNote,
    branch: findBranch(task, index, rows),
  };
}

/** The capacity chips of `tasks`, the session's: the checks busy or free, the reviews running. */
function buildChips(tasks: readonly TaskState[]): MetroChips {
  const reviews = filterTab(tasks, "reviews").filter((task) =>
    RUNNING_STATUSES.has(findStatus(task)),
  );
  const busy = tasks.some((task) => findStatus(task) === "verifying");
  return {
    checks: { text: busy ? CHECKS_BUSY : CHECKS_FREE, column: COLUMNS.checks },
    reviews: { text: `${countNoun(reviews.length, "review")} running`, column: COLUMNS.lenses },
  };
}

/**
 * The Metro map of `tasks`, the session's: a line per Work task `filter` keeps under `context`,
 * in task order, review tasks drawing none, each standing where it reached, a fix branching from
 * the line that filed it, and the capacity chips.
 */
export function buildMetro(
  tasks: readonly TaskState[],
  filter: FlowFilter,
  context: FlowContext,
): Metro {
  const shown = filterTab(filterFlowTasks(tasks, filter, context), "work");
  const index = buildReviewIndex(tasks);
  const rows = new Map(shown.map((task, row) => [task.id, row]));
  const lines = shown.map((task, row) => buildLine(task, row, index, context.waitingToMerge, rows));
  return {
    columns: METRO_STATIONS.length,
    rows: lines.length,
    lines,
    items: lines.map((line) => line.id),
    chips: buildChips(tasks),
  };
}

/** `label` cut to `chars` characters, the last an ellipsis, when it's longer. */
export function cutLabel(label: string, chars: number): string {
  return label.length <= chars ? label : `${label.slice(0, Math.max(0, chars - 1))}…`;
}
