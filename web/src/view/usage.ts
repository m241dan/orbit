/**
 * How what's spent reads, ported from `orbit.tui.view.usage` and `orbit.tui.view.common`'s
 * `token_text`: tokens and cost, shortly.
 */

import type { Usage } from "../protocol";

/** What a usage that cost nothing shows for its cost beside its tokens. */
export const NO_COST = "$0.00";

/** The units token counts are shown in, largest first. */
const TOKEN_UNITS: readonly [number, string][] = [
  [1_000_000, "M"],
  [1_000, "k"],
];

/** Every token of `usage`, of every kind. */
export function totalTokens(usage: Usage): number {
  const {
    input_tokens = 0,
    output_tokens = 0,
    cache_creation_input_tokens = 0,
    cache_read_input_tokens = 0,
  } = usage;
  return input_tokens + output_tokens + cache_creation_input_tokens + cache_read_input_tokens;
}

/**
 * `count` tokens, compact: as they are below a thousand, else in thousands (`k`) or millions
 * (`M`), rounded down, with one decimal below 10 of the unit (`1.2M`, `14k`).
 */
export function tokenText(count: number): string {
  const unit = TOKEN_UNITS.find(([size]) => count >= size);
  return unit === undefined ? String(count) : inUnit(count, unit[0]) + unit[1];
}

/** `count` in `unit`s, rounded down, with one decimal below 10 unless it's a whole one. */
function inUnit(count: number, unit: number): string {
  const tenths = Math.floor((count * 10) / unit);
  if (tenths >= 100 || tenths % 10 === 0) {
    return String(Math.floor(count / unit));
  }
  return `${Math.floor(tenths / 10)}.${tenths % 10}`;
}

/**
 * What `usage` cost, in what it has: dollars (`$1.20`), credits (`0.62 credits`) or both
 * (`$1.20 · 0.62 credits`); empty when it has neither.
 */
export function costText(usage: Usage): string {
  const { cost_usd = 0, credits = 0 } = usage;
  const dollars = cost_usd > 0 ? [`$${cost_usd.toFixed(2)}`] : [];
  const charged = credits > 0 ? [`${credits.toFixed(2)} credits`] : [];
  return [...dollars, ...charged].join(" · ");
}

/**
 * Tokens and cost, shortly: `1.2M tok · $0.84`, or just `0.62 credits` for credits with no
 * tokens, since a runtime that charges credits may not count tokens.
 */
export function usageLabel(usage: Usage): string {
  const tokens = totalTokens(usage);
  if ((usage.credits ?? 0) > 0 && tokens === 0) {
    return costText(usage);
  }
  return `${tokenText(tokens)} tok · ${costText(usage) || NO_COST}`;
}

/** The kinds of usage, each counted. */
const USAGE_KINDS: readonly (keyof Usage)[] = [
  "cache_creation_input_tokens",
  "cache_read_input_tokens",
  "cost_usd",
  "credits",
  "duration_ms",
  "input_tokens",
  "output_tokens",
  "turns",
];

/** What `usage` and `more` add up to, kind by kind, a kind either lacks counting as none. */
export function addUsage(usage: Usage, more: Usage): Required<Usage> {
  return Object.fromEntries(
    USAGE_KINDS.map((kind) => [kind, (usage[kind] ?? 0) + (more[kind] ?? 0)]),
  ) as Required<Usage>;
}

/** Whether `usage` has anything in it: tokens, cost, credits, turns or time taken. */
export function isSpent(usage: Usage): boolean {
  return Object.values(usage).some((value) => value !== 0);
}
