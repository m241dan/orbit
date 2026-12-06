/**
 * The sidebar's panels, ported from `orbit.tui.view.panels`, `orbit.tui.view.agents`' review line
 * and `orbit.tui.view.tasks`' merge holds: the verification steps and how each fared, whether
 * review is paused, and which holds stop work merging and the work waiting for them.
 */

import type { MergeHold, ReviewStatus, StepState } from "../protocol";
import { hasFinding, joinInWords } from "./confirm";
import { durationText } from "./rules";
import { WAITING_TO_MERGE } from "./tasks";
import { textLines } from "./transcript";

/** Where a step stands, pending when its `StepState` says nothing. */
export type StepStatus = NonNullable<StepState["status"]>;

/** The icon of each status but running, whose line shows the spinner. */
export const STEP_ICONS: Readonly<Record<Exclude<StepStatus, "running">, string>> = {
  pending: "⏳",
  passed: "✅",
  failed: "❌",
  cancelled: "🛑",
  skipped: "⏩",
};

export const VERIFICATION_TITLE = "Verification steps";
/** What the verification panel says while no steps are configured, as `orbit.wording` has it. */
export const NO_STEPS_NOTE = "No verification steps — work with the planner to set them up.";
/** How many of a failed set's output's last lines the panel shows, as `orbit.protocol` has it. */
export const OUTPUT_TAIL_LINES = 10;
export const REVIEW_TITLE = "Review";
export const MERGE_HOLDS_TITLE = "Merge holds";

/**
 * The verification steps as last reported: the `steps`, the `title` naming what they check when it
 * isn't the current task, a failed set's `output`, and the step `running`, if one is, with when
 * it started, `since`, by the app's clock in milliseconds.
 */
export interface Verification {
  readonly steps: readonly StepState[];
  readonly title: string;
  readonly output: string;
  readonly running: number | null;
  readonly since: number;
}

/** The verification before any is reported. */
export const NO_VERIFICATION: Verification = {
  steps: [],
  title: "",
  output: "",
  running: null,
  since: 0,
};

/** What a `VerificationChanged`, or a `Snapshot`'s steps, report. */
export interface StepsReport {
  readonly steps: readonly StepState[];
  readonly title?: string | undefined;
  readonly output?: string | undefined;
}

/**
 * The verification once `report` comes at `now`, after `previous`: a step that starts running
 * is timed from `now`, one still running keeps its start.
 */
export function followVerification(
  previous: Verification,
  report: StepsReport,
  now: number,
): Verification {
  const { steps, title = "", output = "" } = report;
  const running = findRunning(steps);
  const since = running !== null && running !== previous.running ? now : previous.since;
  return { steps, title, output, running, since };
}

/** The index of the step of `steps` running, if one is. */
function findRunning(steps: readonly StepState[]): number | null {
  const index = steps.findIndex((step) => step.status === "running");
  return index === -1 ? null : index;
}

/** One of the verification panel's step lines: a running step's, after the spinner, or another's. */
export interface StepLine {
  readonly kind: "running" | "settled";
  readonly text: string;
}

/**
 * The steps' lines at `now`: a running one names its step and how long it has run, as a turn's
 * time reads, the others their icon and name.
 */
export function listStepLines(verification: Verification, now: number): StepLine[] {
  const elapsed = Math.max(0, now - verification.since) / 1000;
  return verification.steps.map(({ name, status = "pending" }) =>
    status === "running"
      ? { kind: "running", text: `${name} · ${durationText(elapsed)}` }
      : { kind: "settled", text: `${STEP_ICONS[status]} ${name}` },
  );
}

/** The last lines of a failed set's `output`, as the panel shows them under its steps. */
export function outputTail(output: string): string[] {
  return textLines(output).slice(-OUTPUT_TAIL_LINES);
}

/** Whether review is paused, as the TUI's agents pane says; empty when there's no review. */
export function reviewLine(status: ReviewStatus | null): string {
  if (status === null) {
    return "";
  }
  if (status.paused) {
    return "review: paused";
  }
  return `review: active${status.open_batches ? ` · ${status.open_batches} open` : ""}`;
}

/**
 * The merge holds panel's lines: each of the `holds`, a set's naming the commit it failed on
 * and why, a blocking finding's the lens that raised it and the finding, then the tasks whose
 * work is `waiting` for them to lift; none while nothing holds merges or waits.
 */
export function listMergeHoldLines(
  holds: readonly MergeHold[],
  waiting: readonly string[],
): string[] {
  const waits = waiting.length === 0 ? [] : [`${WAITING_TO_MERGE}: ${taskWords(waiting)}`];
  return [...holds.map(holdLine), ...waits];
}

/** `hold` in words: `stress failed on 1a2b3c4: Stress tests failed`, or a finding's. */
function holdLine(hold: MergeHold): string {
  const commit = hold.commit.slice(0, 7);
  return hasFinding(hold)
    ? `${hold.set}'s blocking finding on ${commit}: ${hold.finding}`
    : `${hold.set} failed on ${commit}: ${hold.reason}`;
}

/** The tasks `ids` in words: `task 3`, `tasks 3 and 5`. */
function taskWords(ids: readonly string[]): string {
  return `${ids.length === 1 ? "task" : "tasks"} ${joinInWords(ids)}`;
}
