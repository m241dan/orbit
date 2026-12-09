/**
 * The verification panel's rules, ported from `orbit.tui.view.panels`: the verification steps and
 * how each fared.
 */

import type { StepState, TaskState } from "../protocol";
import { durationText } from "./rules";
import { textLines } from "./transcript";

/** Where a step stands, pending when its `StepState` says nothing. */
export type StepStatus = NonNullable<StepState["status"]>;

export const VERIFICATION_TITLE = "Verification steps";
/** The verification card's visible head, its region named `VERIFICATION_TITLE`. */
export const VERIFICATION_HEAD = "Verification";
/** What the verification panel says while no steps are configured, as `orbit.wording` has it. */
export const NO_STEPS_NOTE = "No verification steps — work with the planner to set them up.";
/**
 * What the right panel shows: `tasks`, the task list first, or `run`, the verification steps
 * first, for long check runs.
 */
export type PanelView = "tasks" | "run";

/** The panel header's switch between its views, each by its label, in order. */
export const PANEL_VIEWS: readonly { readonly view: PanelView; readonly label: string }[] = [
  { view: "tasks", label: "Tasks" },
  { view: "run", label: "Run" },
];

/** A card of the right panel. */
export type PanelCard = "tasks" | "steps" | "usage" | "agents";

/**
 * The right panel's cards in `view`, in order: the task list, the verification steps, the agents
 * and the usage in the Tasks view; the steps, the task list, the usage and the agents in the Run
 * view, for long check runs.
 */
export function listPanelCards(view: PanelView): readonly PanelCard[] {
  return view === "run"
    ? ["steps", "tasks", "usage", "agents"]
    : ["tasks", "steps", "agents", "usage"];
}

/** How many of a failed set's output's last lines the panel shows, as `orbit.protocol` has it. */
export const OUTPUT_TAIL_LINES = 10;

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

/**
 * One of the verification panel's step lines: the `status` its icon shows, its step's `name`, and
 * how long it has run, its `duration`, while it runs.
 */
export interface StepLine {
  readonly status: StepStatus;
  readonly name: string;
  readonly duration: string | null;
}

/**
 * The steps' lines at `now`, each with its status and name, a running one with how long it has
 * run, as a turn's time reads.
 */
export function listStepLines(verification: Verification, now: number): StepLine[] {
  const elapsed = Math.max(0, now - verification.since) / 1000;
  return verification.steps.map(({ name, status = "pending" }) => ({
    status,
    name,
    duration: status === "running" ? durationText(elapsed) : null,
  }));
}

/**
 * The title of the run `verification` shows, beside the verification card's head: the title it
 * was reported with, such as a named set's, else the task of `tasks` being verified (`task 8`);
 * empty when it has neither.
 */
export function wordRunTitle(verification: Verification, tasks: readonly TaskState[]): string {
  if (verification.title !== "") {
    return verification.title;
  }
  const verifying = tasks.find((each) => each.status === "verifying");
  return verifying === undefined ? "" : `task ${verifying.id}`;
}

/** The last lines of a failed set's `output`, as the panel shows them under its steps. */
export function outputTail(output: string): string[] {
  return textLines(output).slice(-OUTPUT_TAIL_LINES);
}
