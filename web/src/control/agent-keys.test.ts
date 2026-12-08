/** The agents pane's controller, apart from the app. */

import { type AgentsPane, NO_AGENTS_PANE, readAgentsPane } from "../state/agents";
import type { AppEvent, AppState } from "../state/app";
import { INITIAL_STATE } from "../state/app";
import { NOWHERE } from "../state/place";
import { AgentsControl, CANCEL_AGENT_KEY } from "./agent-keys";
import type { Command, Sending } from "./desk";

/** A command the controller sent, and what awaits its outcome. */
type Sent = [Command, Sending | undefined];

/** A controller recording what it dispatches and what it sends. */
function control(): { agents: AgentsControl; events: AppEvent[]; sent: Sent[] } {
  const events: AppEvent[] = [];
  const sent: Sent[] = [];
  const desk = { send: (command: Command, sending?: Sending) => sent.push([command, sending]) > 0 };
  const agents = new AgentsControl({ desk, dispatch: (event) => events.push(event) });
  return { agents, events, sent };
}

const TWO_AGENTS = readAgentsPane([
  { agent_id: "agent-1", role: "coder", task_id: "7" },
  { agent_id: "agent-2", role: "reviewer", task_id: "8" },
]);

/** A session's state with the agents pane selected, as `pane` says. */
function selected(pane: Partial<AgentsPane> = {}): AppState {
  return {
    ...INITIAL_STATE,
    place: { ...NOWHERE, workspace: "w1", session: "s1" },
    selected: "agents",
    agentsPane: { ...TWO_AGENTS, ...pane },
  };
}

/** The keys `agents` binds in `state`, with what the footer shows them by. */
function described(agents: AgentsControl, state: AppState): [string, string | undefined][] {
  return agents.keys(state).map(({ key, description }) => [key, description]);
}

/** Press each of `keys` among `agents`' keys in `state`. */
function press(agents: AgentsControl, state: AppState, ...keys: string[]): void {
  for (const key of keys) {
    const binding = agents.keys(state).find((each) => each.key === key);
    if (binding === undefined) {
      throw new Error(`Nothing binds ${key}.`);
    }
    binding.run();
  }
}

test("another window selected binds none of the pane's keys", () => {
  const { agents } = control();
  expect(agents.keys({ ...selected(), selected: "tasks" })).toEqual([]);
});

test("the selected pane binds enter alone, which activates it", () => {
  const { agents, events } = control();
  expect(described(agents, selected())).toEqual([["enter", "Activate"]]);
  press(agents, selected(), "enter");
  expect(events).toEqual([{ kind: "agentsEntered" }]);
});

test("the active pane moves, cancels and leaves", () => {
  const { agents, events } = control();
  const state = selected({ focus: "active", highlighted: "agent-2" });
  expect(described(agents, state).filter(([, description]) => description)).toEqual([
    ["c", "Cancel agent"],
    ["esc", "Leave"],
  ]);
  press(agents, state, "j", "down", "k", "up", "esc");
  expect(events).toEqual([
    { kind: "agentMoved", by: 1 },
    { kind: "agentMoved", by: 1 },
    { kind: "agentMoved", by: -1 },
    { kind: "agentMoved", by: -1 },
    { kind: "agentsEscaped" },
  ]);
});

test("c sends CancelAgent for the highlighted agent, a refusal showing in the conversation", () => {
  const { agents, events, sent } = control();
  press(agents, selected({ focus: "active", highlighted: "agent-2" }), "c");
  expect(sent.map(([command]) => command)).toEqual([{ type: "cancel_agent", agent_id: "agent-2" }]);
  sent[0]?.[1]?.why?.("No such agent: agent-2");
  expect(events).toEqual([{ kind: "refusalShown", message: "No such agent: agent-2" }]);
});

test("c with no agent highlighted cancels nothing", () => {
  const { agents, sent } = control();
  press(agents, selected({ ...NO_AGENTS_PANE, focus: "active" }), "c");
  expect(sent).toEqual([]);
});

test("a click selects the pane, or activates it on the row clicked", () => {
  const { agents, events } = control();
  agents.select();
  agents.click("agent-1");
  expect(events).toEqual([
    { kind: "windowSelected", window: "agents" },
    { kind: "agentClicked", id: "agent-1" },
  ]);
});

test("the key the cancel buttons name is the one the active pane binds to cancel", () => {
  const { agents } = control();
  const state = selected({ focus: "active", highlighted: "agent-2" });
  expect(described(agents, state)).toContainEqual([CANCEL_AGENT_KEY, "Cancel agent"]);
});
