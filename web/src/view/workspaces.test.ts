/** What the workspace picker's rows say, and the conversation window's title. */

import type { Activity, AgentRef, SessionSummary } from "../protocol";
import {
  agentsSummary,
  conversationTitle,
  type Listed,
  ordinal,
  waitNote,
  withState,
  workspaceLabel,
} from "./workspaces";

const TODAY: SessionSummary = { id: "s1", name: "today", active: true, state: "running" };

function listed(extra: Partial<Listed> = {}): Listed {
  return { id: "w1", label: "orbit", path: "/src/orbit", readOnly: false, sessions: [], ...extra };
}

function agent(role: string, workspace = "w1"): AgentRef {
  return { agent_id: `${role}-${workspace}`, role, session: "s1", task_id: "t", workspace };
}

test("a workspace's row says its label, path, active session, agents, wait and read-only", () => {
  const waiting: Activity[] = [{ kind: "waiting_for_coder", position: 2 }];
  const entry = listed({
    readOnly: true,
    sessions: [
      { id: "s0", name: "old" },
      { ...TODAY, activity: waiting },
    ],
  });

  expect(workspaceLabel(entry, [agent("coder"), agent("coder"), agent("coder", "w2")])).toBe(
    "orbit · /src/orbit · today, running · 2 coders · waiting: 2nd · read-only",
  );
});

test("a workspace without a path or an active session says its label alone", () => {
  expect(workspaceLabel(listed({ path: null, sessions: [{ id: "s0", name: "old" }] }))).toBe(
    "orbit",
  );
});

test("an active session with no state given counts as idle", () => {
  expect(workspaceLabel(listed({ sessions: [{ id: "s1", name: "today", active: true }] }))).toBe(
    "orbit · /src/orbit · today, idle",
  );
});

test("the agents are counted by role, the built-in ones first", () => {
  expect(agentsSummary(["tests-reviewer", "reviewer", "coder", "planner", "coder"])).toBe(
    "2 coders · 1 reviewer · 1 planner · 1 tests reviewer",
  );
  expect(agentsSummary([])).toBe("");
});

test.each<[Activity[], string | null]>([
  [[], null],
  [[{ kind: "task_run" }], null],
  [[{ kind: "waiting_for_coder", position: 1 }], "waiting: next"],
  [[{ kind: "waiting_for_coder" }], "waiting"],
  [[{ kind: "waiting_for_memory" }, { kind: "waiting_for_checks", position: 3 }], "waiting: 3rd"],
  [[{ kind: "waiting_for_memory" }], "waiting: memory"],
])("the activity %j waits as %s", (activity, note) => {
  expect(waitNote(activity)).toBe(note);
});

test.each([
  [1, "1st"],
  [2, "2nd"],
  [3, "3rd"],
  [4, "4th"],
  [11, "11th"],
  [12, "12th"],
  [13, "13th"],
  [21, "21st"],
  [112, "112th"],
])("%i is the ordinal %s", (number, words) => {
  expect(ordinal(number)).toBe(words);
});

test("a session's state changes as the change about it says, others staying", () => {
  const changed = {
    type: "session_state_changed" as const,
    session: "s1",
    active: false,
    state: "idle" as const,
    viewers: 2,
  };
  const other = { id: "s2", name: "other" };

  expect(withState(TODAY, changed)).toEqual({
    ...TODAY,
    active: false,
    state: "idle",
    viewers: 2,
    activity: [],
    paused_until: null,
    paused_for: null,
    paused_runtime: null,
  });
  expect(withState(other, changed)).toBe(other);
});

test("the conversation's title ends in the session's name, cut to 30 characters", () => {
  const long = "a".repeat(40);

  expect(conversationTitle("today")).toBe("Conversation — today");
  expect(conversationTitle(long)).toBe(`Conversation — ${"a".repeat(29)}…`);
  expect(conversationTitle("a".repeat(30))).toBe(`Conversation — ${"a".repeat(30)}`);
  expect(conversationTitle("")).toBe("Conversation");
});

test("a session viewed read-only says so after its name", () => {
  expect(conversationTitle("old", true)).toBe("Conversation — old · read-only");
  expect(conversationTitle("", true)).toBe("Conversation");
});

test("the conversation's title names the tab shown, marks hidden thinking, then the session", () => {
  expect(conversationTitle("auth rework", false, "coder", "hidden")).toBe(
    "Conversation · coder · thinking hidden — auth rework",
  );
  expect(conversationTitle("old", true, "planner")).toBe(
    "Conversation · planner — old · read-only",
  );
  expect(conversationTitle("", false, null, "hidden")).toBe("Conversation · thinking hidden");
});
