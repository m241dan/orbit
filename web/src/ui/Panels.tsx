import { type ReactNode, useEffect, useId, useState } from "react";
import type { Clock } from "../link/clock";
import type { AgentEntry } from "../protocol";
import {
  type LimitRow,
  listRuntimeUsage,
  NOT_FETCHED_NOTE,
  type RuntimeUsage,
  USAGE_TITLE,
  type UsageReports,
} from "../view/limits";
import {
  listStepLines,
  MERGE_HOLDS_TITLE,
  NO_STEPS_NOTE,
  outputTail,
  REVIEW_TITLE,
  type StepLine,
  VERIFICATION_TITLE,
  type Verification,
} from "../view/panels";
import { OPEN_SPENDING_LABEL } from "../view/spend";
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
 * The usage panel: each runtime's limits in `reports`, under its name, each limit's header over a
 * bar coloured by how much is used and dimmed while stale, then the line on its status; then the
 * runtimes of `agents` whose usage isn't known, as unknown; while there's none of that, that
 * usage hasn't been fetched yet. Reset times read by `clock`, each minute while there are
 * reports. Its button opens the breakdown by role, as `onSpending` hears.
 */
export function UsagePanel({
  reports,
  agents,
  clock,
  onSpending,
}: {
  readonly reports: UsageReports;
  readonly agents: readonly AgentEntry[];
  readonly clock: Clock;
  readonly onSpending: () => void;
}) {
  useTicking(clock, Object.keys(reports).length > 0, USAGE_TICK_MS);
  const usage = listRuntimeUsage(reports, agents, clock.now());
  return (
    <Panel title={USAGE_TITLE} className="usage">
      {usage.length === 0 ? <p className="panel-note">{NOT_FETCHED_NOTE}</p> : null}
      {usage.map((each) => (
        <RuntimeLimits key={each.runtime} usage={each} />
      ))}
      <button type="button" className="tool" onClick={onSpending}>
        {OPEN_SPENDING_LABEL}
      </button>
    </Panel>
  );
}

/** A runtime's `usage`: its name, its limits' rows, and its status line, if any. */
function RuntimeLimits({ usage }: { readonly usage: RuntimeUsage }) {
  const { runtime, rows, status } = usage;
  return (
    <section className="runtime-usage" aria-label={runtime}>
      <p className="panel-heading">{runtime}</p>
      {rows.map((row) => (
        <Limit key={row.header} row={row} />
      ))}
      {status === "" ? null : <p className="panel-note usage-status">{status}</p>}
    </section>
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

/** The review panel, saying `line`, whether review is paused; nothing while there's no review. */
export function ReviewPanel({ line }: { readonly line: string }) {
  if (line === "") {
    return null;
  }
  return (
    <Panel title={REVIEW_TITLE} className="review">
      <p className="panel-note">{line}</p>
    </Panel>
  );
}

/**
 * The merge holds panel: its `lines`, the holds on merges and the work waiting for them;
 * nothing while merges aren't held and no work waits.
 */
export function MergeHoldsPanel({ lines }: { readonly lines: readonly string[] }) {
  if (lines.length === 0) {
    return null;
  }
  return (
    <Panel title={MERGE_HOLDS_TITLE} className="merge-holds">
      <ul className="panel-lines">
        {lines.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
    </Panel>
  );
}

/**
 * A panel of the sidebar titled `title`, of the class `className` too, holding `children`, a click
 * on it told to `onClick`, if any.
 */
function Panel({
  title,
  className,
  children,
  onClick,
}: {
  readonly title: string;
  readonly className: string;
  readonly children: ReactNode;
  readonly onClick?: () => void;
}) {
  const id = useId();
  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: the window's keys are bound on the page.
    <section className={`panel ${className}`} aria-labelledby={id} onClick={onClick}>
      <h2 id={id}>{title}</h2>
      <div className="panel-body">{children}</div>
    </section>
  );
}
