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

export function makeReviewedSession(): TaskState[] {
  return Array.from({ length: REVIEWED }, (_, index) => makeReviewed(index)).flat();
}
