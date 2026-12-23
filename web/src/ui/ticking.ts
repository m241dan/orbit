import { type Dispatch, type SetStateAction, useEffect, useMemo, useState } from "react";
import type { Clock } from "../link/clock";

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

export function useTicking(clock: Clock, running: boolean, periodMs: number): number {
  const ticks = useState(0);
  useNextTick(clock, running, periodMs, ticks);
  return ticks[0];
}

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
