import { type AgentsPane, readAgentsPane } from "../state/agents";
import type { AppEvent, AppState } from "../state/app";
import { INITIAL_STATE } from "../state/app";
import { NOWHERE } from "../state/place";
import { AgentsControl, CANCEL_AGENT_KEY } from "./agent-keys";
import type { Binding } from "./bindings";
import type { Command, Sending } from "./desk";

type Sent = [Command, Sending | undefined];

type Bindings = (state: AppState) => Binding[];

function control(): { agents: AgentsControl; events: AppEvent[]; sent: Sent[]; keys: Bindings } {
  const events: AppEvent[] = [];
  const sent: Sent[] = [];
  const shown = { state: INITIAL_STATE };
  const desk = { send: (command: Command, sending?: Sending) => sent.push([command, sending]) > 0 };
  const agents = new AgentsControl({
    desk,
    dispatch: (event) => events.push(event),
    read: () => shown.state,
  });
  const keys = (state: AppState) => {
    shown.state = state;
    return agents.keys();
  };
  return { agents, events, sent, keys };
}

const TWO_AGENTS = readAgentsPane([
  { agent_id: "agent-1", role: "coder", task_id: "7" },
  { agent_id: "agent-2", role: "reviewer", task_id: "8" },
]);

function buildViewed(pane: Partial<AgentsPane> = {}): AppState {
  return {
    ...INITIAL_STATE,
    place: { ...NOWHERE, workspace: "w1", session: "s1" },
    agentsPane: { ...TWO_AGENTS, ...pane },
  };
}

function described(keys: Bindings, state: AppState): [string, string | undefined][] {
  return keys(state).map(({ key, description }) => [key, description]);
}

function press(keys: Bindings, state: AppState, ...pressed: string[]): void {
  for (const key of pressed) {
    const binding = keys(state).find((each) => each.key === key);
    if (binding === undefined) {
      throw new Error(`Nothing binds ${key}.`);
    }
    binding.run();
  }
}

test("with no agent highlighted, the pane binds no keys", () => {
  const { keys } = control();
  expect(keys(buildViewed())).toEqual([]);
});

test("a highlight the hidden sidebar or Checks tab hides binds no keys", () => {
  const { keys } = control();
  const state = buildViewed({ highlighted: "agent-2" });
  expect(keys({ ...state, sidebar: "hidden" })).toEqual([]);
  expect(keys({ ...state, panelView: "checks" })).toEqual([]);
});

test("with an agent highlighted, the pane moves, cancels and lets go", () => {
  const { keys, events } = control();
  const state = buildViewed({ highlighted: "agent-2" });
  expect(described(keys, state).filter(([, description]) => description)).toEqual([
    ["c", "Cancel agent"],
    ["esc", "Let go"],
  ]);
  press(keys, state, "j", "down", "k", "up", "esc");
  expect(events).toEqual([
    { kind: "agentMoved", by: 1 },
    { kind: "agentMoved", by: 1 },
    { kind: "agentMoved", by: -1 },
    { kind: "agentMoved", by: -1 },
    { kind: "agentsEscaped" },
  ]);
});

test("c sends CancelAgent for the highlighted agent, a refusal showing in the conversation", () => {
  const { keys, events, sent } = control();
  press(keys, buildViewed({ highlighted: "agent-2" }), "c");
  expect(sent.map(([command]) => command)).toEqual([{ type: "cancel_agent", agent_id: "agent-2" }]);
  sent[0]?.[1]?.why?.("No such agent: agent-2");
  expect(events).toEqual([{ kind: "refusalShown", message: "No such agent: agent-2" }]);
});

test("a click on a row highlights it", () => {
  const { agents, events } = control();
  agents.click("agent-1");
  expect(events).toEqual([{ kind: "agentClicked", id: "agent-1" }]);
});

test("the key the cancel buttons name is the one the highlighted pane binds to cancel", () => {
  const { keys } = control();
  const state = buildViewed({ highlighted: "agent-2" });
  expect(described(keys, state)).toContainEqual([CANCEL_AGENT_KEY, "Cancel agent"]);
});
