/** The counts the task list's tabs and pipeline show, from the module its rows come from. */

import type { TaskState } from "../protocol";
import type { TaskStatus } from "../view/tasks";
import { countStages, countTabs } from "./taskRows";

/** Task `id` standing at `status`, queued as `queuedAs`. */
function task(id: string, status: TaskStatus, queuedAs: "task" | "review" = "task"): TaskState {
  return { id, status, queued_as: queuedAs, task: { prompt: `Task ${id}` } };
}

test("each tab counts the session's tasks it shows", () => {
  const tasks = [task("1", "pending"), task("2", "running", "review"), task("3", "completed")];

  expect(countTabs(tasks)).toEqual({ work: 2, reviews: 1 });
});

test("Reviews counts 20 review tasks in three reviews as 3", () => {
  const reviewed = (id: number) => ({
    ...task(`${id}`, "running", "review"),
    reviewed: [`${id % 3}`],
  });
  const tasks = Array.from({ length: 20 }, (_, index) => reviewed(index + 10));

  expect(countTabs([task("1", "pending"), ...tasks])).toEqual({ work: 1, reviews: 3 });
});

test("the pipeline counts only Work's tasks, those waiting to merge as Held", () => {
  const tasks = [
    task("1", "pending"),
    task("2", "running"),
    task("3", "completed"),
    task("4", "running", "review"),
  ];

  expect(countStages(tasks, ["3"]).map(({ label, count }) => `${count} ${label}`)).toEqual([
    "0 Draft",
    "1 Queued",
    "1 Coding",
    "0 Verifying",
    "1 Held",
    "0 Landed",
  ]);
});
