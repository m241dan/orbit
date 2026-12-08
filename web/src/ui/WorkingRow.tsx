import { useEffect, useState } from "react";
import type { Clock } from "../link/clock";
import { type Working, workingRow } from "../view/working";
import { Spinner } from "./Spinner";

/** How often the working row's clocks move on. */
const TICK_MS = 1000;

/**
 * The working row below the conversation: a muted line for each agent running in `working`,
 * named by their `roles`, its clocks read from `clock` each second; nothing while none runs.
 */
export function WorkingRow({
  working,
  roles,
  clock,
}: {
  readonly working: Working;
  readonly roles: Readonly<Record<string, string>>;
  readonly clock: Clock;
}) {
  const running = working.length > 0;
  const [tick, setTick] = useState(0);
  // biome-ignore lint/correctness/useExhaustiveDependencies: each tick arms the next.
  useEffect(() => {
    if (!running) {
      return;
    }
    const timer = clock.after(TICK_MS, () => setTick((count) => count + 1));
    return () => timer.cancel();
  }, [clock, running, tick]);
  if (!running) {
    return null;
  }
  const { lines, more } = workingRow(working, roles, clock.now());
  return (
    <ul className="working-rows" aria-label="Working">
      {lines.map((line, index) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: the lines are redrawn whole.
        <li key={index} className="working-line">
          <Spinner />
          <span>{line.head}</span>
          <span className="working-call">{line.call}</span>
          <span>{line.tail}</span>
        </li>
      ))}
      {more === null ? null : <li className="working-line">{more}</li>}
    </ul>
  );
}
