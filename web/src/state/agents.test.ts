/** The agents pane as the user has it: its rows, its highlight kept on its agent, and moving. */

import type { EventEnvelope } from "../protocol";
import {
  type AgentsPane,
  clickAgent,
  enterAgents,
  followAgents,
  leaveAgents,
  moveAgentHighlight,
  NO_AGENTS_PANE,
  readAgentsPane,
} from "./agents";

type Payload = EventEnvelope["payload"];

/** An `AgentStarted` of agent `id` as a `role` on task `task`. */
function startAgent(id: string, role = "coder", task = "7"): Payload {
  return { type: "agent_started", agent_id: id, role, task_id: task };
}

/** An `AgentExited` of agent `id`. */
function exited(id: string): Payload {
  return { type: "agent_exited", agent_id: id, reason: "finished" };
}

/** `pane` following each of `payloads` in turn. */
function follow(pane: AgentsPane, ...payloads: Payload[]): AgentsPane {
  return payloads.reduce(followAgents, pane);
}

/** A pane of agents `agent-1` to `agent-3`, active, the second highlighted. */
function highlightSecond(): AgentsPane {
  const pane = follow(
    NO_AGENTS_PANE,
    startAgent("agent-1"),
    startAgent("agent-2"),
    startAgent("agent-3"),
  );
  return moveAgentHighlight(enterAgents(pane), 1);
}

test("a viewed session's pane lists its Snapshot's agents, left, nothing highlighted", () => {
  const pane = readAgentsPane([{ agent_id: "agent-1", role: "coder", task_id: "7" }]);
  expect(pane.rows.map((row) => row.agentId)).toEqual(["agent-1"]);
  expect([pane.focus, pane.highlighted]).toEqual(["left", null]);
});

test("entering highlights the first row, and moving stays within the rows", () => {
  const pane = enterAgents(follow(NO_AGENTS_PANE, startAgent("agent-1"), startAgent("agent-2")));
  expect([pane.focus, pane.highlighted]).toEqual(["active", "agent-1"]);
  expect(moveAgentHighlight(pane, -1).highlighted).toBe("agent-1");
  const down = moveAgentHighlight(moveAgentHighlight(pane, 1), 1);
  expect(down.highlighted).toBe("agent-2");
});

test("entering keeps the highlight where it was", () => {
  const pane = leaveAgents(highlightSecond());
  expect(pane.focus).toBe("left");
  expect(enterAgents(pane).highlighted).toBe("agent-2");
});

test("entering an empty pane highlights nothing, and moving it nothing either", () => {
  const pane = enterAgents(NO_AGENTS_PANE);
  expect(pane.highlighted).toBeNull();
  expect(moveAgentHighlight(pane, 1).highlighted).toBeNull();
});

test("moving from no highlight puts it on the first row", () => {
  const pane = follow(NO_AGENTS_PANE, startAgent("agent-1"), startAgent("agent-2"));
  expect(moveAgentHighlight(pane, 1).highlighted).toBe("agent-1");
});

test("leaving a pane already left gives the very same pane", () => {
  expect(leaveAgents(NO_AGENTS_PANE)).toBe(NO_AGENTS_PANE);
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

test("a click activates the pane on the agent clicked", () => {
  const pane = clickAgent(
    follow(NO_AGENTS_PANE, startAgent("agent-1"), startAgent("agent-2")),
    "agent-2",
  );
  expect([pane.focus, pane.highlighted]).toEqual(["active", "agent-2"]);
});
