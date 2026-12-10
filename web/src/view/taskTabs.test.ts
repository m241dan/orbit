/** The task list's tabs: which rows Work and Reviews show, and which indent as fixes. */

import type { TaskState } from "../protocol";
import type { ListedRow, TaskStatus } from "./tasks";
import {
  countPipeline,
  countTabTasks,
  describeTab,
  filterTab,
  findTaskTab,
  listGroupedReviews,
  listReviewRows,
  listRows,
  listWorkRows,
  orderTabTasks,
  type TaskTab,
} from "./taskTabs";

const CONTEXT = { agents: [], waits: [], waitingToMerge: [], mappedSkills: [], tasks: [] };

/** Task `id`, queued as `queued`, if said, fixing the task `fixes`, if any. */
function task(id: string, queued?: "task" | "review", fixes?: string): TaskState {
  return {
    id,
    task: { prompt: `Task ${id}` },
    ...(queued === undefined ? {} : { queued_as: queued }),
    ...(fixes === undefined ? {} : { fixes }),
  };
}

/** The rows of `tasks`, each with its task. */
function rows(...tasks: TaskState[]): ListedRow[] {
  return listRows(tasks, CONTEXT);
}

/** Each of `shown` rows' id, after `> ` if it indents as a fix. */
function listOutline(shown: readonly { readonly id: string; readonly fix: boolean }[]): string[] {
  return shown.map((row) => (row.fix ? `> ${row.id}` : row.id));
}

test.each<[string, TaskState[], string[], string[]]>([
  [
    "a coder task, a review task and one with no queued_as split as Work, Reviews, Work",
    [task("1", "task"), task("2", "review"), task("3")],
    ["1", "3"],
    ["2"],
  ],
  [
    "a fix of a Work task indents under it in Work",
    [task("1", "task"), task("2", "task", "1")],
    ["1", "> 2"],
    [],
  ],
  [
    "a review's fix queued as a review indents under it in Reviews",
    [task("1", "review"), task("2", "review", "1")],
    [],
    ["1", "> 2"],
  ],
  [
    "a Work fix whose fixed task is a review shows at Work's top level",
    [task("1", "review"), task("2", "task", "1")],
    ["2"],
    ["1"],
  ],
])("%s", (_, tasks, work, reviews) => {
  expect(listOutline(listWorkRows(rows(...tasks)))).toEqual(work);
  expect(listOutline(listReviewRows(rows(...tasks)))).toEqual(reviews);
});

test("a tab's rows keep their words and their order", () => {
  const listed = rows(task("4", "task"), task("2"), task("9", "review"));

  expect(listWorkRows(listed)).toEqual([listed[0]?.row, listed[1]?.row]);
});

test("each task shows on the tab orbit queued it for, Work when it doesn't say", () => {
  const tasks = [task("1", "task"), task("2", "review"), task("3")];

  expect(tasks.map(findTaskTab)).toEqual(["work", "reviews", "work"]);
  expect(filterTab(tasks, "reviews").map((each) => each.id)).toEqual(["2"]);
});

test("Work counts its tasks and Reviews its groups", () => {
  expect(countTabTasks([task("1", "task"), task("2", "review"), task("3")])).toEqual({
    work: 2,
    reviews: 1,
  });
});

test.each<[TaskTab, "row" | "none", typeof listWorkRows, "following" | "review"]>([
  ["work", "row", listWorkRows, "following"],
  ["reviews", "none", listReviewRows, "review"],
])("the %s tab's description: new task %s, its rows and its sub", (tab, newTask, lister, sub) => {
  expect(describeTab(tab)).toMatchObject({ newTask, listRows: lister, sub });
});

test("Work draws its rows ungrouped and Reviews groups them by origin", () => {
  const listed = rows(task("1", "task"), { ...task("2", "review"), origin: "fit-review" });

  const tasks = listed.map((each) => each.task);

  expect(describeTab("work").listGroups(listed, tasks)).toBeNull();
  expect(describeTab("reviews").listGroups(listed, tasks)).toEqual(
    listGroupedReviews(listed, tasks),
  );
  expect(listGroupedReviews(listed, tasks).map((group) => group.origin)).toEqual(["fit-review"]);
});

test("a tab's keys move through its tasks in the order its groups draw their rows", () => {
  const listed = rows(
    { ...task("1", "review"), origin: "merge-pass" },
    { ...task("2", "review"), origin: "fit-review" },
    { ...task("3", "review", "1"), origin: "fit-review" },
    { ...task("4", "review"), origin: "merge-pass" },
    task("5", "review"),
    task("6", "task"),
  );
  const groups = listGroupedReviews(
    listed,
    listed.map((each) => each.task),
  );
  const drawn = groups.flatMap((group) => group.rows.map((row) => row.id));

  expect(drawn).toEqual(["5", "1", "4", "2", "3"]);
  expect(listOutline(groups.flatMap((group) => group.rows))).not.toContain("> 3");
  expect(orderTabTasks(listed, "reviews").map((each) => each.id)).toEqual(drawn);
  expect(orderTabTasks(listed, "work").map((each) => each.id)).toEqual(["6"]);
});

/** Task `id` of `status`. */
function buildTask(id: string, status: TaskStatus): TaskState {
  return { id, task: { prompt: `Task ${id}` }, status };
}

/** Each stage of the pipeline of `tasks`, `waiting` to merge, as `1 Coding`, `*` if active. */
function listStages(tasks: readonly TaskState[], waiting: readonly string[] = []): string[] {
  return countPipeline(tasks, waiting).map(
    ({ label, count, tone }) => `${count} ${label}${tone === "active" ? " *" : ""}`,
  );
}

/** The tone of each stage of the pipeline of `tasks`, `waiting` to merge, by its label. */
function listTones(
  tasks: readonly TaskState[],
  waiting: readonly string[] = [],
): Record<string, string> {
  return Object.fromEntries(countPipeline(tasks, waiting).map(({ label, tone }) => [label, tone]));
}

test("Coding, Verifying and Held are active with a task in them, and every other stage idle", () => {
  const tasks = ["draft", "pending", "running", "verifying", "completed", "completed"].map(
    (status, index) => buildTask(String(index), status as TaskStatus),
  );

  expect(listTones(tasks, ["5"])).toEqual({
    Draft: "idle",
    Queued: "idle",
    Coding: "active",
    Verifying: "active",
    Held: "active",
    Landed: "idle",
  });
});

test("every stage is idle with no task in it", () => {
  expect(Object.values(listTones([]))).toEqual(Array(6).fill("idle"));
});

test.each<[string, TaskState[], string[], string[]]>([
  [
    "one task of each status counts once in its stage, and those in no stage nowhere",
    [
      "draft",
      "pending",
      "running",
      "verifying",
      "completed",
      "gave_up",
      "error",
      "cancelled",
      "unverified",
    ].map((status, index) => buildTask(String(index), status as TaskStatus)),
    [],
    ["1 Draft", "1 Queued", "1 Coding *", "1 Verifying *", "0 Held", "1 Landed"],
  ],
  [
    "a completed task waiting to merge counts as held and not landed",
    [buildTask("1", "completed")],
    ["1"],
    ["0 Draft", "0 Queued", "0 Coding", "0 Verifying", "1 Held *", "0 Landed"],
  ],
  [
    "a verifying task listed waiting to merge counts as verifying and not held",
    [buildTask("1", "verifying")],
    ["1"],
    ["0 Draft", "0 Queued", "0 Coding", "1 Verifying *", "0 Held", "0 Landed"],
  ],
  [
    "no tasks count nothing, with no stage now",
    [],
    [],
    ["0 Draft", "0 Queued", "0 Coding", "0 Verifying", "0 Held", "0 Landed"],
  ],
  [
    "one running task makes Coding alone now",
    [buildTask("1", "running")],
    [],
    ["0 Draft", "0 Queued", "1 Coding *", "0 Verifying", "0 Held", "0 Landed"],
  ],
  [
    "a task that doesn't say its status counts as queued",
    [task("1")],
    [],
    ["0 Draft", "1 Queued", "0 Coding", "0 Verifying", "0 Held", "0 Landed"],
  ],
])("%s", (_name, tasks, waiting, expected) => {
  expect(listStages(tasks, waiting)).toEqual(expected);
});

test("Reviews lists its rows group by group by origin, the newest group first", () => {
  const listed = rows(
    { ...task("1", "review"), origin: "merge-pass" },
    { ...task("2", "review"), origin: "fit-review" },
    { ...task("3", "review"), origin: "merge-pass" },
  );

  expect(listOutline(listReviewRows(listed))).toEqual(["1", "3", "2"]);
});
