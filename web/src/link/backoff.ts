/**
 * How long to wait before each attempt to reconnect: `firstMs`, doubling up to `mostMs`, each
 * cut at random by up to `jitter` of itself.
 */
export interface Backoff {
  readonly firstMs: number;
  readonly mostMs: number;
  readonly jitter: number;
}

/** Half a second at first, doubling up to ten, cut by up to half, as `orbit-tui chat`'s. */
export const BACKOFF: Backoff = { firstMs: 500, mostMs: 10_000, jitter: 0.5 };

// Capped, so hours of failures can't overflow.
const MOST_DOUBLINGS = 64;

/**
 * The wait, in milliseconds, after `failures` attempts in a row failed, `chance` a random number
 * from 0 up to 1.
 */
export function computeDelay(failures: number, chance: number, backoff: Backoff = BACKOFF): number {
  const doubled = backoff.firstMs * 2 ** Math.min(failures, MOST_DOUBLINGS);
  return Math.min(backoff.mostMs, doubled) * (1 - backoff.jitter * chance);
}
