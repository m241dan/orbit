// @vitest-environment node

import type { RowContext } from "../src/view/tasks";
import { listGroupedReviews, listRows } from "../src/view/taskTabs";
import { makeReviewedSession } from "./reviewedSession";

const tasks = makeReviewedSession();
const context: RowContext = { agents: [], waits: [], waitingToMerge: [], mappedSkills: [], tasks };
const rows = listRows(tasks, context);

describe(`grouping the Reviews tab in a session of ${tasks.length} tasks`, () => {
  test(`${listGroupedReviews(rows, tasks).length} review groups`, async ({ bench }) => {
    await bench("review groups", () => {
      listGroupedReviews(rows, tasks);
    }).run();
  });
});
