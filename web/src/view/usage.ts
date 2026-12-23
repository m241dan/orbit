import type { Usage } from "../protocol";

export const NO_COST = "$0.00";

const TOKEN_UNITS: readonly [number, string][] = [
  [1_000_000, "M"],
  [1_000, "k"],
];

export function totalTokens(usage: Usage): number {
  const {
    input_tokens = 0,
    output_tokens = 0,
    cache_creation_input_tokens = 0,
    cache_read_input_tokens = 0,
  } = usage;
  return input_tokens + output_tokens + cache_creation_input_tokens + cache_read_input_tokens;
}

export function tokenText(count: number): string {
  const unit = TOKEN_UNITS.find(([size]) => count >= size);
  return unit === undefined ? String(count) : inUnit(count, unit[0]) + unit[1];
}

function inUnit(count: number, unit: number): string {
  const tenths = Math.floor((count * 10) / unit);
  if (tenths >= 100 || tenths % 10 === 0) {
    return String(Math.floor(count / unit));
  }
  return `${Math.floor(tenths / 10)}.${tenths % 10}`;
}

export function costText(usage: Usage): string {
  const { cost_usd = 0, credits = 0 } = usage;
  const dollars = cost_usd > 0 ? [`$${cost_usd.toFixed(2)}`] : [];
  const charged = credits > 0 ? [`${credits.toFixed(2)} credits`] : [];
  return [...dollars, ...charged].join(" · ");
}

export function usageLabel(usage: Usage): string {
  const tokens = totalTokens(usage);
  const cost = costText(usage) || NO_COST;
  return tokens === 0 ? cost : `${tokenText(tokens)} tok · ${cost}`;
}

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

export function addUsage(usage: Usage, more: Usage): Required<Usage> {
  return Object.fromEntries(
    USAGE_KINDS.map((kind) => [kind, (usage[kind] ?? 0) + (more[kind] ?? 0)]),
  ) as Required<Usage>;
}

export function isSpent(usage: Usage): boolean {
  return Object.values(usage).some((value) => value !== 0);
}
