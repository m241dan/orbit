/**
 * The lens strip under a reviewed task's row on Work: a square per lens whose review task reviewed
 * it, then the merge pass's, the findings its review reported and the tasks filed for them; and
 * where a task filed for a finding came from.
 */

import type { FindingState, TaskState } from "../protocol";
import { countNoun } from "./workspaces";

/**
 * How a square looks: clean, finding or blocking once its review task completed, running, waiting,
 * or failed, outlined in the error colour.
 */
export type LensLook = "ok" | "find" | "block" | "run" | "wait" | "fail";

/** A square of the strip: its `letter`, how it `look`s, and its `label`, `Security: blocking`. */
export interface LensSquare {
  readonly letter: string;
  readonly look: LensLook;
  readonly label: string;
}

/**
 * A reviewed task's strip: its lens `squares` in order, the merge pass's square, `merge`, if
 * there's one, the `count` of findings its review reported, dismissed ones included, the ids of
 * the tasks filed for them, `fixes`, each once in order, and whether a square is `blocking`.
 */
export interface LensStrip {
  readonly squares: readonly LensSquare[];
  readonly merge: LensSquare | null;
  readonly count: number;
  readonly fixes: readonly string[];
  readonly blocking: boolean;
}

/**
 * Where a task filed for findings came from: the tasks whose review reported them, `reviewed`,
 * each once in order, and whether one of its findings is `blocking`.
 */
export interface FiledFrom {
  readonly reviewed: readonly string[];
  readonly blocking: boolean;
}

/** Each lens in the strip's order: its review task's role, its letter and its name. */
const LENSES: readonly { readonly role: string; readonly letter: string; readonly name: string }[] =
  [
    { role: "fit-reviewer", letter: "F", name: "Fit" },
    { role: "bugs-reviewer", letter: "B", name: "Bugs" },
    { role: "tests-reviewer", letter: "T", name: "Tests" },
    { role: "logic-reviewer", letter: "L", name: "Logic" },
    { role: "security-reviewer", letter: "S", name: "Security" },
    { role: "performance-reviewer", letter: "P", name: "Performance" },
  ];

/** The origin of a merge pass's task. */
export const MERGE_PASS_ORIGIN = "merge-pass";

/** The outcomes of a finding the strip sets apart: not yet decided, and dismissed. */
const UNDECIDED = "undecided";
const DISMISSED = "dismissed";

/** How a square looks while its task stands at each status; `done` once it completed. */
const STATUS_LOOKS: Readonly<Record<NonNullable<TaskState["status"]>, LensLook | "done">> = {
  draft: "wait",
  pending: "wait",
  running: "run",
  verifying: "run",
  completed: "done",
  unverified: "fail",
  gave_up: "fail",
  cancelled: "fail",
  error: "fail",
};

/** The statuses at which a task failed: those its square draws as failed. */
export const FAILED_STATUSES: ReadonlySet<NonNullable<TaskState["status"]>> = new Set(
  Object.entries(STATUS_LOOKS)
    .filter(([, look]) => look === "fail")
    .map(([status]) => status as NonNullable<TaskState["status"]>),
);

/** How a lens square looks, in words. */
const LENS_WORDS: Readonly<Record<LensLook, string>> = {
  ok: "clean",
  find: "findings",
  block: "blocking",
  run: "running",
  wait: "waiting",
  fail: "failed",
};

/** How the merge pass's square looks, in words. */
const MERGE_WORDS: Readonly<Record<LensLook, string>> = { ...LENS_WORDS, ok: "done" };

/** The findings `task` reported. */
function listFindings(task: TaskState): readonly FindingState[] {
  return task.findings ?? [];
}

/** `items`, each once, where it's first named. */
function listOnce(items: readonly string[]): string[] {
  return [...new Set(items)];
}

/** Whether `finding` blocks: it's blocking, and its outcome is neither undecided nor dismissed. */
function isBlocking(finding: FindingState): boolean {
  const outcome = finding.outcome ?? UNDECIDED;
  return finding.blocking === true && outcome !== UNDECIDED && outcome !== DISMISSED;
}

/** How a completed lens task that reported `findings` looks: blocking, finding, else clean. */
function lookFindings(findings: readonly FindingState[]): LensLook {
  const kept = findings.filter((finding) => finding.outcome !== DISMISSED);
  if (kept.some(isBlocking)) {
    return "block";
  }
  return kept.length > 0 ? "find" : "ok";
}

/** How the square of the lens `task` looks, by its status and, once completed, its findings. */
function lookLens(task: TaskState): LensLook {
  const look = STATUS_LOOKS[task.status ?? "pending"];
  return look === "done" ? lookFindings(listFindings(task)) : look;
}

/** How the merge pass `task`'s square looks, by its status alone. */
function lookMerge(task: TaskState): LensLook {
  const look = STATUS_LOOKS[task.status ?? "pending"];
  return look === "done" ? "ok" : look;
}

/** The lens squares of `reviews`, the review tasks of one task, a lens's latest task its own. */
function buildSquares(reviews: readonly TaskState[]): LensSquare[] {
  return LENSES.flatMap(({ role, letter, name }) => {
    const task = reviews.findLast((each) => each.task.role === role);
    if (task === undefined) {
      return [];
    }
    const look = lookLens(task);
    return [{ letter, look, label: `${name}: ${LENS_WORDS[look]}` }];
  });
}

/** The merge pass's square among `reviews`, its latest; none when there's no merge pass. */
function buildMerge(reviews: readonly TaskState[]): LensSquare | null {
  const task = reviews.findLast((each) => each.origin === MERGE_PASS_ORIGIN);
  if (task === undefined) {
    return null;
  }
  const look = lookMerge(task);
  return { letter: "M", look, label: `Merge pass: ${MERGE_WORDS[look]}` };
}

/** A finding filed as a task, or merged into it, with the `reviewed` of the review reporting it. */
export interface FiledFinding {
  readonly finding: FindingState;
  readonly reviewed: readonly string[];
}

/**
 * The session's review tasks by key: each reviewed task's review tasks, `reviews`, in session
 * order, and each filed task's findings, `filed`, those filed as it or merged into it.
 */
export interface ReviewIndex {
  readonly reviews: ReadonlyMap<string, readonly TaskState[]>;
  readonly filed: ReadonlyMap<string, readonly FiledFinding[]>;
}

/** The values of `pairs` grouped by their key, each group in the pairs' order. */
export function groupByKey<T>(pairs: readonly (readonly [string, T])[]): ReadonlyMap<string, T[]> {
  const groups = new Map<string, T[]>();
  for (const [key, value] of pairs) {
    const group = groups.get(key);
    if (group === undefined) {
      groups.set(key, [value]);
    } else {
      group.push(value);
    }
  }
  return groups;
}

/** The findings of `task` filed as a task or merged into one, each keyed by that task's id. */
function listFiled(task: TaskState): (readonly [string, FiledFinding])[] {
  const reviewed = task.reviewed ?? [];
  return listFindings(task).flatMap((finding) =>
    finding.task ? [[finding.task, { finding, reviewed }] as const] : [],
  );
}

/** The index of `tasks`, the session's, built in one pass over its tasks and their findings. */
export function buildReviewIndex(tasks: readonly TaskState[]): ReviewIndex {
  return {
    reviews: groupByKey(
      tasks.flatMap((task) => listOnce(task.reviewed ?? []).map((id) => [id, task] as const)),
    ),
    filed: groupByKey(tasks.flatMap(listFiled)),
  };
}

/**
 * The strip of the task `taskId` from the review tasks of `index` that reviewed it; none when no
 * review task reviewed it.
 */
export function buildIndexedStrip(taskId: string, index: ReviewIndex): LensStrip | null {
  const reviews = index.reviews.get(taskId) ?? [];
  if (reviews.length === 0) {
    return null;
  }
  const findings = reviews.flatMap(listFindings);
  const squares = buildSquares(reviews);
  return {
    squares,
    merge: buildMerge(reviews),
    count: findings.length,
    fixes: listOnce(findings.flatMap((finding) => (finding.task ? [finding.task] : []))),
    blocking: squares.some((square) => square.look === "block"),
  };
}

/**
 * The strip of the task `taskId` from the review tasks of `tasks` whose `reviewed` holds it; none
 * when no review task reviewed it.
 */
export function buildLensStrip(taskId: string, tasks: readonly TaskState[]): LensStrip | null {
  return buildIndexedStrip(taskId, buildReviewIndex(tasks));
}

/**
 * Where the task `taskId` came from in `index`, if a finding was filed as it, or merged into it:
 * the tasks the review tasks reporting those findings reviewed; none when no finding was, or the
 * review tasks reporting them name no task they reviewed, as older ones don't.
 */
export function findIndexedFiledFrom(taskId: string, index: ReviewIndex): FiledFrom | null {
  const filed = index.filed.get(taskId) ?? [];
  const reviewed = listOnce(filed.flatMap((each) => each.reviewed));
  if (reviewed.length === 0) {
    return null;
  }
  return { reviewed, blocking: filed.some(({ finding }) => finding.blocking === true) };
}

/** Where the task `taskId` came from among `tasks`, as `findIndexedFiledFrom` has it. */
export function findFiledFrom(taskId: string, tasks: readonly TaskState[]): FiledFrom | null {
  return findIndexedFiledFrom(taskId, buildReviewIndex(tasks));
}

/** Task `ids` as the strip and rows name them: `#14, #15`. */
export function listIds(ids: readonly string[]): string {
  return ids.map((id) => `#${id}`).join(", ");
}

/** The strip's count of findings: `3 findings`, `1 finding`, and nothing for none. */
export function wordFindingCount(count: number): string {
  return count === 0 ? "" : countNoun(count, "finding");
}

/** The tasks filed for a strip's findings: `→ fixes #14, #15`, and nothing for none. */
export function wordFixes(fixes: readonly string[]): string {
  return fixes.length === 0 ? "" : `→ fixes ${listIds(fixes)}`;
}

/** Where a filed fix came from, the review of the tasks `reviewed`: `from review of #7`. */
export function wordReviewedFrom(reviewed: readonly string[]): string {
  return `from review of ${listIds(reviewed)}`;
}

/** Whether squares `first` and `second` look the same, either none. */
function isSameSquare(first: LensSquare | null, second: LensSquare | null): boolean {
  return first?.label === second?.label && first?.look === second?.look;
}

/** Whether the squares `first` and `second` look the same, one by one. */
function isSameSquares(first: readonly LensSquare[], second: readonly LensSquare[]): boolean {
  return (
    first.length === second.length &&
    first.every((square, index) => isSameSquare(square, second[index] as LensSquare))
  );
}

/** Whether strips `first` and `second` draw the same, both being none included. */
export function isSameStrip(first: LensStrip | null, second: LensStrip | null): boolean {
  if (first === null || second === null) {
    return first === second;
  }
  return (
    isSameSquares(first.squares, second.squares) &&
    isSameSquare(first.merge, second.merge) &&
    first.count === second.count &&
    first.fixes.join(",") === second.fixes.join(",")
  );
}
