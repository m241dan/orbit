import { type ReactNode, useEffect, useId, useState } from "react";
import type { Clock } from "../link/clock";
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
import { Spinner } from "./Spinner";

/** How often a running step's clock moves on. */
const TICK_MS = 1000;

/**
 * The verification panel: the steps of `verification` with their icons, under its title if it
 * has one, a running step spinning with how long it has run by `clock`, read each second while
 * it runs, then the last lines of a failed set's output; while there's none of that, the note
 * that no steps are configured. A long output scrolls within the panel.
 */
export function VerificationPanel({
  verification,
  clock,
}: {
  readonly verification: Verification;
  readonly clock: Clock;
}) {
  useTicking(clock, verification.running !== null);
  const lines = listStepLines(verification, clock.now());
  const output = outputTail(verification.output);
  const { title } = verification;
  const empty = title === "" && lines.length === 0 && output.length === 0;
  return (
    <Panel title={VERIFICATION_TITLE} className="verification">
      {empty ? <p className="panel-note">{NO_STEPS_NOTE}</p> : null}
      {title === "" ? null : <p className="panel-heading">{title}</p>}
      <StepLines lines={lines} />
      {output.length === 0 ? null : <pre className="panel-output">{output.join("\n")}</pre>}
    </Panel>
  );
}

/** Render again each second, as `clock` tells, while `running`. */
function useTicking(clock: Clock, running: boolean): void {
  const [tick, setTick] = useState(0);
  // biome-ignore lint/correctness/useExhaustiveDependencies: each tick arms the next.
  useEffect(() => {
    if (!running) {
      return;
    }
    const timer = clock.after(TICK_MS, () => setTick((count) => count + 1));
    return () => timer.cancel();
  }, [clock, running, tick]);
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

/** A panel of the sidebar titled `title`, of the class `className` too, holding `children`. */
function Panel({
  title,
  className,
  children,
}: {
  readonly title: string;
  readonly className: string;
  readonly children: ReactNode;
}) {
  const id = useId();
  return (
    <section className={`panel ${className}`} aria-labelledby={id}>
      <h2 id={id}>{title}</h2>
      <div className="panel-body">{children}</div>
    </section>
  );
}
