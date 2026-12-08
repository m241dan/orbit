/**
 * The agents pane's rows and subtitle, ported from `orbit.tui.view.agents`: the agents running
 * now, what each is doing and has cost, kept current by the Snapshot and the agent events, and
 * whether review is paused.
 */

import type { EventEnvelope, ReviewStatus, RunningAgent, Usage } from "../protocol";
import { addUsage, costText } from "./usage";

/** What the agents pane says while no agents run. */
export const NO_AGENTS_LABEL = "No agents running";
export const AGENTS_TITLE = "Agents";
/** The task id of the startup check and of planning, as `orbit.protocol` has them. */
export const STARTUP_TASK = "startup";
export const PLAN_TASK = "plan";

type Payload = EventEnvelope["payload"];

/** An unanswered call to orbit: its request's id, and the tool called. */
export interface OpenCall {
  readonly requestId: string;
  readonly tool: string;
}

/**
 * A running agent: which, in what `role`, on which task, its unanswered calls to orbit, oldest
 * first, and what its finished turns cost (`spent`).
 */
export interface AgentRow {
  readonly agentId: string;
  readonly role: string;
  readonly taskId: string;
  readonly openCalls: readonly OpenCall[];
  readonly spent: Usage;
}

/**
 * The rows of the agents a Snapshot says are running, each with its open calls and cost; none
 * where a peer left them out.
 */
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
  }));
}

/** What each agent event makes of the rows. */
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
      : [...rows, { agentId: agent_id, role, taskId: task_id, openCalls: [], spent: {} }],
  agent_exited: (rows, { agent_id }) => rows.filter((row) => row.agentId !== agent_id),
  agent_request: (rows, { agent_id, request_id, tool }) =>
    changeRow(rows, agent_id, (row) => openCall(row, request_id, tool)),
  agent_reply: (rows, { agent_id, request_id }) =>
    changeRow(rows, agent_id, (row) => ({
      ...row,
      openCalls: row.openCalls.filter((call) => call.requestId !== request_id),
    })),
  turn_finished: (rows, { agent_id, usage }) =>
    usage == null || agent_id == null
      ? rows
      : changeRow(rows, agent_id, (row) => ({ ...row, spent: addUsage(row.spent, usage) })),
};

/**
 * The running agents after `payload`: one starting added, unless it's there; one exiting
 * removed; a call opened or answered; a turn's cost added. The very same rows for any other.
 */
export function trackAgents(rows: readonly AgentRow[], payload: Payload): readonly AgentRow[] {
  const track = TRACKERS[payload.type] as
    | ((rows: readonly AgentRow[], payload: Payload) => readonly AgentRow[])
    | undefined;
  return track === undefined ? rows : track(rows, payload);
}

/** `rows` with the row of agent `agentId` changed by `change`; the very same if none changes. */
function changeRow(
  rows: readonly AgentRow[],
  agentId: string,
  change: (row: AgentRow) => AgentRow,
): readonly AgentRow[] {
  const changed = rows.map((row) => (row.agentId === agentId ? change(row) : row));
  return changed.every((row, index) => row === rows[index]) ? rows : changed;
}

/** `row` with the call `requestId` to `tool` opened, unless it's open already. */
function openCall(row: AgentRow, requestId: string, tool: string): AgentRow {
  if (row.openCalls.some((call) => call.requestId === requestId)) {
    return row;
  }
  return { ...row, openCalls: [...row.openCalls, { requestId, tool }] };
}

/**
 * `row` as a line, naming its task by its id, saying what it waits on or that it's working, and
 * ending with what its agent has cost so far once it has: `agent-3 coder · task 1 · working`.
 */
export function describeAgent(row: AgentRow): string {
  const doing = row.openCalls[0] === undefined ? "working" : `waiting on ${row.openCalls[0].tool}`;
  const cost = costText(row.spent);
  return [`${row.agentId} ${row.role}`, taskWords(row.taskId), doing, ...(cost ? [cost] : [])].join(
    " · ",
  );
}

/** How a row names the task `taskId`: the base commit, planning, or the task by its id. */
function taskWords(taskId: string): string {
  if (taskId === STARTUP_TASK) {
    return "base commit";
  }
  return taskId === PLAN_TASK ? "planning" : `task ${taskId}`;
}

/** Whether review is paused, for the agents pane's subtitle; empty when there's no review. */
export function reviewLine(status: ReviewStatus | null): string {
  if (status === null) {
    return "";
  }
  if (status.paused) {
    return "review: paused";
  }
  return `review: active${status.open_batches ? ` · ${status.open_batches} open` : ""}`;
}
