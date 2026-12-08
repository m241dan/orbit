/** What pieces of a conversation read as. */

import type { AgentNote } from "./transcript";
import {
  activityEntry,
  answeredEntry,
  askedEntry,
  errorEntry,
  isCollapsible,
  outputEntry,
  PROMPT_LINES_SHOWN,
  showNotice,
  startsCollapsed,
  textLines,
} from "./transcript";

test("text's lines drop a last newline and the carriage returns before newlines", () => {
  expect(textLines("one\r\ntwo\n")).toEqual(["one", "two"]);
  expect(textLines("")).toEqual([]);
});

test.each([
  ["one line", "one", false, false],
  ["two lines", "one\ntwo", true, false],
  ["15 lines", Array(PROMPT_LINES_SHOWN).fill("x").join("\n"), true, false],
  [
    "16 lines",
    Array(PROMPT_LINES_SHOWN + 1)
      .fill("x")
      .join("\n"),
    true,
    true,
  ],
])(
  "a prompt of %s is collapsible %s and starts collapsed %s",
  (_case, text, collapsible, collapsed) => {
    expect(isCollapsible("toggle", text)).toBe(collapsible);
    expect(startsCollapsed("prompt", text)).toBe(collapsed);
  },
);

test("a tool call or request of several lines isn't collapsible, as it's inspected", () => {
  expect(isCollapsible("inspect", "one\ntwo")).toBe(false);
});

test.each([
  ["empty text", "toggle", "", false],
  ["one line", "toggle", "one", false],
  ["two lines", "toggle", "one\ntwo", true],
  ["a line and a last newline", "toggle", "one\n", true],
  ["two lines inspected", "inspect", "one\ntwo", false],
] as const)("%s chosen to %s is collapsible %s", (_case, action, text, collapsible) => {
  expect(isCollapsible(action, text)).toBe(collapsible);
});

test.each([
  ["a prompt of 15 lines", "prompt", PROMPT_LINES_SHOWN, false],
  ["a prompt of 16 lines", "prompt", PROMPT_LINES_SHOWN + 1, true],
  ["a prompt of 40 lines", "prompt", 40, true],
  ["a tool output of 16 lines", "tool", PROMPT_LINES_SHOWN + 1, true],
  ["a tool output of 2 lines", "tool", 2, true],
  ["a tool output of 1 line", "tool", 1, false],
  ["an error of 2 lines", "error", 2, false],
  ["an agent's message of 2 lines", "assistant", 2, false],
] as const)("%s starts collapsed %s", (_case, kind, lines, collapsed) => {
  expect(startsCollapsed(kind, Array(lines).fill("x").join("\n"))).toBe(collapsed);
});

test.each([
  [
    { type: "agent_started", agent_id: "agent-3", role: "coder", task_id: "8" },
    "▶ agent-3 (coder) started",
    "agent",
    { words: "agent-3 (coder) started", status: null, tone: "plain" },
  ],
  [
    { type: "task_gave_up", agent_id: "agent-3", reason: "stuck", task_id: "8" },
    "🏳 agent-3 gave up: stuck",
    "error",
    { words: "agent-3 gave up: stuck", status: "gave_up", tone: "error" },
  ],
  [
    { type: "agent_reply", agent_id: "agent-3", request_id: "r", text: "ok" },
    "orbit → agent-3: ok",
    "agent",
    { words: "orbit → agent-3: ok", status: null, tone: "plain" },
  ],
  [
    { type: "agent_reply", agent_id: "agent-3", request_id: "r", text: "no", is_error: true },
    "orbit → agent-3: no",
    "error",
    { words: "orbit → agent-3: no", status: null, tone: "error" },
  ],
  [
    { type: "progress_noted", agent_id: "agent-3", note: "tests", task_id: "8" },
    "agent-3: tests",
    "agent",
    { words: "agent-3: tests", status: null, tone: "plain" },
  ],
  [
    { type: "notice", message: "Heads up" },
    "📌 Heads up",
    "verify",
    { words: "Heads up", status: null, tone: "plain" },
  ],
  [
    { type: "startup_checked", passed: true },
    "✅ Startup check passed",
    "verify",
    { words: "Startup check passed", status: "passed", tone: "plain" },
  ],
  [
    { type: "log_gap", first_seq: 1, last_seq: 2 },
    "⚠ Events 1–2 weren't saved",
    "error",
    { words: "Events 1–2 weren't saved", status: null, tone: "error" },
  ],
] as const)("%j reads %j as a %s notice", (event, text, kind, notice) => {
  expect(activityEntry(event as AgentNote)).toEqual({
    text,
    kind,
    parts: { part: "notice", ...notice },
  });
});

test("a failed startup check is a failed error notice quoting its step, its glyph apart", () => {
  const shown = activityEntry({ type: "startup_checked", passed: false, step: "Lint" });

  expect(shown.text.startsWith("❌ Startup check failed: Lint\n")).toBe(true);
  expect(shown.parts).toMatchObject({ part: "notice", status: "failed", tone: "error" });
  expect(shown.text).toBe(`❌ ${shown.parts?.part === "notice" ? shown.parts.words : ""}`);
});

test("a consultation asked or answered is a plain notice, its arrow apart from its words", () => {
  expect(askedEntry("architect", "Which?", 2)).toEqual(
    showNotice("agent", "Asked architect: Which? (2nd in line)", { glyph: "→" }),
  );
  const answered = {
    type: "consultation_answered",
    asker: "planner",
    consultant: "architect",
    consultation: 1,
    title: "Which?",
  } as const;
  expect(answeredEntry({ ...answered, reply: "Use it" })).toEqual({
    text: "↩ Architect's reply to 'Which?' · 1 line\nUse it",
    kind: "agent",
    parts: {
      part: "notice",
      words: "Architect's reply to 'Which?' · 1 line\nUse it",
      status: null,
      tone: "plain",
    },
  });
  expect(answeredEntry({ ...answered, reply: "", interrupted: "halted" }).parts).toMatchObject({
    words: "Architect's consultation 'Which?' was interrupted: halted",
  });
});

test("errors are error notices labelled with their agent, and plain output is no notice", () => {
  const output = { type: "tool_call_finished", call_id: "c", turn_id: "t", output: "x" } as const;

  expect(
    errorEntry({ type: "error_occurred", code: "e", message: "Boom", agent_id: "a-1" }),
  ).toEqual(showNotice("error", "a-1: Boom"));
  expect(outputEntry({ ...output, is_error: true })).toEqual(showNotice("error", "x"));
  expect(outputEntry({ ...output, agent_id: "a-1" })).toEqual({
    text: "a-1: x",
    kind: "tool",
    parts: null,
  });
});

test("a notice's tone is an error's for an error, else plain, unless its look says", () => {
  expect(showNotice("error", "x").parts).toMatchObject({ tone: "error" });
  expect(showNotice("verify", "x", { tone: "warn" }).parts).toMatchObject({ tone: "warn" });
  expect(showNotice("verify", "x")).toEqual({
    text: "x",
    kind: "verify",
    parts: { part: "notice", words: "x", status: null, tone: "plain" },
  });
});
