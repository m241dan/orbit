/**
 * The agents pane as the user has it, as the TUI's `AgentsPane` keeps it: the agents running,
 * whether it's active, and the agent highlighted, which stays on its agent as rows come and go.
 */

import type { EventEnvelope, RunningAgent } from "../protocol";
import { type AgentRow, readAgents, trackAgents } from "../view/agents";
import type { Focus } from "../view/browsing";

/**
 * The agents pane: the `rows` of the agents running, its `focus`, active while `j`/`k` move its
 * highlight, and the id of the agent `highlighted`, if any.
 */
export interface AgentsPane {
  readonly rows: readonly AgentRow[];
  readonly focus: Focus;
  readonly highlighted: string | null;
}

/** The agents pane before any session is viewed: no agents, left, nothing highlighted. */
export const NO_AGENTS_PANE: AgentsPane = { rows: [], focus: "left", highlighted: null };

/** The agents pane of a session just viewed, listing the `agents` its Snapshot says run. */
export function readAgentsPane(agents: readonly RunningAgent[] | undefined): AgentsPane {
  return { ...NO_AGENTS_PANE, rows: readAgents(agents) };
}

/**
 * `pane` following `payload`, the highlight kept on its agent, or moved to the nearest row when
 * its agent exits; the very same when its rows don't change.
 */
export function followAgents(pane: AgentsPane, payload: EventEnvelope["payload"]): AgentsPane {
  const rows = trackAgents(pane.rows, payload);
  if (rows === pane.rows) {
    return pane;
  }
  return { ...pane, rows, highlighted: keepHighlight(pane, rows) };
}

/** The agent highlighted among `rows`: `pane`'s, if it still runs, else the nearest row's. */
function keepHighlight(pane: AgentsPane, rows: readonly AgentRow[]): string | null {
  const { highlighted } = pane;
  if (highlighted === null || rows.some((row) => row.agentId === highlighted)) {
    return highlighted;
  }
  const was = pane.rows.findIndex((row) => row.agentId === highlighted);
  return rows[Math.min(was, rows.length - 1)]?.agentId ?? null;
}

/** `pane` activated, the highlight where it was, else on the first row, if any. */
export function enterAgents(pane: AgentsPane): AgentsPane {
  return {
    ...pane,
    focus: "active",
    highlighted: pane.highlighted ?? pane.rows[0]?.agentId ?? null,
  };
}

/** `pane` left, as it is when it isn't active; the very same if it's left already. */
export function leaveAgents(pane: AgentsPane): AgentsPane {
  return pane.focus === "left" ? pane : { ...pane, focus: "left" };
}

/** `pane` with its highlight moved `by` rows, kept within them; on the first row from none. */
export function moveAgentHighlight(pane: AgentsPane, by: 1 | -1): AgentsPane {
  const at = pane.rows.findIndex((row) => row.agentId === pane.highlighted);
  const index = at === -1 ? 0 : Math.max(0, Math.min(at + by, pane.rows.length - 1));
  return { ...pane, highlighted: pane.rows[index]?.agentId ?? null };
}

/** `pane` activated with the agent `agentId` highlighted, as a click on its row does. */
export function clickAgent(pane: AgentsPane, agentId: string): AgentsPane {
  return { ...pane, focus: "active", highlighted: agentId };
}
