// @vitest-environment node
/**
 * Building the task list's rows, as `listTaskRows` in `src/state/taskRows.ts` does on every task change
 * and task-list key: `buildTaskRows` over a session of 200 reviewed tasks, each with its six lens
 * tasks, a merge pass and a fix filed for a finding, so 1,800 tasks, for Work's rows and for every
 * row of the session.
 */

import { buildTaskRows, type RowContext } from "../src/view/tasks";
import { makeReviewedSession } from "./reviewedSession";

const tasks = makeReviewedSession();
const work = tasks.filter((task) => task.queued_as !== "review");
const context: RowContext = { agents: [], waits: [], waitingToMerge: [], mappedSkills: [], tasks };

// Vitest runs these only under `vitest bench`, in its own project, one benchmark at a time.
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
