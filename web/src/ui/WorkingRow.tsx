import type { Clock } from "../link/clock";
import { WORKING_LABEL, type Working, workingRow } from "../view/working";
import { StatusIcon } from "./StatusIcon";
import { useTicking } from "./ticking";

const TICK_MS = 1000;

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
  useTicking(clock, running, TICK_MS);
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
