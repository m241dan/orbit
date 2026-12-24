import type { EventEnvelope } from "../protocol";
import {
  type AgentsPane,
  clickAgent,
  followAgents,
  moveAgentHighlight,
  NO_AGENTS_PANE,
  readAgentsPane,
  releaseAgents,
} from "./agents";

type Payload = EventEnvelope["payload"];

function startAgent(id: string, role = "coder", task = "7"): Payload {
  return { type: "agent_started", agent_id: id, role, task_id: task };
}

function exited(id: string): Payload {
  return { type: "agent_exited", agent_id: id, reason: "finished" };
}

function follow(pane: AgentsPane, ...payloads: Payload[]): AgentsPane {
  return payloads.reduce(followAgents, pane);
}

function highlightSecond(): AgentsPane {
  const pane = follow(
    NO_AGENTS_PANE,
    startAgent("agent-1"),
    startAgent("agent-2"),
    startAgent("agent-3"),
  );
  return clickAgent(pane, "agent-2");
}

test("a viewed session's pane lists its Snapshot's agents, nothing highlighted", () => {
  const pane = readAgentsPane([{ agent_id: "agent-1", role: "coder", task_id: "7" }]);
  expect(pane.rows.map((row) => row.agentId)).toEqual(["agent-1"]);
  expect(pane.highlighted).toBeNull();
});

test("moving stays within the rows", () => {
  const pane = clickAgent(
    follow(NO_AGENTS_PANE, startAgent("agent-1"), startAgent("agent-2")),
    "agent-1",
  );
  expect(moveAgentHighlight(pane, -1).highlighted).toBe("agent-1");
  const down = moveAgentHighlight(moveAgentHighlight(pane, 1), 1);
  expect(down.highlighted).toBe("agent-2");
});

test("moving in an empty pane highlights nothing", () => {
  expect(moveAgentHighlight(NO_AGENTS_PANE, 1).highlighted).toBeNull();
});

test("moving from no highlight puts it on the first row", () => {
  const pane = follow(NO_AGENTS_PANE, startAgent("agent-1"), startAgent("agent-2"));
  expect(moveAgentHighlight(pane, 1).highlighted).toBe("agent-1");
});

test("releasing clears the highlight, keeping the rows", () => {
  const pane = releaseAgents(highlightSecond());
  expect(pane.highlighted).toBeNull();
  expect(pane.rows).toHaveLength(3);
});

test("releasing a pane highlighting nothing gives the very same pane", () => {
  expect(releaseAgents(NO_AGENTS_PANE)).toBe(NO_AGENTS_PANE);
});

test("the highlight stays on its agent as one above it exits", () => {
  const pane = follow(highlightSecond(), exited("agent-1"), startAgent("agent-4"));
  expect(pane.highlighted).toBe("agent-2");
});

test("the highlight moves to the nearest row when its agent exits", () => {
  const last = moveAgentHighlight(highlightSecond(), 1);
  expect(follow(last, exited("agent-3")).highlighted).toBe("agent-2");
  expect(follow(highlightSecond(), exited("agent-2")).highlighted).toBe("agent-3");
});

test("a new agent isn't highlighted once every row has gone", () => {
  const pane = follow(highlightSecond(), exited("agent-1"), exited("agent-2"), exited("agent-3"));
  expect(pane.highlighted).toBeNull();
  expect(follow(pane, startAgent("agent-4")).highlighted).toBeNull();
});

test("an event leaving the rows as they are gives the very same pane", () => {
  const pane = highlightSecond();
  expect(followAgents(pane, { type: "notice", message: "x" })).toBe(pane);
});

test("a click highlights the agent clicked", () => {
  const pane = clickAgent(
    follow(NO_AGENTS_PANE, startAgent("agent-1"), startAgent("agent-2")),
    "agent-2",
  );
  expect(pane.highlighted).toBe("agent-2");
});
