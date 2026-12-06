/**
 * The conversation's turns, ported from `orbit.tui.view.turns`: what each running turn said,
 * when turns and agents started, and the rule each agent's last turn drew; and what a turn
 * ending or an agent exiting draws from them. Times are milliseconds, as `Date.now()` gives them.
 */

import type { AgentExited, TurnFinished } from "../protocol";
import { type DrawnRule, finalAnswer, type TurnStep } from "./rules";

/**
 * The `steps` of each running turn and when it `started`, by turn key; when each running
 * agent's last turn, or the agent if no turn has, started (`agentSince`); and the rule `drawn`
 * for each running agent's last turn, until another starts.
 */
export interface Turns {
  readonly steps: Readonly<Record<string, readonly TurnStep[]>>;
  readonly started: Readonly<Record<string, number>>;
  readonly agentSince: Readonly<Record<string, number>>;
  readonly drawn: Readonly<Record<string, DrawnRule>>;
}

/** No turns running. */
export const NO_TURNS: Turns = { steps: {}, started: {}, agentSince: {}, drawn: {} };

/**
 * What a turn ending draws: its `answer`, by the places of its final-answer messages among its
 * messages, and the rule's `elapsed` seconds since it started, if known.
 */
export interface FinishedTurn {
  readonly answer: readonly number[];
  readonly elapsed: number | null;
}

/**
 * What an agent exiting draws: the `answers` of the turns it left open, by turn id, the rule
 * `drawn` for its last turn, if any, and `elapsed` seconds since its last turn (or it) started,
 * if known.
 */
export interface ExitedAgent {
  readonly answers: readonly (readonly [turn: string, answer: readonly number[]])[];
  readonly drawn: DrawnRule | null;
  readonly elapsed: number | null;
}

/** A turn by its agent and id: turn ids needn't be unique across agents. */
export function turnKey(agent: string | null, turn: string): string {
  return JSON.stringify([agent, turn]);
}

/** The agent a turn key names. */
function ownerOf(key: string): string | null {
  return (JSON.parse(key) as [string | null, string])[0];
}

/** `record` without `key`. */
export function without<Value>(
  record: Readonly<Record<string, Value>>,
  key: string,
): Readonly<Record<string, Value>> {
  return Object.fromEntries(Object.entries(record).filter(([each]) => each !== key));
}

/** `record` without `agent`'s turns. */
function notOf<Value>(
  record: Readonly<Record<string, Value>>,
  agent: string,
): Readonly<Record<string, Value>> {
  return Object.fromEntries(Object.entries(record).filter(([key]) => ownerOf(key) !== agent));
}

/** Seconds from `since`, if known, to `now`. */
function secondsSince(since: number | undefined, now: number): number | null {
  return since === undefined ? null : (now - since) / 1000;
}

/** `turns` with `agent` started at `now`. */
export function agentStarted(turns: Turns, agent: string, now: number): Turns {
  return { ...turns, agentSince: { ...turns.agentSince, [agent]: now } };
}

/**
 * `turns` with `agent`'s turn `turn` started at `now`: its agent's last turn, whose rule no
 * longer ends the agent's run.
 */
export function turnStarted(turns: Turns, agent: string | null, turn: string, now: number): Turns {
  const started = { ...turns.started, [turnKey(agent, turn)]: now };
  if (agent === null) {
    return { ...turns, started };
  }
  const agentSince = { ...turns.agentSince, [agent]: now };
  return { ...turns, started, agentSince, drawn: without(turns.drawn, agent) };
}

/** `turns` with `step` noted as a step of `agent`'s turn `turn`. */
export function turnOutput(
  turns: Turns,
  agent: string | null,
  turn: string,
  step: TurnStep,
): Turns {
  const key = turnKey(agent, turn);
  return { ...turns, steps: { ...turns.steps, [key]: [...(turns.steps[key] ?? []), step] } };
}

/** `turns` without `event`'s turn, which drew its rule at `now`, and what it draws. */
export function turnFinished(
  turns: Turns,
  event: TurnFinished,
  now: number,
): readonly [Turns, FinishedTurn] {
  const agent = event.agent_id ?? null;
  const key = turnKey(agent, event.turn_id);
  const finished = {
    answer: finalAnswer(turns.steps[key] ?? []),
    elapsed: secondsSince(turns.started[key], now),
  };
  const left = { ...turns, steps: without(turns.steps, key), started: without(turns.started, key) };
  if (agent === null) {
    return [left, finished];
  }
  const drawn = { ...left.drawn, [agent]: { turn: event, elapsed: finished.elapsed } };
  return [{ ...left, drawn }, finished];
}

/**
 * `turns` without `event`'s agent, which exited at `now`, and what its exit draws: a stopped or
 * crashed agent sends no `TurnFinished` for the turns it left open.
 */
export function agentExited(
  turns: Turns,
  event: AgentExited,
  now: number,
): readonly [Turns, ExitedAgent] {
  const agent = event.agent_id;
  const answers = Object.entries(turns.steps).flatMap(([key, steps]) => {
    const [owner, turn] = JSON.parse(key) as [string | null, string];
    return owner === agent ? [[turn, finalAnswer(steps)] as const] : [];
  });
  const exited = {
    answers,
    drawn: turns.drawn[agent] ?? null,
    elapsed: secondsSince(turns.agentSince[agent], now),
  };
  const left = {
    steps: notOf(turns.steps, agent),
    started: notOf(turns.started, agent),
    agentSince: without(turns.agentSince, agent),
    drawn: without(turns.drawn, agent),
  };
  return [left, exited];
}
