// @vitest-environment node

import { buildTaskRows, type RowContext } from "../src/view/tasks";
import { makeReviewedSession } from "./reviewedSession";

const tasks = makeReviewedSession();
const work = tasks.filter((task) => task.queued_as !== "review");
const context: RowContext = { agents: [], waits: [], waitingToMerge: [], mappedSkills: [], tasks };

describe(`building rows in a session of ${tasks.length} tasks`, () => {
  test(`Work's ${work.length} rows`, async ({ bench }) => {
    await bench("work rows", () => {
      buildTaskRows(work, context);
    }).run();
  });

  test(`all ${tasks.length} rows`, async ({ bench }) => {
    await bench("all rows", () => {
      buildTaskRows(tasks, context);
    }).run();
  });
});
