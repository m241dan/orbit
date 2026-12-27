import type { FindingState, TaskState } from "../protocol";
import {
  buildLensStrip,
  FAIL_LOOK_STATUSES,
  groupByKey,
  isProver,
  LENSES,
  type LensStrip,
  listIds,
  MERGE_PASS_ORIGIN,
} from "./lensStrip";
import type { ShownStatus } from "./status";
import {
  ACTIVE_STATUSES,
  findRole,
  findStatus,
  fitFixIndents,
  type ListedRow,
  type TaskRow,
  tagLane,
} from "./tasks";
import { countNoun, shortenCommit } from "./wording";

const DEFAULT_REVIEW_ORIGIN = "review";

type ReviewGroupState = "running" | "failed" | "done" | "pending";

export interface ReviewGroup {
  readonly key: string;
  readonly origin: string;
  readonly reviewed: readonly string[];
  readonly commit: string | null;
  readonly tasks: readonly TaskState[];
  readonly rows: readonly TaskRow[];
  readonly count: number;
  readonly running: number;
  readonly state: ReviewGroupState;
  readonly strip: LensStrip | null;
}

const GROUP_STATUSES: Readonly<Record<ReviewGroupState, ShownStatus>> = {
  running: "running",
  failed: "failed",
  done: "completed",
  pending: "pending",
};

function findOrigin(task: TaskState): string {
  return task.origin ?? DEFAULT_REVIEW_ORIGIN;
}

function findGroupKey(task: TaskState): string {
  const reviewed = task.reviewed ?? [];
  return reviewed.length > 0 ? `reviewed:${reviewed.join(",")}` : `origin:${findOrigin(task)}`;
}

export function countReviewGroups(tasks: readonly TaskState[]): number {
  return new Set(tasks.map(findGroupKey)).size;
}

const MERGE_PASS_TITLE = "Merge pass";

const PROVER_TITLE = "prover";

const LENS_NAMES: ReadonlyMap<string, string> = new Map(
  LENSES.map(({ role, name }) => [role, name] as const),
);

function retitleReviewRow({ task, row, lane }: ListedRow): TaskRow {
  if (isMergePass(task)) {
    return { ...row, title: MERGE_PASS_TITLE };
  }
  if (isProver(task)) {
    return { ...row, title: PROVER_TITLE, tag: tagLane(lane) };
  }
  const lens = LENS_NAMES.get(findRole(task));
  return lens === undefined ? row : { ...row, title: lens, tag: tagLane(lane) };
}

function splitByKey(rows: readonly ListedRow[]): (readonly [string, ListedRow[]])[] {
  const groups = groupByKey(
    rows.map((row, index) => [findGroupKey(row.task), { row, index }] as const),
  );
  return [...groups]
    .map(([key, members]) => ({
      key,
      rows: members.map(({ row }) => row),
      last: members.reduce((last, { index }) => Math.max(last, index), 0),
    }))
    .toSorted((first, second) => second.last - first.last)
    .map(({ key, rows: listed }) => [key, listed] as const);
}

function findGroupState(rows: readonly TaskRow[]): ReviewGroupState {
  if (rows.some((row) => ACTIVE_STATUSES.has(row.status))) {
    return "running";
  }
  if (rows.some((row) => FAIL_LOOK_STATUSES.has(row.status))) {
    return "failed";
  }
  return rows.every((row) => row.status === "completed") ? "done" : "pending";
}

function findReviewedCommit(
  reviewed: readonly string[],
  tasksById: ReadonlyMap<string, TaskState>,
): string | null {
  const [only] = reviewed;
  if (only === undefined || reviewed.length > 1) {
    return null;
  }
  return tasksById.get(only)?.commit ?? null;
}

function buildGroup(
  key: string,
  listed: readonly ListedRow[],
  tasksById: ReadonlyMap<string, TaskState>,
): ReviewGroup {
  const fitted = fitFixIndents(listed);
  const members = fitted.map(({ task }) => task);
  const rows = fitted.map(retitleReviewRow);
  const [first] = members as [TaskState];
  const reviewed = first.reviewed ?? [];
  const [shown] = reviewed;
  return {
    key,
    origin: findOrigin(first),
    reviewed,
    commit: findReviewedCommit(reviewed, tasksById),
    tasks: members,
    rows,
    count: rows.length,
    running: rows.filter((row) => ACTIVE_STATUSES.has(row.status)).length,
    state: findGroupState(rows),
    strip: shown === undefined ? null : buildLensStrip(shown, members),
  };
}

/** The group whose newest task comes latest in `rows` comes first. */
export function listReviewGroups(
  rows: readonly ListedRow[],
  tasks: readonly TaskState[],
): ReviewGroup[] {
  const tasksById = new Map(tasks.map((task) => [task.id, task] as const));
  return splitByKey(rows).map(([key, members]) => buildGroup(key, members, tasksById));
}

type GroupDisclosure = "open" | "closed";

export interface GroupOpening {
  readonly chosen: GroupDisclosure | undefined;
  readonly marked: string | null;
}

/**
 * Opens the group only when the highlight moves onto one of its rows; no row marked, as while the
 * list is inactive, changes nothing, so the highlight coming back reopens nothing.
 */
export function followGroupMark(
  group: ReviewGroup,
  opening: GroupOpening,
  marked: string | null,
): GroupOpening {
  if (marked === null || marked === opening.marked) {
    return opening;
  }
  const entered = group.rows.some((row) => row.id === marked);
  return { chosen: entered ? "open" : opening.chosen, marked };
}

export function toggleGroupDisclosure(opening: GroupOpening): GroupOpening {
  const disclosure = findGroupDisclosure(opening);
  return { ...opening, chosen: disclosure === "open" ? "closed" : "open" };
}

export function findGroupDisclosure(opening: GroupOpening): GroupDisclosure {
  return opening.chosen ?? "closed";
}

export function wordGroupDisclosure(group: ReviewGroup): string {
  return countNoun(group.count, "review task");
}

interface ReviewGroupHead {
  readonly title: string;
  readonly commit: string;
  readonly state: string;
}

function wordGroupState(group: ReviewGroup): string {
  switch (group.state) {
    case "running":
      return `${group.running} of ${group.count} running`;
    case "failed":
      return "failed";
    case "done":
      return "done";
    case "pending":
      return "waiting";
  }
}

function isMergePass(task: TaskState): boolean {
  return task.origin === MERGE_PASS_ORIGIN;
}

const PROVERS_RUNNING = "provers running";

function isClean(task: TaskState): boolean {
  return findStatus(task) === "completed" && (task.findings ?? []).length === 0;
}

function wordMergePass(task: TaskState | undefined): string | null {
  const status = task === undefined ? null : findStatus(task);
  if (status !== null && ACTIVE_STATUSES.has(status)) {
    return "merge pass running";
  }
  return status === "completed" ? "merge pass done" : null;
}

function isActive(task: TaskState): boolean {
  return ACTIVE_STATUSES.has(findStatus(task));
}

function wordReviewedState(group: ReviewGroup): string {
  const lenses = group.tasks.filter((task) => !isMergePass(task) && !isProver(task));
  const running = lenses.filter(isActive).length;
  if (running > 0) {
    return `${running} of ${lenses.length} running`;
  }
  if (group.tasks.some((task) => isProver(task) && isActive(task))) {
    return PROVERS_RUNNING;
  }
  const merge = group.tasks.findLast(isMergePass);
  const mergeWords = wordMergePass(merge);
  if (mergeWords !== null) {
    return mergeWords;
  }
  return merge === undefined && lenses.every(isClean)
    ? "clean · no merge pass"
    : wordGroupState(group);
}

function wordOrigin(origin: string): string {
  const words = origin.replaceAll("-", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function wordReviewGroup(group: ReviewGroup): ReviewGroupHead {
  if (group.reviewed.length === 0) {
    return { title: wordOrigin(group.origin), commit: "", state: wordGroupState(group) };
  }
  return {
    title: `Review of ${listIds(group.reviewed)}`,
    commit: group.commit === null ? "" : shortenCommit(group.commit),
    state: wordReviewedState(group),
  };
}

export function findGroupStatus(group: ReviewGroup): ShownStatus {
  return GROUP_STATUSES[group.state];
}

export interface GroupFinding {
  readonly id: string;
  readonly title: string;
  readonly blocking: boolean;
  readonly lens: string;
  readonly outcome: string;
  readonly proof: string;
}

function wordWithReason(outcome: string, finding: FindingState): string {
  return finding.reason ? `${outcome}: ${finding.reason}` : outcome;
}

const OUTCOME_WORDS: ReadonlyMap<string, (finding: FindingState) => string> = new Map([
  ["filed", (finding: FindingState) => `filed as #${finding.task}`],
  ["merged", (finding: FindingState) => `merged into #${finding.task}`],
  ["dismissed", (finding: FindingState) => wordWithReason("dismissed", finding)],
  ["given_up", () => "given up"],
  ["verified", (finding: FindingState) => wordWithReason("verified", finding)],
  ["reopened", (finding: FindingState) => wordWithReason("reopened", finding)],
]);

function wordOutcome(finding: FindingState): string {
  const outcome = finding.outcome ?? "undecided";
  return OUTCOME_WORDS.get(outcome)?.(finding) ?? outcome;
}

const PROOF_WORDS: ReadonlyMap<string, string> = new Map([
  ["proven", "proven"],
  ["unproven", "unproven"],
  ["pending", "proving"],
  ["not_applicable", "not proved"],
]);

function wordProof(finding: FindingState): string {
  const proof = finding.proof ?? "";
  return PROOF_WORDS.get(proof) ?? proof;
}

function showFinding(finding: FindingState): GroupFinding {
  return {
    id: finding.id,
    title: finding.title,
    blocking: finding.blocking === true,
    lens: finding.lens.replace(/-reviewer$/, ""),
    outcome: wordOutcome(finding),
    proof: wordProof(finding),
  };
}

export function listGroupFindings(group: ReviewGroup): GroupFinding[] {
  return group.tasks
    .flatMap((task) => task.findings ?? [])
    .toSorted((first, second) => first.id.localeCompare(second.id, "en", { numeric: true }))
    .map(showFinding);
}

export function wordFindingMeta(finding: GroupFinding): string {
  const words = [finding.lens, finding.outcome, ...(finding.proof === "" ? [] : [finding.proof])];
  return words.join(" · ");
}
