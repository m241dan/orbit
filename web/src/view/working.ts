import type { RunningAgent, Snapshot } from "../protocol";
import { wordWaitingOn } from "./agents";
import { type ToolCall, toolCallSummary } from "./toolCalls";
import { nameSpeaker, PLANNER } from "./transcript";
import { findOwner } from "./turns";

export const WORKING_LINES_SHOWN = 3;

const PLANNER_LANE = "planner";

export interface WorkingCall {
  readonly callId: string;
  readonly summary: string;
  readonly since: number;
}

export interface WorkingAgent {
  readonly agent: string | null;
  readonly since: number;
  readonly calls: readonly WorkingCall[];
  readonly requests: readonly string[];
}

export type Working = readonly WorkingAgent[];

export interface StartedCall {
  readonly agent: string | null;
  readonly call: ToolCall;
  readonly since: number;
}

function isMidTurn(running: RunningAgent, snapshot: Snapshot): boolean {
  return running.role !== PLANNER || snapshot.busy?.[PLANNER_LANE] === true;
}

export function midTurnAgents(snapshot: Snapshot): readonly string[] {
  return (snapshot.agents ?? [])
    .filter((running) => isMidTurn(running, snapshot))
    .map((running) => running.agent_id);
}

function latestStart(started: Readonly<Record<string, number>>, agent: string | null): number {
  return Math.max(
    ...Object.entries(started)
      .filter(([key]) => findOwner(key) === agent)
      .map(([, since]) => since),
  );
}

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

function listWorkingRequests(
  calls: readonly StartedCall[],
  agent: string | null,
): readonly string[] {
  return calls
    .filter((running) => running.agent === agent && running.call.kind === "request")
    .map(({ call }) => call.name);
}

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

export function workingLabel(
  agent: string | null,
  roles: Readonly<Record<string, string>>,
): string {
  return nameSpeaker(agent, roles) ?? PLANNER;
}

export function elapsedClock(ms: number): string {
  const whole = Math.floor(ms / 1000);
  const hours = Math.floor(whole / 3600);
  const minutes = Math.floor(whole / 60) % 60;
  const padded = (count: number) => String(count).padStart(2, "0");
  const tail = `${padded(whole % 60)}`;
  return hours > 0 ? `${hours}:${padded(minutes)}:${tail}` : `${minutes}:${tail}`;
}

export interface WorkingLine {
  readonly who: string;
  readonly call: string;
  readonly more: string;
  readonly callClock: string;
  readonly turnClock: string;
}

function describeIdle(running: WorkingAgent): string {
  const request = running.requests[0];
  return request === undefined ? "" : wordWaitingOn(request);
}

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

export interface WorkingRow {
  readonly lines: readonly WorkingLine[];
  readonly more: string | null;
}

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

/** Unlike `working` itself, changes only when the row's height does. */
export function workingLineCount(working: Working): number {
  const shown = Math.min(working.length, WORKING_LINES_SHOWN);
  return working.length > shown ? shown + 1 : shown;
}

export const WORKING_LABEL = "Working";
