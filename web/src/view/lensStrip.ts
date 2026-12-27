import type { FindingState, TaskState } from "../protocol";
import { countNoun } from "./wording";

export type LensLook = "ok" | "find" | "block" | "run" | "wait" | "fail";

export interface LensSquare {
  readonly letter: string;
  readonly look: LensLook;
  readonly label: string;
}

export interface LensStrip {
  readonly squares: readonly LensSquare[];
  readonly provers: LensSquare | null;
  readonly merge: LensSquare | null;
  readonly count: number;
  readonly fixes: readonly string[];
  readonly blocking: boolean;
}

export interface FiledFrom {
  readonly reviewed: readonly string[];
  readonly blocking: boolean;
}

export const LENSES: readonly {
  readonly role: string;
  readonly letter: string;
  readonly name: string;
}[] = [
  { role: "fit-reviewer", letter: "F", name: "Fit" },
  { role: "bugs-reviewer", letter: "B", name: "Bugs" },
  { role: "tests-reviewer", letter: "T", name: "Tests" },
  { role: "logic-reviewer", letter: "L", name: "Logic" },
  { role: "security-reviewer", letter: "S", name: "Security" },
  { role: "performance-reviewer", letter: "P", name: "Performance" },
];

export const MERGE_PASS_ORIGIN = "merge-pass";

export const PROVE_ORIGIN = "prove";

const PROVEN = "proven";
const UNPROVEN = "unproven";

const UNDECIDED = "undecided";
const DISMISSED = "dismissed";
const VERIFIED = "verified";
const NON_BLOCKING_OUTCOMES: ReadonlySet<string> = new Set([UNDECIDED, DISMISSED, VERIFIED]);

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

export const FAIL_LOOK_STATUSES: ReadonlySet<NonNullable<TaskState["status"]>> = new Set(
  Object.entries(STATUS_LOOKS)
    .filter(([, look]) => look === "fail")
    .map(([status]) => status as NonNullable<TaskState["status"]>),
);

const LENS_WORDS: Readonly<Record<LensLook, string>> = {
  ok: "clean",
  find: "findings",
  block: "blocking",
  run: "running",
  wait: "waiting",
  fail: "failed",
};

const MERGE_WORDS: Readonly<Record<LensLook, string>> = { ...LENS_WORDS, ok: "done" };

function listFindings(task: TaskState): readonly FindingState[] {
  return task.findings ?? [];
}

function listOnce(items: readonly string[]): string[] {
  return [...new Set(items)];
}

function isBlocking(finding: FindingState): boolean {
  const outcome = finding.outcome ?? UNDECIDED;
  return finding.blocking === true && !NON_BLOCKING_OUTCOMES.has(outcome);
}

function lookFindings(findings: readonly FindingState[]): LensLook {
  const kept = findings.filter((finding) => finding.outcome !== DISMISSED);
  if (kept.some(isBlocking)) {
    return "block";
  }
  return kept.length > 0 ? "find" : "ok";
}

function lookLens(task: TaskState): LensLook {
  const look = STATUS_LOOKS[task.status ?? "pending"];
  return look === "done" ? lookFindings(listFindings(task)) : look;
}

function lookMerge(task: TaskState): LensLook {
  const look = STATUS_LOOKS[task.status ?? "pending"];
  return look === "done" ? "ok" : look;
}

export function isProver(task: TaskState): boolean {
  return task.origin === PROVE_ORIGIN;
}

function countProofs(findings: readonly FindingState[], proof: string): string[] {
  const count = findings.filter((finding) => finding.proof === proof).length;
  return count === 0 ? [] : [`${count} ${proof}`];
}

function wordLens(name: string, look: LensLook, findings: readonly FindingState[]): string {
  const words = [
    LENS_WORDS[look],
    ...countProofs(findings, PROVEN),
    ...countProofs(findings, UNPROVEN),
  ];
  return `${name}: ${words.join(", ")}`;
}

function buildSquares(reviews: readonly TaskState[]): LensSquare[] {
  return LENSES.flatMap(({ role, letter, name }) => {
    const task = reviews.findLast((each) => each.task.role === role);
    if (task === undefined) {
      return [];
    }
    const look = lookLens(task);
    return [{ letter, look, label: wordLens(name, look, listFindings(task)) }];
  });
}

function findEndedLast(tasks: readonly TaskState[]): TaskState {
  return tasks.reduce((last, task) =>
    (task.ended_at ?? "") >= (last.ended_at ?? "") ? task : last,
  );
}

function lookProvers(provers: readonly TaskState[]): LensLook {
  const looks = provers.map(lookMerge);
  if (looks.includes("run")) {
    return "run";
  }
  if (looks.includes("wait")) {
    return "wait";
  }
  return lookMerge(findEndedLast(provers));
}

function buildProvers(reviews: readonly TaskState[]): LensSquare | null {
  const provers = reviews.filter(isProver);
  if (provers.length === 0) {
    return null;
  }
  const look = lookProvers(provers);
  return { letter: "P", look, label: `Provers: ${MERGE_WORDS[look]}` };
}

function buildMerge(reviews: readonly TaskState[]): LensSquare | null {
  const task = reviews.findLast((each) => each.origin === MERGE_PASS_ORIGIN);
  if (task === undefined) {
    return null;
  }
  const look = lookMerge(task);
  return { letter: "M", look, label: `Merge pass: ${MERGE_WORDS[look]}` };
}

interface FiledFinding {
  readonly finding: FindingState;
  readonly reviewed: readonly string[];
}

export interface ReviewIndex {
  readonly reviews: ReadonlyMap<string, readonly TaskState[]>;
  readonly filed: ReadonlyMap<string, readonly FiledFinding[]>;
}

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

function listFiled(task: TaskState): (readonly [string, FiledFinding])[] {
  const reviewed = task.reviewed ?? [];
  return listFindings(task).flatMap((finding) =>
    finding.task ? [[finding.task, { finding, reviewed }] as const] : [],
  );
}

export function buildReviewIndex(tasks: readonly TaskState[]): ReviewIndex {
  return {
    reviews: groupByKey(
      tasks.flatMap((task) => listOnce(task.reviewed ?? []).map((id) => [id, task] as const)),
    ),
    filed: groupByKey(tasks.flatMap(listFiled)),
  };
}

export function buildIndexedStrip(taskId: string, index: ReviewIndex): LensStrip | null {
  const reviews = index.reviews.get(taskId) ?? [];
  if (reviews.length === 0) {
    return null;
  }
  const findings = reviews.flatMap(listFindings);
  const squares = buildSquares(reviews);
  return {
    squares,
    provers: buildProvers(reviews),
    merge: buildMerge(reviews),
    count: findings.length,
    fixes: listOnce(findings.flatMap((finding) => (finding.task ? [finding.task] : []))),
    blocking: squares.some((square) => square.look === "block"),
  };
}

export function buildLensStrip(taskId: string, tasks: readonly TaskState[]): LensStrip | null {
  return buildIndexedStrip(taskId, buildReviewIndex(tasks));
}

/** None also when the findings' reviews name no task they reviewed, as older ones don't. */
export function findIndexedFiledFrom(taskId: string, index: ReviewIndex): FiledFrom | null {
  const filed = index.filed.get(taskId) ?? [];
  const reviewed = listOnce(filed.flatMap((each) => each.reviewed));
  if (reviewed.length === 0) {
    return null;
  }
  return { reviewed, blocking: filed.some(({ finding }) => finding.blocking === true) };
}

export function listIds(ids: readonly string[]): string {
  return ids.map((id) => `#${id}`).join(", ");
}

export function wordFindingCount(count: number): string {
  return count === 0 ? "" : countNoun(count, "finding");
}

export function wordFixes(fixes: readonly string[]): string {
  return fixes.length === 0 ? "" : `→ fixes ${listIds(fixes)}`;
}

export function wordReviewedFrom(reviewed: readonly string[]): string {
  return `from review of ${listIds(reviewed)}`;
}

function isSameSquare(first: LensSquare | null, second: LensSquare | null): boolean {
  return first?.label === second?.label && first?.look === second?.look;
}

function isSameSquares(first: readonly LensSquare[], second: readonly LensSquare[]): boolean {
  return (
    first.length === second.length &&
    first.every((square, index) => isSameSquare(square, second[index] as LensSquare))
  );
}

function isSameSteps(first: LensStrip, second: LensStrip): boolean {
  return isSameSquare(first.provers, second.provers) && isSameSquare(first.merge, second.merge);
}

export function isSameStrip(first: LensStrip | null, second: LensStrip | null): boolean {
  if (first === null || second === null) {
    return first === second;
  }
  return (
    isSameSquares(first.squares, second.squares) &&
    isSameSteps(first, second) &&
    first.count === second.count &&
    first.fixes.join(",") === second.fixes.join(",")
  );
}
