import type { TaskState } from "../protocol";
import { DEFAULT_ROLE } from "./tasks";
import {
  findHeadedTask,
  findHeadingRole,
  findLook,
  findRoleTag,
  type Headed,
  nameHeadingsById,
  readNotice,
  readRequestLine,
  readRule,
  readTaskCard,
} from "./timeline";
import type { CallResult, ToolCall } from "./toolCalls";
import type { EntryParts } from "./transcript";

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

function listHeadings(entries: readonly Headed[]): (string | null)[] {
  return [...nameHeadingsById(entries.map((entry, id) => ({ ...entry, id }))).values()];
}

function said(speaker: string | null, agent: string | null = speaker): Headed {
  return { kind: "assistant", speaker, agent, action: "toggle", task: null };
}

test("a message is headed only when who speaks it changes", () => {
  expect(listHeadings([said("agent-3"), said("agent-3"), said("agent-4")])).toEqual([
    "agent-3",
    null,
    "agent-4",
  ]);
});

test("the planner's messages are headed as Planner, its calls keeping its heading", () => {
  const call: Headed = {
    kind: "tool",
    speaker: null,
    agent: "agent-1",
    action: "inspect",
    task: null,
  };

  expect(listHeadings([said("agent-3"), said(null, "agent-1"), call, said(null, null)])).toEqual([
    "agent-3",
    "Planner",
    null,
    null,
  ]);
});

test("a message after your prompt or a note of nobody's is headed again", () => {
  const prompt: Headed = {
    kind: "prompt",
    speaker: null,
    agent: "planner",
    action: "toggle",
    task: null,
  };
  const note: Headed = { kind: "verify", speaker: null, agent: null, action: "toggle", task: null };

  expect(
    listHeadings([
      said(null, "agent-1"),
      prompt,
      said(null, "agent-1"),
      note,
      said(null, "agent-1"),
    ]),
  ).toEqual(["Planner", null, "Planner", null, "Planner"]);
});

test.each([
  ["a notice", "agent", null],
  ["a turn rule", "rule", null],
  ["an error rule", "error_rule", null],
  ["a task card", "user", "8"],
] as const)("a message after %s by its own agent is headed again", (_name, kind, task) => {
  const between: Headed = { kind, speaker: "agent-3", agent: "agent-3", action: "toggle", task };

  expect(listHeadings([said("agent-3"), between, said("agent-3")])).toEqual([
    "agent-3",
    null,
    "agent-3",
  ]);
});

test("a call line by the same agent carries its speaker on to its next message", () => {
  const call: Headed = {
    kind: "tool",
    speaker: "agent-3",
    agent: "agent-3",
    action: "inspect",
    task: null,
  };

  expect(listHeadings([said("agent-3"), call, said("agent-3")])).toEqual(["agent-3", null, null]);
});

test("a request line by the same agent carries its speaker on to its next message", () => {
  const request: Headed = {
    kind: "request",
    speaker: "agent-3",
    agent: "agent-3",
    action: "inspect",
    task: null,
  };

  expect(listHeadings([said("agent-3"), request, said("agent-3")])).toEqual([
    "agent-3",
    null,
    null,
  ]);
});

test("the headings by id key each entry's heading by its id, none where it has none", () => {
  const entries = [
    { ...said("agent-3"), id: 4 },
    { ...said("agent-3"), id: 7 },
    { ...said("agent-4"), id: 9 },
  ];

  expect([...nameHeadingsById(entries)]).toEqual([
    [4, "agent-3"],
    [7, null],
    [9, "agent-4"],
  ]);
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

test("a heading's role tag is its agent's known role, none for the planner or an unknown role", () => {
  const roles = { "agent-3": "coder", "agent-1": "planner" };

  expect([
    findRoleTag("agent-3", "agent-3", roles),
    findRoleTag("agent-5", "agent-5", roles),
    findRoleTag("Planner", "agent-1", roles),
    findRoleTag("Planner", null, roles),
    findRoleTag(null, "agent-3", roles),
  ]).toEqual(["coder", null, null, null, null]);
});

test("a notice shows its parts' words, in their tone, with their status's icon", () => {
  const parts = { part: "notice", words: "Merged.", status: "completed", tone: "warn" } as const;

  expect(readNotice({ text: "⇢ Merged.", parts })).toEqual({
    icon: "completed",
    tone: "warn",
    words: "Merged.",
  });
});

test("an entry without a notice's parts shows its text as a plain notice", () => {
  const header = { part: "header", title: "Wire it" } as const;

  expect(readNotice({ text: "✅ odd", parts: null })).toEqual({
    icon: null,
    tone: "plain",
    words: "✅ odd",
  });
  expect(readNotice({ text: "Task", parts: header }).words).toBe("Task");
});

test("a rule sets its parts' tokens apart, and shows its text alone without a rule's parts", () => {
  const parts = { part: "rule", words: "agent-3 done · 1m12s", tokens: "↑1.2M ↓8k" } as const;

  expect(readRule({ text: "agent-3 done · 1m12s · ↑1.2M ↓8k", parts })).toEqual({
    words: "agent-3 done · 1m12s",
    tokens: "↑1.2M ↓8k",
  });
  expect(readRule({ text: "done · ↑1 ↓2", parts: null })).toEqual({
    words: "done · ↑1 ↓2",
    tokens: null,
  });
});

const STATE = { id: "8", status: "running", task: { prompt: "Wire it" } } as TaskState;

function makeHeader(title: string): EntryParts {
  return { part: "header", title };
}

test("a task's card shows where its task stands, its id, title and role, the coder's by default", () => {
  const parts = makeHeader("Wire it\nin");

  expect(readTaskCard({ text: "Task 8: Wire it\nin", parts, task: "8" }, STATE)).toEqual({
    status: "running",
    id: "Task 8",
    title: "Wire it\nin",
    role: "coder",
  });
  expect(
    readTaskCard(
      { text: "Task 8: Wire it", parts: makeHeader("Wire it"), task: "8" },
      { ...STATE, task: { prompt: "", role: "x" } },
    ).role,
  ).toBe("x");
});

test("a listed task naming no role shows the default role on its card", () => {
  const card = readTaskCard(
    { text: "Task 8: Wire it", parts: makeHeader("Wire it"), task: "8" },
    STATE,
  );

  expect(card.role).toBe(DEFAULT_ROLE);
});

test("a task's card the list doesn't hold shows its id alone", () => {
  expect(readTaskCard({ text: "Task 9", parts: makeHeader(""), task: "9" }, null)).toEqual({
    status: null,
    id: "Task 9",
    title: "",
    role: null,
  });
});

test("a card without a header's parts is titled by its text, and one of no task is `Task`", () => {
  expect(readTaskCard({ text: "Odd", parts: null, task: "9" }, null).title).toBe("Odd");
  expect(
    readTaskCard({ text: "Task: odd", parts: makeHeader("odd"), task: null }, null),
  ).toMatchObject({ id: "Task", title: "odd" });
});

test("a header's task is found among the tasks, and nothing for other entries", () => {
  expect(findHeadedTask({ task: "8" }, [STATE])).toBe(STATE);
  expect(findHeadedTask({ task: "9" }, [STATE])).toBeNull();
  expect(findHeadedTask({ task: null }, [STATE])).toBeNull();
});

const ASKING: ToolCall = {
  callId: "q1",
  name: "get_task",
  summary: "get_task",
  args: {},
  status: "running",
  output: "",
  kind: "request",
};

test.each([
  ["agent-3", "agent-3", "agent-3 asked orbit"],
  [null, "agent-1", "Planner asked orbit"],
  [null, null, "Planner asked orbit"],
])("a request by speaker %s, of agent %s, is worded %j", (speaker, agent, words) => {
  expect(readRequestLine({ kind: "request", speaker, agent }, ASKING).words).toBe(words);
});

test("a request's line names its asker, its tool and how orbit's reply stands", () => {
  const entry = { kind: "request", speaker: "agent-3", agent: "agent-3" } as const;
  expect(readRequestLine(entry, { ...ASKING, status: "failed", output: "No\nmore" })).toEqual({
    asker: "agent-3",
    words: "agent-3 asked orbit",
    tool: "get_task",
    form: "reply",
    reply: { tone: "err", words: "No" },
  });
});

const RUNNING: ToolCall = {
  ...ASKING,
  callId: "q2",
  name: "run_command",
  summary: "run_command make test",
  args: { command: "make test\nmake lint" },
};

test.each<[Partial<ToolCall>, CallResult]>([
  [
    { status: "failed", output: "Exit status 2.\n\nboom" },
    { tone: "err", words: "exit 2" },
  ],
  [
    { status: "passed", output: "ok" },
    { tone: "ok", words: "" },
  ],
  [{ status: "running" }, { tone: "running" }],
])("a run_command request %j is drawn as its command line and result", (change, result) => {
  const entry = { kind: "request", speaker: "agent-3", agent: "agent-3" } as const;
  expect(readRequestLine(entry, { ...RUNNING, ...change })).toEqual({
    asker: "agent-3",
    words: "agent-3 asked orbit",
    tool: "run_command",
    form: "shell",
    command: "make test",
    result,
  });
});
