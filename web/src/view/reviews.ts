/**
 * The Reviews tab's groups: its rows by the tasks their review tasks reviewed, or by their origin
 * when they name none, how far each group has got, the words its head shows, and its findings.
 */

import type { FindingState, TaskState } from "../protocol";
import {
  buildLensStrip,
  FAILED_STATUSES,
  groupByKey,
  LENSES,
  type LensStrip,
  listIds,
  MERGE_PASS_ORIGIN,
} from "./lensStrip";
import type { ShownStatus } from "./status";
import {
  findRole,
  findStatus,
  fitFixIndents,
  type ListedRow,
  RUNNING_STATUSES,
  type TaskRow,
} from "./tasks";
import { countNoun } from "./wording";

/** The origin a review task that names none groups under. */
export const DEFAULT_REVIEW_ORIGIN = "review";

/** How far a group has got: some running, some failed, all done, or waiting. */
export type ReviewGroupState = "running" | "failed" | "done" | "pending";

/**
 * A group of the Reviews tab: its `key`, unique among the groups, its first task's `origin`, the
 * ids of the tasks it `reviewed`, empty for a group by origin, the `commit` of the task it
 * reviewed when it reviewed one task that landed, its `tasks` and their `rows` in the list's
 * order, how many there are, its `count`, how many of them run, `running`, how far it has got, its
 * `state`, and the lens `strip` of its first reviewed task, none for a group by origin.
 */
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

/** The status each group state's icon shows. */
const GROUP_STATUSES: Readonly<Record<ReviewGroupState, ShownStatus>> = {
  running: "running",
  failed: "failed",
  done: "completed",
  pending: "pending",
};

/** The origin `task` groups under: its own, else the default. */
function findOrigin(task: TaskState): string {
  return task.origin ?? DEFAULT_REVIEW_ORIGIN;
}

/** The key of the group `task` joins: the tasks it reviewed, else its origin. */
function findGroupKey(task: TaskState): string {
  const reviewed = task.reviewed ?? [];
  return reviewed.length > 0 ? `reviewed:${reviewed.join(",")}` : `origin:${findOrigin(task)}`;
}

/** How many groups the Reviews tab's `tasks` make, by the tasks they reviewed or their origin. */
export function countReviewGroups(tasks: readonly TaskState[]): number {
  return new Set(tasks.map(findGroupKey)).size;
}

/** The title a merge pass's row takes. */
const MERGE_PASS_TITLE = "Merge pass";

/** Each lens's name by its review task's role. */
const LENS_NAMES: ReadonlyMap<string, string> = new Map(
  LENSES.map(({ role, name }) => [role, name] as const),
);

/**
 * `row` of `task` as the Reviews tab shows it: a lens task titled by its lens, `Bugs`, its tag
 * left with its lane alone, as the title names its role; a merge pass titled `Merge pass`; any
 * other as it is.
 */
function retitleReviewRow(task: TaskState, row: TaskRow): TaskRow {
  if (isMergePass(task)) {
    return { ...row, title: MERGE_PASS_TITLE };
  }
  const role = findRole(task);
  const lens = LENS_NAMES.get(role);
  return lens === undefined
    ? row
    : { ...row, title: lens, tag: row.tag.slice(role.length).replace(/^ · /, "") };
}

/**
 * The group keys of the tasks of `rows`, each with those of `rows` of it, in their order; the key
 * whose newest task comes latest in `rows` first.
 */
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

/** How far a group of `rows` has got. */
function findGroupState(rows: readonly TaskRow[]): ReviewGroupState {
  if (rows.some((row) => RUNNING_STATUSES.has(row.status))) {
    return "running";
  }
  if (rows.some((row) => FAILED_STATUSES.has(row.status))) {
    return "failed";
  }
  return rows.every((row) => row.status === "completed") ? "done" : "pending";
}

/**
 * The commit of the one task `reviewed` names, found in `tasksById`; none for several, or none
 * landed.
 */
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

/**
 * The group `key` of `listed`, a fix indented only under a task among them, its commit found in
 * `tasksById`, the session's tasks by id.
 */
function buildGroup(
  key: string,
  listed: readonly ListedRow[],
  tasksById: ReadonlyMap<string, TaskState>,
): ReviewGroup {
  const fitted = fitFixIndents(listed);
  const members = fitted.map(({ task }) => task);
  const rows = fitted.map(({ task, row }) => retitleReviewRow(task, row));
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
    running: rows.filter((row) => RUNNING_STATUSES.has(row.status)).length,
    state: findGroupState(rows),
    strip: shown === undefined ? null : buildLensStrip(shown, members),
  };
}

/**
 * The groups of the Reviews tab's `rows`: those whose task names the tasks it `reviewed` by that
 * list, a merge pass with its review, and the rest by their task's origin, a task naming none
 * grouping as `review`; each group's rows in their order, the commit of the task it reviewed found
 * among `tasks`, the session's; the group whose newest task comes latest in the list first.
 */
export function listReviewGroups(
  rows: readonly ListedRow[],
  tasks: readonly TaskState[],
): ReviewGroup[] {
  const tasksById = new Map(tasks.map((task) => [task.id, task] as const));
  return splitByKey(rows).map(([key, members]) => buildGroup(key, members, tasksById));
}

/** Whether a group's review task rows show under its disclosure, `open`, or not, `closed`. */
export type GroupDisclosure = "open" | "closed";

/**
 * How a group's disclosure was last set: as the user `chosen`, by a click on it or by the
 * highlight entering the group, if either did, and the row `marked` as highlighted when it was.
 */
export interface GroupOpening {
  readonly chosen: GroupDisclosure | undefined;
  readonly marked: string | null;
}

/**
 * The opening of `group` once the highlight is on the row `marked`, from `opening`: open when the
 * highlight moved onto one of its rows, so `j`/`k` open the group they enter and reach each row of
 * one closed with the highlight in it; else as it was. No row marked, as while the list is
 * inactive, leaves it as it was, so the highlight coming back to the row it left reopens nothing.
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

/** The opening of `group` once a click on its disclosure toggles it, from `opening`. */
export function toggleGroupDisclosure(group: ReviewGroup, opening: GroupOpening): GroupOpening {
  const disclosure = findGroupDisclosure(group, opening);
  return { ...opening, chosen: disclosure === "open" ? "closed" : "open" };
}

/** Whether `group`'s rows show: as `opening` last set it, if anything did; else closed. */
export function findGroupDisclosure(_group: ReviewGroup, opening: GroupOpening): GroupDisclosure {
  return opening.chosen ?? "closed";
}

/** The words of `group`'s disclosure: `6 review tasks`, `1 review task`. */
export function wordGroupDisclosure(group: ReviewGroup): string {
  return countNoun(group.count, "review task");
}

/**
 * The head of `group`: its `title`, `Review of #7` or its origin in words, `Fit review`, the
 * short `commit` of the task it reviewed, if any, else empty, and its `state` muted beside it.
 */
export interface ReviewGroupHead {
  readonly title: string;
  readonly commit: string;
  readonly state: string;
}

/** The words of how far `group` has got: `2 of 6 running`, `done`, `failed` or `waiting`. */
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

/** Whether `task` is a merge pass. */
function isMergePass(task: TaskState): boolean {
  return task.origin === MERGE_PASS_ORIGIN;
}

/** Whether the lens task `task` completed and reported no finding. */
function isClean(task: TaskState): boolean {
  return findStatus(task) === "completed" && (task.findings ?? []).length === 0;
}

/** The words of how far the merge pass `task` has got, if it runs or is done; else none. */
function wordMergePass(task: TaskState | undefined): string | null {
  const status = task === undefined ? null : findStatus(task);
  if (status !== null && RUNNING_STATUSES.has(status)) {
    return "merge pass running";
  }
  return status === "completed" ? "merge pass done" : null;
}

/**
 * The words of how far the reviewed `group` has got: its lenses running, `2 of 6 running`; its
 * merge pass running or done; `clean · no merge pass`; else as a group by origin words it.
 */
function wordReviewedState(group: ReviewGroup): string {
  const lenses = group.tasks.filter((task) => !isMergePass(task));
  const running = lenses.filter((task) => RUNNING_STATUSES.has(findStatus(task))).length;
  if (running > 0) {
    return `${running} of ${lenses.length} running`;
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

/** `origin` in words: `super-fix-review` as `Super fix review`. */
function wordOrigin(origin: string): string {
  const words = origin.replaceAll("-", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/**
 * The head of `group`: `Review of #7` with `8e41c2a`, the commit it reviewed, and `merge pass
 * done`, for a reviewed group; `super-fix-review` as `Super fix review`, and `2 of 6 running`,
 * for a group by origin.
 */
export function wordReviewGroup(group: ReviewGroup): ReviewGroupHead {
  if (group.reviewed.length === 0) {
    return { title: wordOrigin(group.origin), commit: "", state: wordGroupState(group) };
  }
  return {
    title: `Review of ${listIds(group.reviewed)}`,
    commit: group.commit?.slice(0, 7) ?? "",
    state: wordReviewedState(group),
  };
}

/** The status `group`'s icon shows, as far as it has got. */
export function findGroupStatus(group: ReviewGroup): ShownStatus {
  return GROUP_STATUSES[group.state];
}

/**
 * A finding of a group as its card shows it: its `id`, `F1`, its `title`, whether it's
 * `blocking`, its `lens` in words, `security`, and its `outcome` in words, `filed as #14`.
 */
export interface GroupFinding {
  readonly id: string;
  readonly title: string;
  readonly blocking: boolean;
  readonly lens: string;
  readonly outcome: string;
}

/** The words of each outcome a finding words other than by its own name. */
const OUTCOME_WORDS: ReadonlyMap<string, (finding: FindingState) => string> = new Map([
  ["filed", (finding: FindingState) => `filed as #${finding.task}`],
  ["merged", (finding: FindingState) => `merged into #${finding.task}`],
  [
    "dismissed",
    (finding: FindingState) => (finding.reason ? `dismissed: ${finding.reason}` : "dismissed"),
  ],
  ["given_up", () => "given up"],
]);

/** The outcome of `finding` in words: `filed as #14`, `dismissed: <reason>`, else its name. */
function wordOutcome(finding: FindingState): string {
  const outcome = finding.outcome ?? "undecided";
  return OUTCOME_WORDS.get(outcome)?.(finding) ?? outcome;
}

/** `finding` as a group's card shows it, its lens `security-reviewer` as `security`. */
function showFinding(finding: FindingState): GroupFinding {
  return {
    id: finding.id,
    title: finding.title,
    blocking: finding.blocking === true,
    lens: finding.lens.replace(/-reviewer$/, ""),
    outcome: wordOutcome(finding),
  };
}

/** Every finding the review tasks of `group` reported, by id, `F2` before `F10`. */
export function listGroupFindings(group: ReviewGroup): GroupFinding[] {
  return group.tasks
    .flatMap((task) => task.findings ?? [])
    .toSorted((first, second) => first.id.localeCompare(second.id, "en", { numeric: true }))
    .map(showFinding);
}
