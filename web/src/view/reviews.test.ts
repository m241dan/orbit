/** The Reviews tab's groups: by origin, how far each has got, and the words of their heads. */

import type { TaskState } from "../protocol";
import {
  findGroupStatus,
  listReviewGroups,
  orderReviewTasks,
  type ReviewGroup,
  type ReviewGroupState,
  wordReviewGroup,
} from "./reviews";
import type { TaskStatus } from "./tasks";
import { type ListedRow, listRows } from "./taskTabs";

const CONTEXT = { agents: [], waits: [], waitingToMerge: [], mappedSkills: [] };

/** Review task `id` of `origin`, if said, at `status`, fixing the task `fixes`, if any. */
function review(
  id: string,
  origin: string | undefined,
  status: TaskStatus = "pending",
  fixes?: string,
): TaskState {
  return {
    id,
    status,
    queued_as: "review",
    task: { prompt: `Review ${id}` },
    ...(origin === undefined ? {} : { origin }),
    ...(fixes === undefined ? {} : { fixes }),
  };
}

/** The rows of `tasks`, each with its task. */
function rows(...tasks: TaskState[]): ListedRow[] {
  return listRows(tasks, CONTEXT);
}

/** Each group's origin, its rows' ids, its count, how many run and its state. */
function describeGroups(groups: readonly ReviewGroup[]) {
  return groups.map(({ origin, rows, count, running, state }) => ({
    origin,
    ids: rows.map((row) => row.id),
    count,
    running,
    state,
  }));
}

test.each<[string, TaskState[], ReturnType<typeof describeGroups>]>([
  [
    "two fit-review tasks and one merge-pass give two groups of 2 and 1",
    [review("1", "fit-review"), review("2", "fit-review"), review("3", "merge-pass")],
    [
      { origin: "merge-pass", ids: ["3"], count: 1, running: 0, state: "pending" },
      { origin: "fit-review", ids: ["1", "2"], count: 2, running: 0, state: "pending" },
    ],
  ],
  [
    "one running and one verifying among six count as two running",
    [
      review("1", "bugs-review", "running"),
      review("2", "bugs-review", "verifying"),
      review("3", "bugs-review", "completed"),
      review("4", "bugs-review", "gave_up"),
      review("5", "bugs-review"),
      review("6", "bugs-review"),
    ],
    [
      {
        origin: "bugs-review",
        ids: ["1", "2", "3", "4", "5", "6"],
        count: 6,
        running: 2,
        state: "running",
      },
    ],
  ],
  [
    "all completed is done",
    [review("1", "fit-review", "completed"), review("2", "fit-review", "completed")],
    [{ origin: "fit-review", ids: ["1", "2"], count: 2, running: 0, state: "done" }],
  ],
  [
    "one that gave up fails the group",
    [review("1", "fit-review", "completed"), review("2", "fit-review", "gave_up")],
    [{ origin: "fit-review", ids: ["1", "2"], count: 2, running: 0, state: "failed" }],
  ],
  [
    "one that errored fails the group",
    [review("1", "fit-review", "error"), review("2", "fit-review")],
    [{ origin: "fit-review", ids: ["1", "2"], count: 2, running: 0, state: "failed" }],
  ],
  [
    "a completed and a pending one are waiting",
    [review("1", "fit-review", "completed"), review("2", "fit-review")],
    [{ origin: "fit-review", ids: ["1", "2"], count: 2, running: 0, state: "pending" }],
  ],
  [
    "a row without origin groups as review",
    [review("1", undefined), review("2", "review")],
    [{ origin: "review", ids: ["1", "2"], count: 2, running: 0, state: "pending" }],
  ],
  [
    "the group with the newest task comes first",
    [review("1", "fit-review"), review("2", "merge-pass"), review("3", "fit-review")],
    [
      { origin: "fit-review", ids: ["1", "3"], count: 2, running: 0, state: "pending" },
      { origin: "merge-pass", ids: ["2"], count: 1, running: 0, state: "pending" },
    ],
  ],
  ["no rows give no groups", [], []],
])("%s", (_name, tasks, expected) => {
  expect(describeGroups(listReviewGroups(rows(...tasks)))).toEqual(expected);
});

test("a fix indents under the task it fixes only in that task's group", () => {
  const groups = listReviewGroups(
    rows(
      review("1", "fit-review"),
      review("2", "fit-review", "pending", "1"),
      review("3", "merge-pass", "pending", "1"),
    ),
  );

  expect(groups.map((group) => group.rows.map((row) => row.fix))).toEqual([[false], [false, true]]);
});

test.each<[string, string]>([
  ["fit-review", "Fit review"],
  ["merge-pass", "Merge pass"],
  ["super-fix-review", "Super fix review"],
  ["review", "Review"],
])("wordReviewGroup words the origin %s as %s", (origin, title) => {
  const [group] = listReviewGroups(rows(review("1", origin)));

  expect(wordReviewGroup(group as ReviewGroup).title).toBe(title);
});

test.each<[string, TaskStatus[], string]>([
  [
    "two running of six",
    ["running", "verifying", "pending", "pending", "pending", "pending"],
    "2 of 6 running",
  ],
  ["all done", ["completed", "completed"], "done"],
  ["one failed", ["completed", "gave_up"], "failed"],
  ["none started", ["pending", "completed"], "waiting"],
])("wordReviewGroup words a group with %s", (_name, statuses, state) => {
  const [group] = listReviewGroups(
    rows(...statuses.map((status, index) => review(`${index}`, "fit-review", status))),
  );

  expect(wordReviewGroup(group as ReviewGroup).state).toBe(state);
});

test.each<[TaskStatus, ReviewGroupState, string]>([
  ["running", "running", "running"],
  ["error", "failed", "failed"],
  ["completed", "done", "completed"],
  ["pending", "pending", "pending"],
])("a group of a task %s is %s, its icon %s", (status, state, icon) => {
  const [group] = listReviewGroups(rows(review("1", "fit-review", status)));

  expect(group?.state).toBe(state);
  expect(findGroupStatus(group as ReviewGroup)).toBe(icon);
});

test("orderReviewTasks lists the tasks group by group, the newest group first", () => {
  const ordered = orderReviewTasks([
    review("1", "merge-pass"),
    review("2", "fit-review"),
    review("3", "merge-pass"),
    review("4", undefined),
  ]);

  expect(ordered.map((task) => task.id)).toEqual(["4", "1", "3", "2"]);
});
