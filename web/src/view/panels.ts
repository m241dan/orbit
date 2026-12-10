/**
 * The right panel's rules: its tabs and the cards each shows; the verification steps and how
 * each fared, ported from `orbit.tui.view.panels`; and the holds on merges.
 */

import type { MergeHold, StepState, TaskState } from "../protocol";
import { durationText } from "./rules";
import { extractTitle, listWaitingToMerge } from "./tasks";
import { TAB_HEADS, type TaskTab } from "./taskTabs";
import { textLines } from "./transcript";
import type { SidebarWindow } from "./windows";

/** Where a step stands, pending when its `StepState` says nothing. */
export type StepStatus = NonNullable<StepState["status"]>;

export const VERIFICATION_TITLE = "Verification steps";
/** The verification card's visible head, its region named `VERIFICATION_TITLE`. */
export const VERIFICATION_HEAD = "Verification";
/** What the verification panel says while no steps are configured, as `orbit.wording` has it. */
export const NO_STEPS_NOTE = "No verification steps — work with the planner to set them up.";
/**
 * What the right panel shows: `work`, the pipeline row and the Work tab's tasks over the
 * verification steps, the agents and the usage; `reviews`, the review tasks; or `checks`, the verification steps over the holds
 * on merges.
 */
export type PanelView = "work" | "reviews" | "checks";

/** The panel header's tabs, each by its view and its label, in order. */
export const PANEL_VIEWS: readonly { readonly view: PanelView; readonly label: string }[] = [
  { view: "work", label: TAB_HEADS.work },
  { view: "reviews", label: TAB_HEADS.reviews },
  { view: "checks", label: "Checks" },
];

/** The tab of the task list each view shows; none for Checks, which shows no task list. */
const VIEW_TABS: Readonly<Record<PanelView, TaskTab | null>> = {
  work: "work",
  reviews: "reviews",
  checks: null,
};

/** The tab of the task list `view` shows, if it shows one. */
export function findViewTab(view: PanelView): TaskTab | null {
  return VIEW_TABS[view];
}

/**
 * The count `view`'s tab in the panel header shows, of `counts`, the tasks on each tab: that of
 * the task list's tab it shows; none for Checks, which shows no task list.
 */
export function findViewCount(
  view: PanelView,
  counts: Readonly<Record<TaskTab, number>>,
): number | null {
  const tab = findViewTab(view);
  return tab === null ? null : counts[tab];
}

/** The view `by` tabs on from `view` in the panel header, round from the last to the first. */
export function stepPanelView(view: PanelView, by: 1 | -1): PanelView {
  const index = PANEL_VIEWS.findIndex((each) => each.view === view);
  const count = PANEL_VIEWS.length;
  return (PANEL_VIEWS[(index + by + count) % count] as (typeof PANEL_VIEWS)[number]).view;
}

/** A card of the right panel. */
export type PanelCard = "pipeline" | "tasks" | "steps" | "usage" | "agents" | "holds";

/** The right panel's cards in each view, in order. */
const VIEW_CARDS: Readonly<Record<PanelView, readonly PanelCard[]>> = {
  work: ["pipeline", "tasks", "steps", "agents", "usage"],
  reviews: ["tasks"],
  checks: ["steps", "holds"],
};

/**
 * The right panel's cards in `view`, in order: the pipeline row, the task list, the verification
 * steps, the agents and the usage on Work; the task list alone on Reviews; the steps, then the holds on merges, on
 * Checks.
 */
export function listPanelCards(view: PanelView): readonly PanelCard[] {
  return VIEW_CARDS[view];
}

/** The cards that are windows, which `h`/`j`/`k`/`l` may reach. */
const SIDEBAR_WINDOWS: ReadonlySet<PanelCard> = new Set<SidebarWindow>([
  "tasks",
  "steps",
  "agents",
]);

/** The sidebar's windows `view` shows, which `h`/`j`/`k`/`l` may reach. */
export function listPanelWindows(view: PanelView): readonly SidebarWindow[] {
  return VIEW_CARDS[view].filter((card): card is SidebarWindow => SIDEBAR_WINDOWS.has(card));
}

/** The title of the card listing the holds on merges and the work waiting to merge. */
export const MERGE_HOLDS_TITLE = "Merge holds";
/** What the merge holds card says while nothing holds merges. */
export const NO_HOLDS_NOTE = "No merges held.";
/** The name of the merge holds card's list of holds. */
export const HOLDS_LABEL = "Holds";
/** The heading and name of the merge holds card's list of the work waiting to merge. */
export const WAITING_TO_MERGE_TITLE = "Waiting to merge";

/**
 * A hold on merges as the merge holds card lists it: the `set` holding them, the `reason`, the
 * short `commit` it ran on, and the blocking `finding`, if it's one.
 */
export interface HoldLine {
  readonly set: string;
  readonly reason: string;
  readonly commit: string;
  readonly finding: string | null;
}

/** How many of a commit's hash's characters the merge holds card shows. */
const SHORT_COMMIT = 7;

/** The lines of `holds`, in order. */
export function listHoldLines(holds: readonly MergeHold[]): HoldLine[] {
  return holds.map((hold) => ({
    set: hold.set,
    reason: hold.reason,
    commit: hold.commit.slice(0, SHORT_COMMIT),
    finding: hold.finding ?? null,
  }));
}

/** A task waiting to merge, by its `id` and `title`. */
export interface WaitingLine {
  readonly id: string;
  readonly title: string;
}

/**
 * The tasks `waiting` to merge, in the order they land, each by its id and its title among
 * `tasks`: only those `tasks` has completed, as `listWaitingToMerge` says, so the card agrees
 * with the task list and Flow; an id with no task among `tasks` is left out, as its status
 * can't be checked.
 */
export function listWaitingLines(
  waiting: readonly string[],
  tasks: readonly TaskState[],
): WaitingLine[] {
  const order = new Map(listWaitingToMerge(tasks, waiting).map((id, rank) => [id, rank]));
  return tasks
    .filter((task) => order.has(task.id))
    .toSorted((one, other) => Number(order.get(one.id)) - Number(order.get(other.id)))
    .map((task) => ({ id: task.id, title: extractTitle(task.task.prompt) }));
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

/** The accessible name of the panel's tabs. */
export const PANEL_LABEL = "Panel";

/** The accessible name of the card counting the tasks at each stage. */
export const PIPELINE_LABEL = "Pipeline";

/** The accessible name of the list of verification steps. */
export const STEPS_LABEL = "Steps";
