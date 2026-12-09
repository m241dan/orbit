/**
 * A session for the benchmarks: 200 reviewed tasks, each with its six lens tasks, a merge pass and
 * a fix filed for a finding, so 1,800 tasks.
 */

import type { TaskState } from "../src/protocol";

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

/** The session's 1,800 tasks, each reviewed task followed by its review tasks and its fix. */
export function makeReviewedSession(): TaskState[] {
  return Array.from({ length: REVIEWED }, (_, index) => makeReviewed(index)).flat();
}
