/**
 * The agents pane's rows and subtitle, ported from `orbit.tui.view.agents`: the agents running
 * now, what each is doing and has cost, kept current by the Snapshot and the agent events, and
 * whether review is paused.
 */

import type { AgentContainer, EventEnvelope, ReviewStatus, RunningAgent, Usage } from "../protocol";
import { addUsage } from "./usage";

/** What the agents pane says while no agents run. */
export const NO_AGENTS_LABEL = "No agents running";
export const AGENTS_TITLE = "Agents";
/** What a row's cancel button does, as `c` does. */
export const CANCEL_LABEL = "Cancel";
/** The task id of a named set's run and of planning, as `orbit.protocol` has them. */
export const STARTUP_TASK = "startup";
export const PLAN_TASK = "plan";
/**
 * How many characters of a container's id, and of its image's digest after its algorithm, a row
 * shows, as Podman's short ids do.
 */
export const SHORT_ID = 12;

type Payload = EventEnvelope["payload"];

/** An unanswered call to orbit: its request's id, and the tool called. */
export interface OpenCall {
  readonly requestId: string;
  readonly tool: string;
}

/**
 * A running agent: which, in what `role`, on which task, its unanswered calls to orbit, oldest
 * first, what its finished turns cost (`spent`), and the `container` its turn runs in, while one
 * does.
 */
export interface AgentRow {
  readonly agentId: string;
  readonly role: string;
  readonly taskId: string;
  readonly openCalls: readonly OpenCall[];
  readonly spent: Usage;
  readonly container: AgentContainer | null;
}

/**
 * The rows of the agents a Snapshot says are running, each with its open calls, cost and
 * container; none where a peer left them out.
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
    container: agent.container ?? null,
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

/** `row` with its turn in `container`, none for none; the very same if that's its own. */
function enterContainer(row: AgentRow, container: AgentContainer | null | undefined): AgentRow {
  const entered = container ?? null;
  return row.container === entered ? row : { ...row, container: entered };
}

/** `row` with what its ended turn cost, `usage`, added; the very same without one. */
function endTurn(row: AgentRow, usage: Usage | null | undefined): AgentRow {
  return usage == null ? row : { ...row, spent: addUsage(row.spent, usage) };
}

/**
 * The running agents after `payload`: one starting added, unless it's there; one exiting
 * removed; a call opened or answered; a turn's container entered as it starts and left as it
 * ends, its cost added. The very same rows for any other.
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
 * What `row`'s agent is doing, after its id: its role, its task by its id, what it waits on or
 * that it's working, and the container its turn runs in, if one does: `coder · task 1 · working`.
 */
export function describeAgentWork(row: AgentRow): string {
  const doing = row.openCalls[0] === undefined ? "working" : wordWaitingOn(row.openCalls[0].tool);
  const container = row.container === null ? [] : [wordContainer(row.container)];
  return [row.role, wordTask(row.taskId), doing, ...container].join(" · ");
}

/**
 * How a row names `container`: by the first `SHORT_ID` characters of its id, and of its image's
 * digest after its algorithm, `container 0123456789ab from sha256:5a1ce0123456`.
 */
export function wordContainer(container: AgentContainer): string {
  const at = container.digest.lastIndexOf(":");
  const algorithm = container.digest.slice(0, at + 1);
  const digest = `${algorithm}${container.digest.slice(at + 1, at + 1 + SHORT_ID)}`;
  return `container ${container.container_id.slice(0, SHORT_ID)} from ${digest}`;
}

/** What an agent with an open request to orbit's `tool` is doing: `waiting on complete_task`. */
export function wordWaitingOn(tool: string): string {
  return `waiting on ${tool}`;
}

/**
 * How the agent `agentId` among `rows` names its task, as its row does; `null` when it isn't
 * among them, as once it's exited.
 */
export function findAgentTask(rows: readonly AgentRow[], agentId: string | null): string | null {
  const row = rows.find((each) => each.agentId === agentId);
  return row === undefined ? null : wordTask(row.taskId);
}

/** How a row names the task `taskId`: the base commit, planning, or the task by its id. */
function wordTask(taskId: string): string {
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

/** The accessible name of the button cancelling the agent `agentId`. */
export function wordCancelAgent(agentId: string): string {
  return `${CANCEL_LABEL} ${agentId}`;
}
