/**
 * The working row below the conversation, ported from `orbit.tui.view.working`: who runs right
 * now, and what they're doing. Times are milliseconds, as `Date.now()` gives them.
 */

import type { EventEnvelope, RunningAgent, Snapshot } from "../protocol";
import { toolCallSummary } from "./toolCalls";
import { PLANNER, speakerOf } from "./transcript";

/** The most running agents the row shows before summing up the rest in a `+N more` line. */
export const WORKING_LINES_SHOWN = 3;

/** The lane the planner's turns run in, busy while one runs. */
const PLANNER_LANE = "planner";

/** A tool call that started at `since` and hasn't finished, summed up in `summary`. */
export interface RunningCall {
  readonly callId: string;
  readonly summary: string;
  readonly since: number;
}

/**
 * An agent (`null` for a turn orbit ended itself, with no agent) whose turn started at `since`
 * and hasn't ended, with its unfinished `calls` in the order they started.
 */
export interface WorkingAgent {
  readonly agent: string | null;
  readonly since: number;
  readonly calls: readonly RunningCall[];
}

/** The running agents, oldest turn first. */
export type Working = readonly WorkingAgent[];

type Payload = EventEnvelope["payload"];

/** Whether `running` is mid-turn in `snapshot`: the planner's agent only while its lane is busy. */
function isMidTurn(running: RunningAgent, snapshot: Snapshot): boolean {
  return running.role !== PLANNER || snapshot.busy?.[PLANNER_LANE] === true;
}

/** The agents `snapshot` says are mid-turn, timed from `now`. */
export function workingOf(snapshot: Snapshot, now: number): Working {
  return (snapshot.agents ?? [])
    .filter((running) => isMidTurn(running, snapshot))
    .map((running) => ({ agent: running.agent_id, since: now, calls: [] }));
}

/** `working` without `agent`. */
function without(working: Working, agent: string | null): Working {
  return working.filter((running) => running.agent !== agent);
}

/** `working` with `agent`'s calls changed by `change`, if it's running. */
function withCalls(
  working: Working,
  agent: string | null,
  change: (calls: readonly RunningCall[]) => readonly RunningCall[],
): Working {
  return working.map((running) =>
    running.agent === agent ? { ...running, calls: change(running.calls) } : running,
  );
}

type Tracks = {
  readonly [Type in Payload["type"]]?: (
    working: Working,
    payload: Extract<Payload, { type: Type }>,
    now: number,
  ) => Working;
};

// What each event that changes who runs, or which of their calls, makes of them.
const TRACKS: Tracks = {
  turn_started: (working, { agent_id: agent = null }, now) => [
    ...without(working, agent),
    { agent, since: now, calls: [] },
  ],
  turn_finished: (working, { agent_id: agent = null }) => without(working, agent),
  agent_exited: (working, { agent_id: agent }) => without(working, agent),
  tool_call_started: (working, event, now) => {
    const summary = toolCallSummary(event.name, event.arguments);
    const call = { callId: event.call_id, summary, since: now };
    return withCalls(working, event.agent_id ?? null, (calls) => [...calls, call]);
  },
  tool_call_finished: (working, event) =>
    withCalls(working, event.agent_id ?? null, (calls) =>
      calls.filter((call) => call.callId !== event.call_id),
    ),
};

/** Who runs, and which of their calls, after `payload` at `now`; the very same if it's neither. */
export function workingAfter(working: Working, payload: Payload, now: number): Working {
  const track = TRACKS[payload.type] as
    | ((working: Working, payload: Payload, now: number) => Working)
    | undefined;
  return track === undefined ? working : track(working, payload, now);
}

/** Who a working line names: `planner` for the planner, else the agent's id. */
export function workingLabel(
  agent: string | null,
  roles: Readonly<Record<string, string>>,
): string {
  return speakerOf(agent, roles) ?? PLANNER;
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
 * A working line, after the spinner: its `head` naming the agent, the `call` it runs latest,
 * which the row clips to fit, and its `tail`, with how many other calls run, that call's time
 * and the turn's.
 */
export interface WorkingLine {
  readonly head: string;
  readonly call: string;
  readonly tail: string;
}

/** `running`'s line at `now`, headed by `label`. */
export function workingLine(running: WorkingAgent, label: string, now: number): WorkingLine {
  const head = `${label} · `;
  const turn = elapsedClock(now - running.since);
  const latest = running.calls.at(-1);
  if (latest === undefined) {
    return { head, call: "", tail: turn };
  }
  const others = running.calls.length - 1;
  const more = others > 0 ? ` (+${others} running)` : "";
  return {
    head,
    call: latest.summary,
    tail: `${more} ${elapsedClock(now - latest.since)} · ${turn}`,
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
