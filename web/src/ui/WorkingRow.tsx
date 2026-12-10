import { useEffect, useState } from "react";
import type { Clock } from "../link/clock";
import { WORKING_LABEL, type Working, workingRow } from "../view/working";
import { StatusIcon } from "./StatusIcon";

/** How often the working row's clocks move on. */
const TICK_MS = 1000;

/**
 * The working strip above the prompt: a line for each agent running in `working`, its running
 * icon, its name, by their `roles`, in bold, what it runs and its clocks, read from `clock` each
 * second, the call's and the turn's in columns of their own, so lines with one time and lines
 * with two line up; nothing while none runs.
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
    <ul className="working" aria-label={WORKING_LABEL}>
      {lines.map((line, index) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: the lines are redrawn whole.
        <li key={index} className="working-row">
          <StatusIcon status="running" />
          <span className="who">{line.who}</span>
          <Part className="what" text={line.call} />
          <Part className="more" text={line.more} />{" "}
          <span className="t call-clock">{line.callClock}</span>
          {line.callClock === "" ? null : " "}
          <span className="t turn-clock">{line.turnClock}</span>
        </li>
      ))}
      {more === null ? null : <li className="working-row">{more}</li>}
    </ul>
  );
}

/** A part of a working line, `text` in a span of `className` after a space; nothing if empty. */
function Part({ className, text }: { readonly className: string; readonly text: string }) {
  if (text === "") {
    return null;
  }
  return (
    <>
      {" "}
      <span className={className}>{text}</span>
    </>
  );
}
