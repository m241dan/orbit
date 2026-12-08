/**
 * The rules ending turns and agents' runs, ported from `orbit.tui.view.rules`: what each reads
 * as, when an agent's exit redraws the rule of its last turn, and which of a turn's messages are
 * its final answer.
 */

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

/** `seconds` as a turn's time reads: `42s`, `1m12s`, or `1h03m` from an hour. */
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

/** The tokens a turn read (`↑`, its input with what was cached and read) and wrote (`↓`). */
export function usageText(usage: Usage): string {
  const read =
    (usage.input_tokens ?? 0) +
    (usage.cache_creation_input_tokens ?? 0) +
    (usage.cache_read_input_tokens ?? 0);
  return `↑${tokenText(read)} ↓${tokenText(usage.output_tokens ?? 0)}`;
}

/** What a turn cost: the `time` it took, if known, and the `tokens` it read and wrote, if known. */
interface TurnCost {
  readonly time: string | null;
  readonly tokens: string | null;
}

/**
 * How long a turn took, the `usage`'s time else `elapsed` seconds if known, and its tokens when
 * it has `usage`.
 */
function turnCost(usage: Usage | null, elapsed: number | null): TurnCost {
  if (usage === null) {
    return { time: elapsed === null ? null : durationText(elapsed), tokens: null };
  }
  return { time: durationText((usage.duration_ms ?? 0) / 1000), tokens: usageText(usage) };
}

/** A rule reading `words`, then the `tokens` its turn read and wrote, if any, of `kind`. */
function showRule(words: string, tokens: string | null, kind: EntryKind): Shown {
  const text = tokens === null ? words : `${words} · ${tokens}`;
  return { text, kind, parts: { part: "rule", words, tokens } };
}

/**
 * A rule reading `label`, headed by its `speaker` if any, then its `cost`, the tokens apart;
 * `error`'s own kind.
 */
function rule(label: string, speaker: string | null, cost: TurnCost, error: boolean): Shown {
  const head = speaker === null ? label : `${speaker} ${label}`;
  const words = cost.time === null ? head : `${head} · ${cost.time}`;
  return showRule(words, cost.tokens, error ? "error_rule" : "rule");
}

/**
 * The rule ending `event`'s turn, headed by its `speaker` if any, then how long it took (the
 * usage's time, else `elapsed` seconds, if known) and its tokens when it has usage.
 */
export function turnRuleEntry(
  event: TurnFinished,
  elapsed: number | null,
  speaker: string | null,
): Shown {
  const label = TURN_END_LABELS[event.reason];
  return rule(label, speaker, turnCost(event.usage ?? null, elapsed), event.reason === "error");
}

/** The muted rule marking where the user reset the conversational `role`'s conversation. */
export function resetEntry(role: string): Shown {
  return showRule(`${role} reset`, null, "rule");
}

/** The rule drawn for an agent's last turn: the `turn`'s end, `elapsed` seconds after it began. */
export interface DrawnRule {
  readonly turn: TurnFinished;
  readonly elapsed: number | null;
}

/** The rule an agent's exit draws, either replacing the rule of its last turn or added after. */
export interface ExitRule {
  readonly shown: Shown;
  readonly replaces: boolean;
}

/**
 * What `event`'s agent exiting does to the rules ending its run, so the run ends in one: with
 * a rule `drawn` for its last turn, a `done` one turns `stopped` or `crashed` when the agent was
 * killed or crashed, and is left as it is otherwise (none); with none, a rule of its own says
 * how it exited, headed by its `speaker` if any, `elapsed` seconds after its last turn (or the
 * agent) started, if known.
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

/** What a turn's output was, in order: a message, by its entry's id, or a tool call's start. */
export type TurnStep = number | "tool";

/**
 * The entry ids of a turn's final answer, given its `steps`: its messages after its last tool
 * call. A turn that ends on a tool call has none.
 */
export function finalAnswer(steps: readonly TurnStep[]): number[] {
  return steps
    .slice(steps.lastIndexOf("tool") + 1)
    .filter((step): step is number => step !== "tool");
}
