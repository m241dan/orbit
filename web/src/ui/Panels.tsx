import {
  type Dispatch,
  type ReactNode,
  type SetStateAction,
  useEffect,
  useMemo,
  useState,
} from "react";
import { OPEN_SPENDING_KEY } from "../control/spending-keys";
import type { Clock } from "../link/clock";
import type { UsageChanged } from "../protocol";
import { wordKeyedTitle } from "../view/keys";
import { type LimitRow, readUsage, USAGE_TITLE, type UsageColour } from "../view/limits";
import {
  HOLDS_LABEL,
  type HoldLine,
  listStepLines,
  MERGE_HOLDS_TITLE,
  NO_HOLDS_NOTE,
  NO_STEPS_NOTE,
  outputTail,
  PIPELINE_LABEL,
  STEPS_LABEL,
  type StepLine,
  VERIFICATION_HEAD,
  VERIFICATION_TITLE,
  type Verification,
  WAITING_TO_MERGE_TITLE,
  type WaitingLine,
} from "../view/panels";
import { OPEN_SPENDING_LABEL } from "../view/spend";
import type { StageCount } from "../view/taskTabs";
import { Kbd } from "./Kbd";
import { StatusIcon } from "./StatusIcon";

/** How often a running step's clock moves on. */
const TICK_MS = 1000;

/** How often the usage panel's reset times are read again, as the day may change. */
const USAGE_TICK_MS = 60_000;

/**
 * The verification card, headed `Verification` with `run`, the title of the run it shows, muted
 * beside it, if any, and named `Verification steps`: the steps of `verification` with their status
 * icons, a running step with how long it has run by `clock`, read each second while it runs,
 * then the last lines of a failed set's output in a code block; while there's none of that, the
 * note that no steps are configured. A long output scrolls within the panel. It's a window, its head
 * turning the accent colour while it's `selected`, and a click on it selects it, as `onSelect` hears.
 */
export function VerificationPanel({
  verification,
  run,
  clock,
  selected,
  onSelect,
}: {
  readonly verification: Verification;
  readonly run: string;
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
      title={VERIFICATION_HEAD}
      label={VERIFICATION_TITLE}
      className={`verification${selected ? " selected" : ""}`}
      head={run === "" ? null : <span className="sub">{run}</span>}
      onClick={onSelect}
    >
      {empty ? <p className="panel-note">{NO_STEPS_NOTE}</p> : null}
      <StepLines lines={lines} />
      {output.length === 0 ? null : (
        <pre className="output">
          <code>{output.join("\n")}</code>
        </pre>
      )}
    </Panel>
  );
}

/**
 * The pipeline row atop the Work tab, named `Pipeline`: each of the `stages` in order, its count
 * over its label, so it reads `1 Coding`, accented while its tone is `active`, with a chevron drawn
 * between each and the next.
 */
export function PipelinePanel({ stages }: { readonly stages: readonly StageCount[] }) {
  return (
    <section className="card" aria-label={PIPELINE_LABEL}>
      <ul className="pipeline">
        {stages.map(({ label, count, tone }) => (
          <li key={label} className={`pipe-stage${tone === "active" ? " active" : ""}`}>
            <span className="n">{count}</span> <span className="l">{label}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

/**
 * The merge holds card on the Checks tab: each of the `holds` on merges, its set and reason, the
 * commit it ran on and the blocking finding, if it's one, or that nothing holds merges; then the
 * tasks `waiting` to merge, in the order they land, each by its id and title.
 */
export function MergeHoldsPanel({
  holds,
  waiting,
}: {
  readonly holds: readonly HoldLine[];
  readonly waiting: readonly WaitingLine[];
}) {
  return (
    <Panel title={MERGE_HOLDS_TITLE} className="merge-holds">
      {holds.length === 0 ? (
        <p className="panel-note">{NO_HOLDS_NOTE}</p>
      ) : (
        <ul className="holds" aria-label={HOLDS_LABEL}>
          {holds.map((hold) => (
            <li key={`${hold.set}:${hold.finding ?? ""}`} className="hold">
              <span className="hold-set">{hold.set}</span> {hold.reason}{" "}
              <span className="hold-commit">{hold.commit}</span>
              {hold.finding === null ? null : <div className="hold-finding">{hold.finding}</div>}
            </li>
          ))}
        </ul>
      )}
      <WaitingLines waiting={waiting} />
    </Panel>
  );
}

/** The tasks `waiting` to merge, each by its id and title, under their heading; nothing for none. */
function WaitingLines({ waiting }: { readonly waiting: readonly WaitingLine[] }) {
  if (waiting.length === 0) {
    return null;
  }
  return (
    <>
      <h3 className="merging-head">{WAITING_TO_MERGE_TITLE}</h3>
      <ol className="merging" aria-label={WAITING_TO_MERGE_TITLE}>
        {waiting.map((line) => (
          <li key={line.id}>
            <span className="tid">{line.id}</span> {line.title}
          </li>
        ))}
      </ol>
    </>
  );
}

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
function useTicking(clock: Clock, running: boolean, periodMs: number): number {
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

/**
 * The usage card: the limits of `report`, the latest usage reported, each limit's label, use and
 * reset time over a meter coloured by how much is used and dimmed while stale, then the line on
 * its status; nothing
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
        <Limit key={row.label} row={row} />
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
      title={wordKeyedTitle(OPEN_SPENDING_LABEL, OPEN_SPENDING_KEY)}
      onClick={onSpending}
    >
      {OPEN_SPENDING_LABEL}
      <Kbd name={OPEN_SPENDING_KEY} />
    </button>
  );
}

/** The meter's fill class for each colour: green by default, amber `warn`, red `error`. */
const METER_FILLS: Readonly<Record<UsageColour, string>> = {
  green: "meter-fill",
  amber: "meter-fill warn",
  red: "meter-fill error",
};

/** A limit's `row`: its label, use and reset time over its meter, both dimmed while stale. */
function Limit({ row }: { readonly row: LimitRow }) {
  return (
    <div className={`meter${row.stale ? " stale" : ""}`}>
      <div className="meter-label">
        <span className="usage-header">
          <b>{row.label}</b> {row.used}
        </span>
        {row.resets === "" ? null : <span>{row.resets}</span>}
      </div>
      <div className="meter-track" aria-hidden="true">
        <div className={METER_FILLS[row.colour]} style={{ width: `${row.percent}%` }} />
      </div>
    </div>
  );
}

/** The steps' `lines`, each with its status icon and name, a running one's duration after; nothing for none. */
function StepLines({ lines }: { readonly lines: readonly StepLine[] }) {
  if (lines.length === 0) {
    return null;
  }
  return (
    <ul className="steps" aria-label={STEPS_LABEL}>
      {lines.map((line, index) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: steps are told apart by their place.
        <li key={index} className="step">
          <StatusIcon status={line.status} />
          {line.name}
          {line.duration === null ? null : (
            <>
              {" "}
              <span className="dur">{line.duration}</span>
            </>
          )}
        </li>
      ))}
    </ul>
  );
}

/**
 * A card of the right panel headed `title`, its region named `label`, or `title` without one, with
 * `head` beside the title, if any, of the class `className` too, holding `children`, a click on
 * it told to `onClick`, if any.
 */
function Panel({
  title,
  label = title,
  className,
  children,
  head,
  onClick,
}: {
  readonly title: string;
  readonly label?: string;
  readonly className: string;
  readonly children: ReactNode;
  readonly head?: ReactNode;
  readonly onClick?: () => void;
}) {
  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: the window's keys are bound on the page.
    <section className={`card ${className}`} aria-label={label} onClick={onClick}>
      <div className="card-head">
        <h2>{title}</h2>
        {head}
      </div>
      <div className="card-body">{children}</div>
    </section>
  );
}
