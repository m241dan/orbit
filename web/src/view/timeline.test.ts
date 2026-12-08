/** How each entry looks in the reading column: its look, headings, notices, rules and cards. */

import type { TaskState } from "../protocol";
import { DEFAULT_ROLE } from "./tasks";
import {
  findHeadedTask,
  findHeadingRole,
  findLook,
  nameHeadings,
  readNotice,
  readRule,
  readTaskCard,
  type Voiced,
} from "./timeline";

test.each([
  ["prompt", "toggle", null, "prompt"],
  ["assistant", "toggle", null, "message"],
  ["user", "toggle", "8", "task"],
  ["user", "toggle", null, "notice"],
  ["verify", "toggle", null, "notice"],
  ["agent", "toggle", null, "notice"],
  ["error", "toggle", null, "notice"],
  ["error", "inspect", null, "line"],
  ["rule", "toggle", null, "rule"],
  ["error_rule", "toggle", null, "rule"],
  ["tool", "toggle", null, "line"],
  ["request", "inspect", null, "line"],
] as const)(
  "an entry of kind %s, chosen to %s, heading task %s, is drawn as a %s",
  (kind, action, task, look) => {
    expect(findLook({ kind, action, task })).toBe(look);
  },
);

/** A message spoken by `speaker`, by `agent`. */
function said(speaker: string | null, agent: string | null = speaker): Voiced {
  return { kind: "assistant", speaker, agent };
}

test("a message is headed only when who speaks it changes", () => {
  expect(nameHeadings([said("agent-3"), said("agent-3"), said("agent-4")])).toEqual([
    "agent-3",
    null,
    "agent-4",
  ]);
});

test("the planner's messages are headed as Planner, its calls keeping its heading", () => {
  const call: Voiced = { kind: "tool", speaker: null, agent: "agent-1" };

  expect(nameHeadings([said("agent-3"), said(null, "agent-1"), call, said(null, null)])).toEqual([
    "agent-3",
    "Planner",
    null,
    null,
  ]);
});

test("a message after your prompt or a note of nobody's is headed again", () => {
  const prompt: Voiced = { kind: "prompt", speaker: null, agent: "planner" };
  const note: Voiced = { kind: "verify", speaker: null, agent: null };

  expect(
    nameHeadings([
      said(null, "agent-1"),
      prompt,
      said(null, "agent-1"),
      note,
      said(null, "agent-1"),
    ]),
  ).toEqual(["Planner", null, "Planner", null, "Planner"]);
});

test("a heading's role is its agent's, the speaker's while unknown, the planner's for no agent", () => {
  const roles = { "agent-3": "coder" };

  expect([
    findHeadingRole("agent-3", "agent-3", roles),
    findHeadingRole("agent-5", "agent-5", roles),
    findHeadingRole("agent-6", null, roles),
    findHeadingRole(null, null, roles),
  ]).toEqual(["coder", "agent-5", "planner", "planner"]);
});

test.each([
  ["verify", "✅ Verification passed: Lint", "passed", "plain", "Verification passed: Lint"],
  ["error", "❌ Verification failed: Lint", "failed", "error", "Verification failed: Lint"],
  [
    "verify",
    "⇢ Merged into the base branch.",
    "completed",
    "plain",
    "Merged into the base branch.",
  ],
  ["error", "🏳 agent-3 gave up: stuck", "gave_up", "error", "agent-3 gave up: stuck"],
  [
    "verify",
    "⏩ Verification skipped: no files changed",
    "skipped",
    "plain",
    "Verification skipped: no files changed",
  ],
  ["verify", "⚠ Not merged (conflict): a", null, "warn", "Not merged (conflict): a"],
  ["error", "⚠ Events 1–2 weren't saved", null, "error", "Events 1–2 weren't saved"],
  ["verify", "🔍 Verifying: Lint…", null, "plain", "Verifying: Lint…"],
  ["agent", "▶ agent-3 (coder) started", null, "plain", "agent-3 (coder) started"],
  ["verify", "📌 Heads up", null, "plain", "Heads up"],
  ["agent", "→ Asked architect: Which?", null, "plain", "Asked architect: Which?"],
  [
    "agent",
    "↩ Architect's reply to 'Which?' · 1 line\nUse it",
    null,
    "plain",
    "Architect's reply to 'Which?' · 1 line\nUse it",
  ],
  ["error", "Boom", null, "error", "Boom"],
  ["agent", "agent-3: noted", null, "plain", "agent-3: noted"],
] as const)(
  "a notice of kind %s reading %j shows icon %s in tone %s",
  (kind, text, icon, tone, words) => {
    expect(readNotice(kind, text)).toEqual({ icon, tone, words });
  },
);

test("a rule's tokens are set apart only when it ends with them", () => {
  expect(readRule("agent-3 done · 1m12s · ↑1.2M ↓8k")).toEqual({
    words: "agent-3 done · 1m12s",
    tokens: "↑1.2M ↓8k",
  });
  expect(readRule("done · 42s")).toEqual({ words: "done · 42s", tokens: null });
  expect(readRule("↑ alone")).toEqual({ words: "↑ alone", tokens: null });
});

const STATE = { id: "8", status: "running", task: { prompt: "Wire it" } } as TaskState;

test("a task's card shows where its task stands, its id, title and role, the coder's by default", () => {
  expect(readTaskCard({ text: "Task 8: Wire it\nin", task: "8" }, STATE)).toEqual({
    status: "running",
    id: "Task 8",
    title: "Wire it\nin",
    role: "coder",
  });
  expect(
    readTaskCard(
      { text: "Task 8: Wire it", task: "8" },
      { ...STATE, task: { prompt: "", role: "x" } },
    ).role,
  ).toBe("x");
});

test("a listed task naming no role shows the default role on its card", () => {
  expect(readTaskCard({ text: "Task 8: Wire it", task: "8" }, STATE).role).toBe(DEFAULT_ROLE);
});

test("a task's card the list doesn't hold shows its id alone", () => {
  expect(readTaskCard({ text: "Task 9", task: "9" }, null)).toEqual({
    status: null,
    id: "Task 9",
    title: "",
    role: null,
  });
  expect(readTaskCard({ text: "Odd", task: "9" }, null).title).toBe("Odd");
  expect(readTaskCard({ text: "Task: odd", task: null }, null)).toMatchObject({
    id: "Task",
    title: "odd",
  });
});

test("a header's task is found among the tasks, and nothing for other entries", () => {
  expect(findHeadedTask({ task: "8" }, [STATE])).toBe(STATE);
  expect(findHeadedTask({ task: "9" }, [STATE])).toBeNull();
  expect(findHeadedTask({ task: null }, [STATE])).toBeNull();
});
