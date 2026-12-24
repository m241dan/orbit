import type { EventEnvelope, RunningAgent } from "../protocol";
import { type AgentRow, readAgents, trackAgents } from "../view/agents";
import { moveWithin } from "../view/keptHighlight";

export interface AgentsPane {
  readonly rows: readonly AgentRow[];
  readonly highlighted: string | null;
}

export const NO_AGENTS_PANE: AgentsPane = { rows: [], highlighted: null };

export function readAgentsPane(agents: readonly RunningAgent[] | undefined): AgentsPane {
  return { ...NO_AGENTS_PANE, rows: readAgents(agents) };
}

export function followAgents(pane: AgentsPane, payload: EventEnvelope["payload"]): AgentsPane {
  const rows = trackAgents(pane.rows, payload);
  if (rows === pane.rows) {
    return pane;
  }
  return { ...pane, rows, highlighted: keepHighlight(pane, rows) };
}

function keepHighlight(pane: AgentsPane, rows: readonly AgentRow[]): string | null {
  const { highlighted } = pane;
  if (highlighted === null || rows.some((row) => row.agentId === highlighted)) {
    return highlighted;
  }
  const was = pane.rows.findIndex((row) => row.agentId === highlighted);
  return rows[Math.min(was, rows.length - 1)]?.agentId ?? null;
}

export function releaseAgents(pane: AgentsPane): AgentsPane {
  return pane.highlighted === null ? pane : { ...pane, highlighted: null };
}

export function moveAgentHighlight(pane: AgentsPane, by: 1 | -1): AgentsPane {
  const at = pane.rows.findIndex((row) => row.agentId === pane.highlighted);
  const index = moveWithin(at, by, pane.rows.length);
  return { ...pane, highlighted: pane.rows[index]?.agentId ?? null };
}

export function clickAgent(pane: AgentsPane, agentId: string): AgentsPane {
  return { ...pane, highlighted: agentId };
}
