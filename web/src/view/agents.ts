import type { AgentContainer, EventEnvelope, ReviewStatus, RunningAgent, Usage } from "../protocol";
import { addUsage } from "./usage";

export const NO_AGENTS_LABEL = "No agents running";
export const AGENTS_TITLE = "Agents";
export const CANCEL_LABEL = "Cancel";
export const STARTUP_TASK = "startup";
export const PLAN_TASK = "plan";
export const SHORT_ID = 12;

type Payload = EventEnvelope["payload"];

export interface OpenCall {
  readonly requestId: string;
  readonly tool: string;
}

export interface AgentRow {
  readonly agentId: string;
  readonly role: string;
  readonly taskId: string;
  readonly openCalls: readonly OpenCall[];
  readonly spent: Usage;
  readonly container: AgentContainer | null;
}

export function readAgents(agents: readonly RunningAgent[] | undefined): AgentRow[] {
  return (agents ?? []).map((agent) => ({
    agentId: agent.agent_id,
    role: agent.role,
    taskId: agent.task_id,
    openCalls: (agent.open_requests ?? []).map(({ request_id, tool }) => ({
      requestId: request_id,
      tool,
    })),
    spent: agent.spent ?? {},
    container: agent.container ?? null,
  }));
}

type Trackers = {
  readonly [Type in Payload["type"]]?: (
    rows: readonly AgentRow[],
    payload: Extract<Payload, { type: Type }>,
  ) => readonly AgentRow[];
};

const TRACKERS: Trackers = {
  agent_started: (rows, { agent_id, role, task_id }) =>
    rows.some((row) => row.agentId === agent_id)
      ? rows
      : [
          ...rows,
          { agentId: agent_id, role, taskId: task_id, openCalls: [], spent: {}, container: null },
        ],
  agent_exited: (rows, { agent_id }) => rows.filter((row) => row.agentId !== agent_id),
  agent_request: (rows, { agent_id, request_id, tool }) =>
    changeRow(rows, agent_id, (row) => openCall(row, request_id, tool)),
  agent_reply: (rows, { agent_id, request_id }) =>
    changeRow(rows, agent_id, (row) => ({
      ...row,
      openCalls: row.openCalls.filter((call) => call.requestId !== request_id),
    })),
  turn_started: (rows, { agent_id, container }) =>
    agent_id == null ? rows : changeRow(rows, agent_id, (row) => enterContainer(row, container)),
  turn_finished: (rows, { agent_id, usage }) =>
    agent_id == null
      ? rows
      : changeRow(rows, agent_id, (row) => endTurn(enterContainer(row, null), usage)),
};

function enterContainer(row: AgentRow, container: AgentContainer | null | undefined): AgentRow {
  const entered = container ?? null;
  return row.container === entered ? row : { ...row, container: entered };
}

function endTurn(row: AgentRow, usage: Usage | null | undefined): AgentRow {
  return usage == null ? row : { ...row, spent: addUsage(row.spent, usage) };
}

/** The very same rows for a payload that changes none, as callers compare them by identity. */
export function trackAgents(rows: readonly AgentRow[], payload: Payload): readonly AgentRow[] {
  const track = TRACKERS[payload.type] as
    | ((rows: readonly AgentRow[], payload: Payload) => readonly AgentRow[])
    | undefined;
  return track === undefined ? rows : track(rows, payload);
}

function changeRow(
  rows: readonly AgentRow[],
  agentId: string,
  change: (row: AgentRow) => AgentRow,
): readonly AgentRow[] {
  const changed = rows.map((row) => (row.agentId === agentId ? change(row) : row));
  return changed.every((row, index) => row === rows[index]) ? rows : changed;
}

function openCall(row: AgentRow, requestId: string, tool: string): AgentRow {
  if (row.openCalls.some((call) => call.requestId === requestId)) {
    return row;
  }
  return { ...row, openCalls: [...row.openCalls, { requestId, tool }] };
}

export function describeAgentWork(row: AgentRow): string {
  const doing = row.openCalls[0] === undefined ? "working" : wordWaitingOn(row.openCalls[0].tool);
  const container = row.container === null ? [] : [wordContainer(row.container)];
  return [row.role, wordTask(row.taskId), doing, ...container].join(" · ");
}

export function wordContainer(container: AgentContainer): string {
  const at = container.digest.lastIndexOf(":");
  const algorithm = container.digest.slice(0, at + 1);
  const digest = `${algorithm}${container.digest.slice(at + 1, at + 1 + SHORT_ID)}`;
  return `container ${container.container_id.slice(0, SHORT_ID)} from ${digest}`;
}

export function wordWaitingOn(tool: string): string {
  return `waiting on ${tool}`;
}

export function findAgentTask(rows: readonly AgentRow[], agentId: string | null): string | null {
  const row = rows.find((each) => each.agentId === agentId);
  return row === undefined ? null : wordTask(row.taskId);
}

function wordTask(taskId: string): string {
  if (taskId === STARTUP_TASK) {
    return "base commit";
  }
  return taskId === PLAN_TASK ? "planning" : `task ${taskId}`;
}

export function reviewLine(status: ReviewStatus | null): string {
  if (status === null) {
    return "";
  }
  if (status.paused) {
    return "review: paused";
  }
  return `review: active${status.open_batches ? ` · ${status.open_batches} open` : ""}`;
}

export function wordCancelAgent(agentId: string): string {
  return `${CANCEL_LABEL} ${agentId}`;
}
