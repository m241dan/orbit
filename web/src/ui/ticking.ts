import { type Dispatch, type SetStateAction, useEffect, useMemo, useState } from "react";
import type { Clock } from "../link/clock";

/** Count the `tick` on with `setTick` after `periodMs`, as `clock` tells, while `running`. */
function useNextTick(
  clock: Clock,
  running: boolean,
  periodMs: number,
  [tick, setTick]: [number, Dispatch<SetStateAction<number>>],
): void {
  // biome-ignore lint/correctness/useExhaustiveDependencies: each tick arms the next.
  useEffect(() => {
    if (!running) {
      return;
    }
    const timer = clock.after(periodMs, () => setTick((count) => count + 1));
    return () => timer.cancel();
  }, [clock, running, periodMs, tick]);
}

/** Render again every `periodMs`, as `clock` tells, while `running`; the ticks so far. */
export function useTicking(clock: Clock, running: boolean, periodMs: number): number {
  const ticks = useState(0);
  useNextTick(clock, running, periodMs, ticks);
  return ticks[0];
}

/**
 * What `draw` makes of `clock`'s time, drawn again whenever `draw` changes and every `periodMs`
 * while `isMoving` says what it drew moves with the clock.
 */
export function useClockedDrawing<T>(
  clock: Clock,
  draw: (now: number) => T,
  isMoving: (drawn: T) => boolean,
  periodMs: number,
): T {
  const ticks = useState(0);
  const [tick] = ticks;
  // biome-ignore lint/correctness/useExhaustiveDependencies: each tick reads the clock again.
  const drawn = useMemo(() => draw(clock.now()), [draw, clock, tick]);
  useNextTick(clock, isMoving(drawn), periodMs, ticks);
  return drawn;
}
