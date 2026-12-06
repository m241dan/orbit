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
 * What a turn ending draws: its `answer`, by the entry ids of its final-answer messages, and the rule's `elapsed` seconds since it started, if known.
 */
export interface FinishedTurn {
  readonly answer: readonly number[];
  readonly elapsed: number | null;
}

/**
 * What an agent exiting draws: the `answers` of the turns it left open, as entry ids by turn id,
 * the rule `drawn` for its last turn, if any, and `elapsed` seconds since its last turn (or it)
 * started, if known.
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
export function findOwner(key: string): string | null {
  return (JSON.parse(key) as [string | null, string])[0];
}

/** `record` without `key`. */
export function without<Value>(
  record: Readonly<Record<string, Value>>,
  key: string,
): Readonly<Record<string, Value>> {
  return Object.fromEntries(Object.entries(record).filter(([each]) => each !== key));
}

/**
 * The id of a turn a Snapshot says its agent is running though its transcript holds no open
 * turn of that agent: it's seeded, and gives way to the agent's next turn starting or finishing.
 */
const SEEDED_TURN = "";

/** `record` without `agent`'s turns. */
function dropAgentTurns<Value>(
  record: Readonly<Record<string, Value>>,
  agent: string | null,
): Readonly<Record<string, Value>> {
  return Object.fromEntries(Object.entries(record).filter(([key]) => findOwner(key) !== agent));
}

/** Seconds from `since`, if known, to `now`. */
function secondsSince(since: number | undefined, now: number): number | null {
  return since === undefined ? null : (now - since) / 1000;
}

/** `started` without `agent`'s seeded turn. */
function dropSeededTurn(
  started: Readonly<Record<string, number>>,
  agent: string | null,
): Readonly<Record<string, number>> {
  return without(started, turnKey(agent, SEEDED_TURN));
}

/**
 * `turns` running only the turns of `agents`, in their order, as a Snapshot says they run at
 * `now`: each of them without an open turn seeded with one started at `now`.
 */
export function turnsRunning(turns: Turns, agents: readonly string[], now: number): Turns {
  const started = agents.flatMap((agent) => {
    const own = Object.entries(turns.started).filter(([key]) => findOwner(key) === agent);
    return own.length > 0 ? own : [[turnKey(agent, SEEDED_TURN), now] as const];
  });
  return { ...turns, started: Object.fromEntries(started) };
}

/** `turns` with `agent` started at `now`. */
export function startAgent(turns: Turns, agent: string, now: number): Turns {
  return { ...turns, agentSince: { ...turns.agentSince, [agent]: now } };
}

/**
 * `turns` with `agent`'s turn `turn` started at `now`: its agent's last turn, whose rule no
 * longer ends the agent's run, and its only running one, since a cancelled or failed turn sends
 * no `TurnFinished`.
 */
export function startTurn(turns: Turns, agent: string | null, turn: string, now: number): Turns {
  const started = { ...dropAgentTurns(turns.started, agent), [turnKey(agent, turn)]: now };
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
export function finishTurn(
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
  const started = without(dropSeededTurn(turns.started, agent), key);
  const left = { ...turns, steps: without(turns.steps, key), started };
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
export function exitAgent(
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
    steps: dropAgentTurns(turns.steps, agent),
    started: dropAgentTurns(turns.started, agent),
    agentSince: without(turns.agentSince, agent),
    drawn: without(turns.drawn, agent),
  };
  return [left, exited];
}
