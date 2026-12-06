/** Which tasks can be edited, as `orbit.protocol.edits` decides it. */

import type { TaskState } from "../protocol";
import { findEditRefusal, isOrbitReview } from "./edits";
import type { TaskStatus } from "./tasks";

/** Task `id` standing at `status`, as `extra` says beyond. */
function task(id: string, status?: TaskStatus, extra: Partial<TaskState> = {}): TaskState {
  return { id, ...(status === undefined ? {} : { status }), task: { prompt: "go" }, ...extra };
}

test.each<TaskStatus>(["running", "verifying"])(
  "a %s task can't be edited while it runs",
  (status) => {
    expect(findEditRefusal(task("12", status))).toEqual({
      code: "busy",
      message: "Task '12' can't be edited while it runs.",
    });
  },
);

test("a running review is refused as running", () => {
  expect(findEditRefusal(task("12", "running", { queued_as: "review" }))?.code).toBe("busy");
});

test("a review orbit queued can't be edited", () => {
  expect(findEditRefusal(task("40", "pending", { queued_as: "review" }))).toEqual({
    code: "invalid",
    message: "Reviews can't be edited; remove it instead.",
  });
});

test.each<TaskStatus | undefined>([
  undefined,
  "draft",
  "pending",
  "completed",
  "unverified",
  "gave_up",
  "cancelled",
  "error",
])("a %s task can be edited", (status) => {
  expect(findEditRefusal(task("7", status))).toBeNull();
});

test("a task is queued as a task unless it says otherwise", () => {
  expect([
    isOrbitReview(task("7")),
    isOrbitReview(task("7", "pending", { queued_as: "task" })),
  ]).toEqual([false, false]);
});

test.each([
  ["it's", `Task "it's" can't be edited while it runs.`],
  [`a'"b`, `Task 'a\\'"b' can't be edited while it runs.`],
])("an id is quoted as the backend quotes it: %s", (id, message) => {
  expect(findEditRefusal(task(id, "running"))?.message).toBe(message);
});
