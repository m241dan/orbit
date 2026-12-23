import type { AgentExited, TurnFinished } from "../protocol";
import { type DrawnRule, finalAnswer, type TurnStep } from "./rules";

export interface Turns {
  readonly steps: Readonly<Record<string, readonly TurnStep[]>>;
  readonly started: Readonly<Record<string, number>>;
  readonly agentSince: Readonly<Record<string, number>>;
  readonly drawn: Readonly<Record<string, DrawnRule>>;
}

export const NO_TURNS: Turns = { steps: {}, started: {}, agentSince: {}, drawn: {} };

export interface FinishedTurn {
  readonly answer: readonly number[];
  readonly elapsed: number | null;
}

export interface ExitedAgent {
  readonly answers: readonly (readonly [turn: string, answer: readonly number[]])[];
  readonly drawn: DrawnRule | null;
  readonly elapsed: number | null;
}

/** Turn ids needn't be unique across agents. */
export function turnKey(agent: string | null, turn: string): string {
  return JSON.stringify([agent, turn]);
}

export function findOwner(key: string): string | null {
  return (JSON.parse(key) as [string | null, string])[0];
}

export function without<Value>(
  record: Readonly<Record<string, Value>>,
  key: string,
): Readonly<Record<string, Value>> {
  return Object.fromEntries(Object.entries(record).filter(([each]) => each !== key));
}

const SEEDED_TURN = "";

function dropAgentTurns<Value>(
  record: Readonly<Record<string, Value>>,
  agent: string | null,
): Readonly<Record<string, Value>> {
  return Object.fromEntries(Object.entries(record).filter(([key]) => findOwner(key) !== agent));
}

function secondsSince(since: number | undefined, now: number): number | null {
  return since === undefined ? null : (now - since) / 1000;
}

function dropSeededTurn(
  started: Readonly<Record<string, number>>,
  agent: string | null,
): Readonly<Record<string, number>> {
  return without(started, turnKey(agent, SEEDED_TURN));
}

export function turnsRunning(turns: Turns, agents: readonly string[], now: number): Turns {
  const started = agents.flatMap((agent) => {
    const own = Object.entries(turns.started).filter(([key]) => findOwner(key) === agent);
    return own.length > 0 ? own : [[turnKey(agent, SEEDED_TURN), now] as const];
  });
  return { ...turns, started: Object.fromEntries(started) };
}

export function startAgent(turns: Turns, agent: string, now: number): Turns {
  return { ...turns, agentSince: { ...turns.agentSince, [agent]: now } };
}

/** Drops `agent`'s other turns, as a cancelled or failed turn sends no `TurnFinished`. */
export function startTurn(turns: Turns, agent: string | null, turn: string, now: number): Turns {
  const started = { ...dropAgentTurns(turns.started, agent), [turnKey(agent, turn)]: now };
  if (agent === null) {
    return { ...turns, started };
  }
  const agentSince = { ...turns.agentSince, [agent]: now };
  return { ...turns, started, agentSince, drawn: without(turns.drawn, agent) };
}

export function turnOutput(
  turns: Turns,
  agent: string | null,
  turn: string,
  step: TurnStep,
): Turns {
  const key = turnKey(agent, turn);
  return { ...turns, steps: { ...turns.steps, [key]: [...(turns.steps[key] ?? []), step] } };
}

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

/** A stopped or crashed agent sends no `TurnFinished` for the turns it left open. */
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
