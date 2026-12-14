/** The agents pane: its rows, tracked from the Snapshot and the agent events, how each reads, and the review line. */

import type { AgentContainer, EventEnvelope, RunningAgent } from "../protocol";
import {
  type AgentRow,
  describeAgentWork,
  findAgentTask,
  PLAN_TASK,
  readAgents,
  reviewLine,
  STARTUP_TASK,
  trackAgents,
  wordCancelAgent,
  wordContainer,
} from "./agents";
import { costText } from "./usage";

type Payload = EventEnvelope["payload"];

/** The rows `payloads` leave, tracked one after another from `rows`. */
function trackAll(rows: readonly AgentRow[], ...payloads: Payload[]): readonly AgentRow[] {
  return payloads.reduce(trackAgents, rows);
}

/** A row of agent `agentId` in `role` on task `taskId`, with no open calls and no cost. */
function row(agentId: string, role: string, taskId: string): AgentRow {
  return { agentId, role, taskId, openCalls: [], spent: {}, container: null };
}

test("agents are tracked from their events", () => {
  const rows = trackAll(
    [],
    { type: "agent_started", agent_id: "agent-1", role: "coder", task_id: "1" },
    { type: "agent_started", agent_id: "agent-2", role: "reviewer", task_id: "2" },
    {
      type: "agent_request",
      agent_id: "agent-1",
      request_id: "r",
      tool: "complete_task",
      arguments: {},
    },
  );
  expect(rows).toEqual([
    { ...row("agent-1", "coder", "1"), openCalls: [{ requestId: "r", tool: "complete_task" }] },
    row("agent-2", "reviewer", "2"),
  ]);
  const answered = trackAll(rows, {
    type: "agent_reply",
    agent_id: "agent-1",
    request_id: "r",
    text: "ok",
  });
  expect(answered[0]?.openCalls).toEqual([]);
  const exited = trackAll(answered, {
    type: "agent_exited",
    agent_id: "agent-2",
    reason: "finished",
  });
  expect(exited.map((each) => each.agentId)).toEqual(["agent-1"]);
});

test("an event that isn't an agent's leaves the very same rows", () => {
  const rows = [row("agent-1", "coder", "1")];
  expect(trackAgents(rows, { type: "notice", message: "x" })).toBe(rows);
});

test("a repeated start leaves the very same rows", () => {
  const rows = [row("agent-1", "coder", "1")];
  const started: Payload = {
    type: "agent_started",
    agent_id: "agent-1",
    role: "coder",
    task_id: "1",
  };
  expect(trackAgents(rows, started)).toBe(rows);
});

test("a repeated request leaves the very same rows", () => {
  const request: Payload = {
    type: "agent_request",
    agent_id: "agent-1",
    request_id: "r",
    tool: "get_task",
    arguments: {},
  };
  const rows = trackAgents([row("agent-1", "coder", "1")], request);
  expect(trackAgents(rows, request)).toBe(rows);
});

test("a call by an agent not listed leaves the very same rows", () => {
  const rows = [row("agent-1", "coder", "1")];
  const reply: Payload = { type: "agent_reply", agent_id: "agent-9", request_id: "r", text: "ok" };
  expect(trackAgents(rows, reply)).toBe(rows);
});

test("a Snapshot's agents become rows with their open calls and cost", () => {
  const agents: RunningAgent[] = [
    {
      agent_id: "agent-1",
      role: "coder",
      task_id: "1",
      open_requests: [{ request_id: "r", tool: "get_task" }],
      spent: { cost_usd: 0.4 },
    },
    { agent_id: "agent-2", role: "reviewer", task_id: "2" },
  ];
  expect(readAgents(agents)).toEqual([
    {
      ...row("agent-1", "coder", "1"),
      openCalls: [{ requestId: "r", tool: "get_task" }],
      spent: { cost_usd: 0.4 },
    },
    row("agent-2", "reviewer", "2"),
  ]);
});

test("a finished turn adds its cost to its agent's row", () => {
  const [agent] = readAgents([
    { agent_id: "agent-3", role: "coder", task_id: "1", spent: { cost_usd: 0.4 } },
  ]);
  const rows = trackAll([agent as AgentRow, row("agent-4", "coder", "2")], {
    type: "turn_finished",
    turn_id: "t",
    reason: "completed",
    agent_id: "agent-3",
    usage: { cost_usd: 0.2 },
  });
  expect(rows.map((each) => costText(each.spent))).toEqual(["$0.60", ""]);
});

test.each<[string, Payload]>([
  [
    "without a cost",
    { type: "turn_finished", turn_id: "t", reason: "completed", agent_id: "agent-1" },
  ],
  [
    "of no agent",
    { type: "turn_finished", turn_id: "t", reason: "completed", usage: { cost_usd: 1 } },
  ],
])("a finished turn %s leaves the very same rows", (_name, turn) => {
  const rows = [row("agent-1", "coder", "1")];
  expect(trackAgents(rows, turn)).toBe(rows);
});

test("an agent line names its earliest open call", () => {
  const waiting = {
    ...row("agent-1", "coder", "1"),
    openCalls: [
      { requestId: "a", tool: "get_task" },
      { requestId: "b", tool: "complete_task" },
    ],
  };
  expect(describeAgentWork(waiting)).toBe("coder · task 1 · waiting on get_task");
});

test.each([
  [STARTUP_TASK, "checker · base commit · working"],
  [PLAN_TASK, "checker · planning · working"],
  ["7", "checker · task 7 · working"],
])("an agent on task %s reads %s", (taskId, line) => {
  expect(describeAgentWork(row("startup-check", "checker", taskId))).toBe(line);
});

test.each([
  ["agent-1", "task 1"],
  ["agent-2", "planning"],
  ["agent-9", null],
  [null, null],
])("agent %j's task is named %j", (agentId, words) => {
  const rows = [row("agent-1", "coder", "1"), row("agent-2", "planner", PLAN_TASK)];

  expect(findAgentTask(rows, agentId)).toBe(words);
});

test("a Snapshot that leaves its agents out gives no rows", () => {
  expect(readAgents(undefined)).toEqual([]);
});

test.each<[string, Parameters<typeof reviewLine>[0], string]>([
  ["no review", null, ""],
  ["active review", { type: "review_status", paused: false, open_batches: 0 }, "review: active"],
  [
    "active review with open batches",
    { type: "review_status", paused: false, open_batches: 2 },
    "review: active · 2 open",
  ],
  ["paused review", { type: "review_status", paused: true, open_batches: 1 }, "review: paused"],
])("the review line says so for %s", (_, status, line) => {
  expect(reviewLine(status)).toBe(line);
});

test("a row's cancel button is named for its agent", () => {
  expect(wordCancelAgent("agent-3")).toBe("Cancel agent-3");
});

const CONTAINER: AgentContainer = {
  container_id: "0123456789abcdef0123",
  digest: "sha256:5a1ce0123456789abcdef",
};

test("a turn starting in a container shows it on its agent's row until the turn ends", () => {
  const rows = [row("agent-1", "coder", "1"), row("agent-2", "coder", "2")];
  const started = trackAll(rows, {
    type: "turn_started",
    turn_id: "t",
    agent_id: "agent-1",
    container: CONTAINER,
  });
  expect(started.map((each) => each.container)).toEqual([CONTAINER, null]);
  const ended = trackAll(started, {
    type: "turn_finished",
    turn_id: "t",
    reason: "completed",
    agent_id: "agent-1",
  });
  expect(ended).toEqual(rows);
});

test.each<[string, Payload]>([
  ["on the host", { type: "turn_started", turn_id: "t", agent_id: "agent-1" }],
  ["of no agent", { type: "turn_started", turn_id: "t", container: CONTAINER }],
])("a turn starting %s leaves the very same rows", (_name, turn) => {
  const rows = [row("agent-1", "coder", "1")];
  expect(trackAgents(rows, turn)).toBe(rows);
});

test("a Snapshot's agent shows the container its turn runs in", () => {
  const [agent] = readAgents([
    { agent_id: "agent-1", role: "coder", task_id: "1", container: CONTAINER },
  ]);
  expect(agent?.container).toEqual(CONTAINER);
});

test("an agent line names its container by short ids", () => {
  expect(describeAgentWork({ ...row("agent-1", "coder", "4"), container: CONTAINER })).toBe(
    "coder · task 4 · working · container 0123456789ab from sha256:5a1ce0123456",
  );
});

test("a digest without an algorithm is cut short as it is", () => {
  expect(wordContainer({ container_id: "c1", digest: "5a1ce0123456789abcdef" })).toBe(
    "container c1 from 5a1ce0123456",
  );
});
