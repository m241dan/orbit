// @vitest-environment node
/**
 * Building the task list's rows, as `listTaskRows` in `src/state/taskRows.ts` does on every task change
 * and task-list key: `buildTaskRows` over a session of 200 reviewed tasks, each with its six lens
 * tasks, a merge pass and a fix filed for a finding, so 1,800 tasks, for Work's rows and for every
 * row of the session.
 */

import type { TaskState } from "../src/protocol";
import { buildTaskRows, type RowContext } from "../src/view/tasks";

const REVIEWED = 200;

const LENS_ROLES: readonly string[] = [
  "fit-reviewer",
  "bugs-reviewer",
  "tests-reviewer",
  "logic-reviewer",
  "security-reviewer",
  "performance-reviewer",
];

/** The lens task `id` of `role`, reviewing `reviewed`, having filed a finding as `fix`. */
function makeLens(id: string, role: string, reviewed: string, fix: string): TaskState {
  return {
    id,
    status: "completed",
    queued_as: "review",
    reviewed: [reviewed],
    findings: [
      { id: `F${id}`, title: "t", lens: role, blocking: false, outcome: "filed", task: fix },
    ],
    task: { prompt: `Review as ${role}`, role },
  };
}

/** The tasks of the reviewed task `index`: it, its lens tasks, its merge pass and its fix. */
function makeReviewed(index: number): TaskState[] {
  const id = `w${index}`;
  const fix = `f${index}`;
  return [
    { id, status: "completed", commit: "8e41c2a9", task: { prompt: "Add" } },
    ...LENS_ROLES.map((role, lens) => makeLens(`${id}-r${lens}`, role, id, fix)),
    {
      id: `${id}-m`,
      status: "completed",
      origin: "merge-pass",
      queued_as: "review",
      reviewed: [id],
      task: { prompt: "Merge the findings", role: "reviewer" },
    },
    { id: fix, status: "pending", task: { prompt: "Fix" } },
  ];
}

const tasks = Array.from({ length: REVIEWED }, (_, index) => makeReviewed(index)).flat();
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
