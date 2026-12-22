/**
 * The working row below the conversation, ported from `orbit_tui.view.working`: who runs right
 * now, and what they're doing. Times are milliseconds, as `Date.now()` gives them.
 */

import type { RunningAgent, Snapshot } from "../protocol";
import { wordWaitingOn } from "./agents";
import { type ToolCall, toolCallSummary } from "./toolCalls";
import { nameSpeaker, PLANNER } from "./transcript";
import { findOwner } from "./turns";

/** The most running agents the row shows before summing up the rest in a `+N more` line. */
export const WORKING_LINES_SHOWN = 3;

/** The lane the planner's turns run in, busy while one runs. */
const PLANNER_LANE = "planner";

/** A tool call that started at `since` and hasn't finished, summed up in `summary`. */
export interface WorkingCall {
  readonly callId: string;
  readonly summary: string;
  readonly since: number;
}

/**
 * An agent (`null` for a turn orbit ended itself, with no agent) whose turn started at `since`
 * and hasn't ended, with its unfinished `calls` in the order they started, and the tools of its
 * open `requests` to orbit, in the order they were made.
 */
export interface WorkingAgent {
  readonly agent: string | null;
  readonly since: number;
  readonly calls: readonly WorkingCall[];
  readonly requests: readonly string[];
}

/** The running agents, oldest turn first. */
export type Working = readonly WorkingAgent[];

/** A call or request to orbit by `agent` still running, since `since`. */
export interface StartedCall {
  readonly agent: string | null;
  readonly call: ToolCall;
  readonly since: number;
}

/** Whether `running` is mid-turn in `snapshot`: the planner's agent only while its lane is busy. */
function isMidTurn(running: RunningAgent, snapshot: Snapshot): boolean {
  return running.role !== PLANNER || snapshot.busy?.[PLANNER_LANE] === true;
}

/** The agents `snapshot` says are mid-turn, in its order. */
export function midTurnAgents(snapshot: Snapshot): readonly string[] {
  return (snapshot.agents ?? [])
    .filter((running) => isMidTurn(running, snapshot))
    .map((running) => running.agent_id);
}

/** When `agent`'s latest running turn, among those `started` by turn key, started. */
function latestStart(started: Readonly<Record<string, number>>, agent: string | null): number {
  return Math.max(
    ...Object.entries(started)
      .filter(([key]) => findOwner(key) === agent)
      .map(([, since]) => since),
  );
}

/** `agent`'s tool calls among the `calls` running, in the order they started. */
function listWorkingCalls(
  calls: readonly StartedCall[],
  agent: string | null,
): readonly WorkingCall[] {
  return calls
    .filter((running) => running.agent === agent && running.call.kind === "tool")
    .map(({ call, since }) => ({
      callId: call.callId,
      summary: toolCallSummary(call.name, call.args, call.orbitTool),
      since,
    }));
}

/** The tools of `agent`'s requests to orbit among the `calls` running, in the order made. */
function listWorkingRequests(
  calls: readonly StartedCall[],
  agent: string | null,
): readonly string[] {
  return calls
    .filter((running) => running.agent === agent && running.call.kind === "request")
    .map(({ call }) => call.name);
}

/**
 * Who runs, oldest turn first: each agent with a running turn, among those `started` by turn
 * key, timed from its latest, with its tool calls and its requests to orbit among the `calls`
 * running.
 */
export function listWorking(
  started: Readonly<Record<string, number>>,
  calls: readonly StartedCall[],
): Working {
  const agents = [...new Set(Object.keys(started).map(findOwner))];
  return agents
    .map((agent) => ({
      agent,
      since: latestStart(started, agent),
      calls: listWorkingCalls(calls, agent),
      requests: listWorkingRequests(calls, agent),
    }))
    .toSorted((one, other) => one.since - other.since);
}

/** Who a working line names: `planner` for the planner, else the agent's id. */
export function workingLabel(
  agent: string | null,
  roles: Readonly<Record<string, string>>,
): string {
  return nameSpeaker(agent, roles) ?? PLANNER;
}

/** `ms` milliseconds as a running clock reads: `m:ss`, or `h:mm:ss` from an hour. */
export function elapsedClock(ms: number): string {
  const whole = Math.floor(ms / 1000);
  const hours = Math.floor(whole / 3600);
  const minutes = Math.floor(whole / 60) % 60;
  const padded = (count: number) => String(count).padStart(2, "0");
  const tail = `${padded(whole % 60)}`;
  return hours > 0 ? `${hours}:${padded(minutes)}:${tail}` : `${minutes}:${tail}`;
}

/**
 * A working line, after its running icon: `who` it names, the `call` it runs latest, which the
 * row clips to fit, or what it waits on with no call running, how many `more` calls run beside
 * it, that call's time, `callClock` (empty with no call), and the turn's, `turnClock`.
 */
export interface WorkingLine {
  readonly who: string;
  readonly call: string;
  readonly more: string;
  readonly callClock: string;
  readonly turnClock: string;
}

/** What `running` does with no tool call running: waits on its first open request, if any. */
function describeIdle(running: WorkingAgent): string {
  const request = running.requests[0];
  return request === undefined ? "" : wordWaitingOn(request);
}

/** `running`'s line at `now`, naming `label`. */
export function workingLine(running: WorkingAgent, label: string, now: number): WorkingLine {
  const turnClock = elapsedClock(now - running.since);
  const latest = running.calls.at(-1);
  if (latest === undefined) {
    return { who: label, call: describeIdle(running), more: "", callClock: "", turnClock };
  }
  const others = running.calls.length - 1;
  return {
    who: label,
    call: latest.summary,
    more: others > 0 ? `+${others} running` : "",
    callClock: elapsedClock(now - latest.since),
    turnClock,
  };
}

/** What the working row shows: a line per running agent, and how many more run, if any. */
export interface WorkingRow {
  readonly lines: readonly WorkingLine[];
  readonly more: string | null;
}

/**
 * The working row at `now`: a line per agent running, oldest turn first, up to
 * `WORKING_LINES_SHOWN`, then `+N more`, named by their `roles`.
 */
export function workingRow(
  working: Working,
  roles: Readonly<Record<string, string>>,
  now: number,
): WorkingRow {
  const lines = working
    .slice(0, WORKING_LINES_SHOWN)
    .map((running) => workingLine(running, workingLabel(running.agent, roles), now));
  const hidden = working.length - WORKING_LINES_SHOWN;
  return { lines, more: hidden > 0 ? `+${hidden} more` : null };
}

/**
 * How many lines the working row shows for `working`: one per agent up to
 * `WORKING_LINES_SHOWN`, and one summing up the rest. Unlike `working` itself, it changes only
 * when the row's height does.
 */
export function workingLineCount(working: Working): number {
  const shown = Math.min(working.length, WORKING_LINES_SHOWN);
  return working.length > shown ? shown + 1 : shown;
}

/** The accessible name of the working row. */
export const WORKING_LABEL = "Working";
