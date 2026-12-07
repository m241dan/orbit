/** Which tab each of the conversation's entries goes under, and who speaks it there. */

import type { EventEnvelope, Snapshot } from "../protocol";
import { SHIPPED_TRIGGERS, WORKSPACE_ROLES } from "../testing/tabs";
import {
  applyToConversation,
  buildConversation,
  type Conversation,
  listTabWorking,
  NO_CONVERSATION,
} from "./conversation";

type Payload = EventEnvelope["payload"];

const LAYOUT = { triggers: SHIPPED_TRIGGERS, agents: WORKSPACE_ROLES };

/** A Snapshot of session s1 whose transcript holds `payloads`, with `extra` fields. */
function snapshot(payloads: object[], extra: object = {}): Snapshot {
  return {
    type: "snapshot",
    session: { id: "s1", name: "today" },
    agents: [],
    busy: {},
    tasks: [],
    steps: [],
    transcript: payloads.map((payload, index) => ({ seq: index + 1, payload })),
    ...extra,
  } as unknown as Snapshot;
}

/** `conversation` once each of `payloads` came live, laid out for the shipped triggers. */
function live(conversation: Conversation, ...payloads: object[]): Conversation {
  return payloads.reduce<Conversation>(
    (shown, payload) => applyToConversation(shown, payload as Payload, 0, LAYOUT),
    conversation,
  );
}

const start = (id: string, role: string, tab: string | null = null) => ({
  type: "agent_started",
  agent_id: id,
  role,
  tab,
  task_id: "t1",
});
const said = (id: string, text: string) => ({
  type: "assistant_message",
  agent_id: id,
  turn_id: "u1",
  text,
});
const called = (id: string) => ({
  type: "tool_call_started",
  agent_id: id,
  turn_id: "u1",
  call_id: "k1",
  name: "Read",
  arguments: { file_path: "a.py" },
});

/** Each entry's tab, speaker and text. */
function filed(conversation: Conversation): string[] {
  return conversation.entries.map((entry) => `${entry.tab} ${entry.speaker}: ${entry.text}`);
}

test("a coder's message goes under coder, the planner's prompts under planner", () => {
  const shown = live(
    NO_CONVERSATION,
    { type: "message_sent", agent: "planner", command_id: "c", text: "Hi" },
    start("agent-1", "coder"),
    said("agent-1", "Done"),
  );

  expect(filed(shown)).toEqual([
    "planner null: Hi",
    "coder agent-1: ▶ agent-1 (coder) started",
    "coder agent-1: Done",
  ]);
});

test("two coders' calls are each prefixed with their agent id", () => {
  const shown = live(
    NO_CONVERSATION,
    start("agent-1", "coder"),
    start("agent-2", "coder"),
    called("agent-1"),
    called("agent-2"),
  );

  expect(shown.entries.slice(-2).map((entry) => entry.text)).toEqual([
    "agent-1: Read a.py",
    "agent-2: Read a.py",
  ]);
});

test("two bugs lenses in review are headed bugs-reviewer and bugs-reviewer 2", () => {
  const shown = live(
    NO_CONVERSATION,
    start("agent-1", "bugs-reviewer", "review"),
    start("agent-2", "bugs-reviewer", "review"),
    said("agent-1", "one"),
    said("agent-2", "two"),
    called("agent-2"),
  );

  expect(filed(shown).slice(-3)).toEqual([
    "tab:review bugs-reviewer: one",
    "tab:review bugs-reviewer 2: two",
    "tab:review bugs-reviewer 2: bugs-reviewer 2: Read a.py",
  ]);
});

test("once the first lens exits, the next takes the bare role, the first's rule keeping its own", () => {
  const shown = live(
    NO_CONVERSATION,
    start("agent-1", "bugs-reviewer", "review"),
    start("agent-2", "bugs-reviewer", "review"),
    { type: "agent_exited", agent_id: "agent-1", reason: "finished" },
    said("agent-2", "two"),
  );

  expect(filed(shown).slice(-2)).toEqual([
    "tab:review bugs-reviewer: bugs-reviewer done · 0s",
    "tab:review bugs-reviewer: two",
  ]);
});

test("a checker's entries go under its own tab, which closes when it exits", () => {
  const started = live(NO_CONVERSATION, start("agent-1", "checker"), said("agent-1", "checking"));
  const exited = live(started, { type: "agent_exited", agent_id: "agent-1", reason: "finished" });

  expect(started.entries.map((entry) => entry.tab)).toEqual(["agent-1", "agent-1"]);
  expect(started.seating.agents.map((agent) => agent.agent_id)).toEqual(["agent-1"]);
  expect(exited.seating.agents).toEqual([]);
});

test("a task's notes go under its role's tab, a consultation under its asker's", () => {
  const task = { id: "t1", origin: "planner", task: { prompt: "Add a flag", role: "coder" } };
  const shown = live(
    { ...NO_CONVERSATION, tasks: [task] as Conversation["tasks"] },
    { type: "task_started", task_id: "t1" },
    { type: "task_started", task_id: "t9" },
    {
      type: "consultation_asked",
      asker: "architect",
      consultant: "planner",
      consultation: 1,
      position: 1,
    },
    {
      type: "consultation_answered",
      asker: "architect",
      consultant: "planner",
      consultation: 1,
      reply: "ok",
    },
  );

  expect(shown.entries.map((entry) => entry.tab)).toEqual([
    "coder",
    null,
    "architect",
    "architect",
  ]);
});

test("the lanes follow the snapshot's, then each BusyChanged, the work lane by default", () => {
  const viewed = buildConversation(
    snapshot([], { busy: { planner: true } }),
    0,
    NO_CONVERSATION,
    LAYOUT,
  );
  const shown = live(
    viewed,
    { type: "busy_changed", busy: false, lane: "planner" },
    { type: "busy_changed", busy: true },
  );

  expect(viewed.busy).toEqual({ planner: true });
  expect(shown.busy).toEqual({ planner: false, work: true });
});

test("a snapshot places its running agents before and after its transcript", () => {
  const lens = { agent_id: "agent-2", role: "bugs-reviewer", tab: "review", task_id: "t" };
  const shown = buildConversation(
    snapshot([said("agent-2", "mid-run"), start("agent-3", "bugs-reviewer", "review")], {
      agents: [lens],
    }),
    0,
    NO_CONVERSATION,
    LAYOUT,
  );

  expect(filed(shown)[0]).toBe("tab:review bugs-reviewer: mid-run");
  expect(shown.seating.agents).toEqual([lens]);
  expect(shown.seating.names).toEqual({ "agent-2": "bugs-reviewer", "agent-3": "bugs-reviewer 2" });
});

test("a snapshot with no busy lanes listed has none busy", () => {
  const { busy: _, ...bare } = snapshot([]);

  expect(buildConversation(bare as Snapshot, 0, NO_CONVERSATION, LAYOUT).busy).toEqual({});
});

test("the working row under a tab shows only the agents writing into it, under All every one", () => {
  const shown = live(
    NO_CONVERSATION,
    start("agent-1", "coder"),
    start("agent-2", "bugs-reviewer", "review"),
    { type: "turn_started", agent_id: "agent-1", turn_id: "u1" },
    { type: "turn_started", agent_id: "agent-2", turn_id: "u2" },
  );
  const running = (key: string | null) =>
    listTabWorking(shown, key).map((working) => working.agent);

  expect(running(null)).toEqual(["agent-1", "agent-2"]);
  expect(running("coder")).toEqual(["agent-1"]);
  expect(running("tab:review")).toEqual(["agent-2"]);
  expect(running("planner")).toEqual([]);
});
