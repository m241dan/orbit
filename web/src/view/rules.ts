import type { AgentExited, TurnFinished, Usage } from "../protocol";
import type { EntryKind, Shown } from "./transcript";
import { tokenText } from "./usage";

const TURN_END_LABELS: Readonly<Record<TurnFinished["reason"], string>> = {
  completed: "done",
  cancelled: "stopped",
  max_steps: "out of steps",
  error: "error",
};

const EXIT_LABELS: Readonly<Record<AgentExited["reason"], string>> = {
  finished: "done",
  killed: "stopped",
  crashed: "crashed",
};

export function durationText(seconds: number): string {
  const whole = Math.floor(seconds);
  const hours = Math.floor(whole / 3600);
  const minutes = Math.floor(whole / 60) % 60;
  const secs = whole % 60;
  const padded = (count: number) => String(count).padStart(2, "0");
  if (hours > 0) {
    return `${hours}h${padded(minutes)}m`;
  }
  return minutes > 0 ? `${minutes}m${padded(secs)}s` : `${secs}s`;
}

export function usageText(usage: Usage): string {
  const read =
    (usage.input_tokens ?? 0) +
    (usage.cache_creation_input_tokens ?? 0) +
    (usage.cache_read_input_tokens ?? 0);
  return `↑${tokenText(read)} ↓${tokenText(usage.output_tokens ?? 0)}`;
}

interface TurnCost {
  readonly time: string | null;
  readonly tokens: string | null;
}

function turnCost(usage: Usage | null, elapsed: number | null): TurnCost {
  if (usage === null) {
    return { time: elapsed === null ? null : durationText(elapsed), tokens: null };
  }
  return { time: durationText((usage.duration_ms ?? 0) / 1000), tokens: usageText(usage) };
}

function showRule(words: string, tokens: string | null, kind: EntryKind): Shown {
  const text = tokens === null ? words : `${words} · ${tokens}`;
  return { text, kind, parts: { part: "rule", words, tokens } };
}

function rule(label: string, speaker: string | null, cost: TurnCost, error: boolean): Shown {
  const head = speaker === null ? label : `${speaker} ${label}`;
  const words = cost.time === null ? head : `${head} · ${cost.time}`;
  return showRule(words, cost.tokens, error ? "error_rule" : "rule");
}

export function turnRuleEntry(
  event: TurnFinished,
  elapsed: number | null,
  speaker: string | null,
): Shown {
  const label = TURN_END_LABELS[event.reason];
  return rule(label, speaker, turnCost(event.usage ?? null, elapsed), event.reason === "error");
}

export function resetEntry(role: string): Shown {
  return showRule(`${role} reset`, null, "rule");
}

export interface DrawnRule {
  readonly turn: TurnFinished;
  readonly elapsed: number | null;
}

export interface ExitRule {
  readonly shown: Shown;
  readonly replaces: boolean;
}

/**
 * So the agent's run ends in one rule: its last turn's, replaced when the agent was stopped or
 * crashed, else one of its own.
 */
export function exitRule(
  event: AgentExited,
  drawn: DrawnRule | null,
  elapsed: number | null,
  speaker: string | null,
): ExitRule | null {
  const label = EXIT_LABELS[event.reason];
  const crashed = event.reason === "crashed";
  if (drawn === null) {
    return { shown: rule(label, speaker, turnCost(null, elapsed), crashed), replaces: false };
  }
  if (event.reason === "finished" || drawn.turn.reason !== "completed") {
    return null;
  }
  const cost = turnCost(drawn.turn.usage ?? null, drawn.elapsed);
  return { shown: rule(label, speaker, cost, crashed), replaces: true };
}

export type TurnStep = number | "tool";

export function finalAnswer(steps: readonly TurnStep[]): number[] {
  return steps
    .slice(steps.lastIndexOf("tool") + 1)
    .filter((step): step is number => step !== "tool");
}
