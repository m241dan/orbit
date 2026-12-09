// @vitest-environment node
/**
 * Grouping the Reviews tab's rows, as `listGroupedReviews` in `src/view/taskTabs.ts` does on every
 * rebuild of the tab: over a session of 200 reviewed tasks, each with its six lens tasks and a
 * merge pass, so 200 groups of seven review tasks among 1,800 tasks.
 */

import type { RowContext } from "../src/view/tasks";
import { listGroupedReviews, listRows } from "../src/view/taskTabs";
import { makeReviewedSession } from "./reviewedSession";

const tasks = makeReviewedSession();
const context: RowContext = { agents: [], waits: [], waitingToMerge: [], mappedSkills: [], tasks };
const rows = listRows(tasks, context);

// Vitest runs these only under `vitest bench`, in its own project, one benchmark at a time.
describe(`grouping the Reviews tab in a session of ${tasks.length} tasks`, () => {
  test(`${listGroupedReviews(rows, tasks).length} review groups`, async ({ bench }) => {
    await bench("review groups", () => {
      listGroupedReviews(rows, tasks);
    }).run();
  });
});
