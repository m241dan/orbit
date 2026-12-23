export interface Backoff {
  readonly firstMs: number;
  readonly mostMs: number;
  readonly jitter: number;
}

export const BACKOFF: Backoff = { firstMs: 500, mostMs: 10_000, jitter: 0.5 };

const MOST_DOUBLINGS = 64;

export function computeDelay(failures: number, chance: number, backoff: Backoff = BACKOFF): number {
  const doubled = backoff.firstMs * 2 ** Math.min(failures, MOST_DOUBLINGS);
  return Math.min(backoff.mostMs, doubled) * (1 - backoff.jitter * chance);
}
