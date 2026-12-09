/** The task list's tabs: which rows Work and Reviews show, and which indent as fixes. */

import type { TaskState } from "../protocol";
import {
  countTabTasks,
  filterTab,
  findTaskTab,
  type ListedRow,
  listReviewRows,
  listRows,
  listWorkRows,
} from "./taskTabs";

const CONTEXT = { agents: [], waits: [], waitingToMerge: [], mappedSkills: [] };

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

test("each tab counts the tasks it shows", () => {
  expect(countTabTasks([task("1", "task"), task("2", "review"), task("3")])).toEqual({
    work: 2,
    reviews: 1,
  });
});
