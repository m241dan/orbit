import { type ReactNode, useEffect, useId, useState } from "react";
import type { Clock } from "../link/clock";
import type { UsageChanged } from "../protocol";
import { type LimitRow, readUsage, USAGE_TITLE } from "../view/limits";
import {
  listStepLines,
  NO_STEPS_NOTE,
  outputTail,
  type StepLine,
  VERIFICATION_TITLE,
  type Verification,
} from "../view/panels";
import { OPEN_SPENDING_LABEL } from "../view/spend";
import { Kbd, wordKeyedTitle } from "./Kbd";
import { Spinner } from "./Spinner";

/** How often a running step's clock moves on. */
const TICK_MS = 1000;

/** How often the usage panel's reset times are read again, as the day may change. */
const USAGE_TICK_MS = 60_000;

/**
 * The verification panel: the steps of `verification` with their icons, under its title if it
 * has one, a running step spinning with how long it has run by `clock`, read each second while
 * it runs, then the last lines of a failed set's output; while there's none of that, the note
 * that no steps are configured. A long output scrolls within the panel. It's a window, outlined
 * while it's `selected`, and a click on it selects it, as `onSelect` hears.
 */
export function VerificationPanel({
  verification,
  clock,
  selected,
  onSelect,
}: {
  readonly verification: Verification;
  readonly clock: Clock;
  readonly selected: boolean;
  readonly onSelect: () => void;
}) {
  useTicking(clock, verification.running !== null, TICK_MS);
  const lines = listStepLines(verification, clock.now());
  const output = outputTail(verification.output);
  const { title } = verification;
  const empty = title === "" && lines.length === 0 && output.length === 0;
  return (
    <Panel
      title={VERIFICATION_TITLE}
      className={`verification${selected ? " selected" : ""}`}
      onClick={onSelect}
    >
      {empty ? <p className="panel-note">{NO_STEPS_NOTE}</p> : null}
      {title === "" ? null : <p className="panel-heading">{title}</p>}
      <StepLines lines={lines} />
      {output.length === 0 ? null : <pre className="panel-output">{output.join("\n")}</pre>}
    </Panel>
  );
}

/** Render again every `periodMs`, as `clock` tells, while `running`. */
function useTicking(clock: Clock, running: boolean, periodMs: number): void {
  const [tick, setTick] = useState(0);
  // biome-ignore lint/correctness/useExhaustiveDependencies: each tick arms the next.
  useEffect(() => {
    if (!running) {
      return;
    }
    const timer = clock.after(periodMs, () => setTick((count) => count + 1));
    return () => timer.cancel();
  }, [clock, running, periodMs, tick]);
}

/**
 * The usage panel: the limits of `report`, the latest usage reported, each limit's header over a
 * bar coloured by how much is used and dimmed while stale, then the line on its status; nothing
 * before any usage is reported, as the TUI's panel stays hidden till then. Reset times read by
 * `clock`, each minute while it shows. Its head holds `Usage by role`, telling `onSpending`, while
 * there's one, as where `u` opens the breakdown.
 */
export function UsagePanel({
  report,
  clock,
  onSpending,
}: {
  readonly report: UsageChanged | null;
  readonly clock: Clock;
  readonly onSpending: (() => void) | null;
}) {
  useTicking(clock, report !== null, USAGE_TICK_MS);
  if (report === null) {
    return null;
  }
  const { rows, status } = readUsage(report, clock.now());
  return (
    <Panel title={USAGE_TITLE} className="usage" head={<SpendingButton onSpending={onSpending} />}>
      {rows.map((row) => (
        <Limit key={row.header} row={row} />
      ))}
      {status === "" ? null : <p className="panel-note usage-status">{status}</p>}
    </Panel>
  );
}

/** The button opening the breakdown of usage by role, as `u` does, telling `onSpending`; none without it. */
function SpendingButton({ onSpending }: { readonly onSpending: (() => void) | null }) {
  if (onSpending === null) {
    return null;
  }
  return (
    <button
      type="button"
      className="btn btn-sm"
      title={wordKeyedTitle(OPEN_SPENDING_LABEL, "u")}
      onClick={onSpending}
    >
      {OPEN_SPENDING_LABEL}
      <Kbd name="u" />
    </button>
  );
}

/** A limit's `row`: its header over its bar, both dimmed while stale. */
function Limit({ row }: { readonly row: LimitRow }) {
  const tone = row.stale ? "stale" : row.colour;
  return (
    <div className={`usage-limit${row.stale ? " stale" : ""}`}>
      <p className="usage-header">{row.header}</p>
      <div className={`usage-bar ${tone}`} aria-hidden="true">
        <span style={{ width: `${row.percent}%` }} />
      </div>
    </div>
  );
}

/** The steps' `lines`, a running one after the spinner; nothing for none. */
function StepLines({ lines }: { readonly lines: readonly StepLine[] }) {
  if (lines.length === 0) {
    return null;
  }
  return (
    <ul className="panel-lines" aria-label="Steps">
      {lines.map((line, index) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: steps are told apart by their place.
        <li key={index} className={line.kind}>
          {line.kind === "running" ? <Spinner /> : null}
          {line.text}
        </li>
      ))}
    </ul>
  );
}

/**
 * A panel of the sidebar titled `title`, with `head` beside the title, if any, of the class
 * `className` too, holding `children`, a click on it told to `onClick`, if any.
 */
function Panel({
  title,
  className,
  children,
  head,
  onClick,
}: {
  readonly title: string;
  readonly className: string;
  readonly children: ReactNode;
  readonly head?: ReactNode;
  readonly onClick?: () => void;
}) {
  const id = useId();
  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: the window's keys are bound on the page.
    <section className={`panel ${className}`} aria-labelledby={id} onClick={onClick}>
      <div className="panel-title">
        <h2 id={id}>{title}</h2>
        {head}
      </div>
      <div className="panel-body">{children}</div>
    </section>
  );
}
