import type { MergeHold, StepState, TaskState } from "../protocol";
import { durationText } from "./rules";
import { listTitles, listWaitingToMerge, type TitledTask } from "./tasks";
import { TAB_HEADS, type TaskTab } from "./taskTabs";
import { textLines } from "./transcript";
import { shortenCommit } from "./wording";

type StepStatus = NonNullable<StepState["status"]>;

export const VERIFICATION_TITLE = "Verification steps";
export const VERIFICATION_HEAD = "Verification";
export const NO_STEPS_NOTE = "No verification steps — work with the planner to set them up.";
export type PanelView = "work" | "reviews" | "checks";

export const PANEL_VIEWS: readonly { readonly view: PanelView; readonly label: string }[] = [
  { view: "work", label: TAB_HEADS.work },
  { view: "reviews", label: TAB_HEADS.reviews },
  { view: "checks", label: "Checks" },
];

const VIEW_TABS: Readonly<Record<PanelView, TaskTab | null>> = {
  work: "work",
  reviews: "reviews",
  checks: null,
};

export function findViewTab(view: PanelView): TaskTab | null {
  return VIEW_TABS[view];
}

export function findViewCount(
  view: PanelView,
  counts: Readonly<Record<TaskTab, number>>,
): number | null {
  const tab = findViewTab(view);
  return tab === null ? null : counts[tab];
}

export function stepPanelView(view: PanelView, by: 1 | -1): PanelView {
  const index = PANEL_VIEWS.findIndex((each) => each.view === view);
  const count = PANEL_VIEWS.length;
  return (PANEL_VIEWS[(index + by + count) % count] as (typeof PANEL_VIEWS)[number]).view;
}

export type PanelCard = "pipeline" | "tasks" | "steps" | "usage" | "agents" | "holds" | "scenarios";

const VIEW_CARDS: Readonly<Record<PanelView, readonly PanelCard[]>> = {
  work: ["pipeline", "tasks", "steps", "agents", "usage"],
  reviews: ["tasks"],
  checks: ["steps", "holds", "scenarios"],
};

export function listPanelCards(view: PanelView): readonly PanelCard[] {
  return VIEW_CARDS[view];
}

export type SidebarWindow = "tasks" | "steps" | "agents";

export type Sidebar = "shown" | "hidden";

const SIDEBAR_WINDOWS: ReadonlySet<string> = new Set<SidebarWindow>(["tasks", "steps", "agents"]);

function isSidebarWindow(window: string): window is SidebarWindow {
  return SIDEBAR_WINDOWS.has(window);
}

export function listPanelWindows(view: PanelView): readonly SidebarWindow[] {
  return VIEW_CARDS[view].filter(isSidebarWindow);
}

export const MERGE_HOLDS_TITLE = "Merge holds";
export const NO_HOLDS_NOTE = "No merges held.";
export const HOLDS_LABEL = "Holds";
export const WAITING_TO_MERGE_TITLE = "Waiting to merge";

export interface HoldLine {
  readonly set: string;
  readonly reason: string;
  readonly commit: string;
  readonly finding: string | null;
}

export function listHoldLines(holds: readonly MergeHold[]): HoldLine[] {
  return holds.map((hold) => ({
    set: hold.set,
    reason: hold.reason,
    commit: shortenCommit(hold.commit),
    finding: hold.finding ?? null,
  }));
}

/**
 * Only the tasks `listWaitingToMerge` says completed, so the card agrees with the task list and
 * Flow; an id with no task among `tasks` is left out, as its status can't be checked.
 */
export function listWaitingLines(
  waiting: readonly string[],
  tasks: readonly TaskState[],
): TitledTask[] {
  const order = new Map(listWaitingToMerge(tasks, waiting).map((id, rank) => [id, rank]));
  return listTitles(
    tasks
      .filter((task) => order.has(task.id))
      .toSorted((one, other) => Number(order.get(one.id)) - Number(order.get(other.id))),
  );
}

const OUTPUT_TAIL_LINES = 10;

export interface Verification {
  readonly steps: readonly StepState[];
  readonly title: string;
  readonly output: string;
  readonly running: number | null;
  readonly since: number;
}

export const NO_VERIFICATION: Verification = {
  steps: [],
  title: "",
  output: "",
  running: null,
  since: 0,
};

export interface StepsReport {
  readonly steps: readonly StepState[];
  readonly title?: string | undefined;
  readonly output?: string | undefined;
}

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

function findRunning(steps: readonly StepState[]): number | null {
  const index = steps.findIndex((step) => step.status === "running");
  return index === -1 ? null : index;
}

export interface StepLine {
  readonly status: StepStatus;
  readonly name: string;
  readonly duration: string | null;
}

export function listStepLines(verification: Verification, now: number): StepLine[] {
  const elapsed = Math.max(0, now - verification.since) / 1000;
  return verification.steps.map(({ name, status = "pending" }) => ({
    status,
    name,
    duration: status === "running" ? durationText(elapsed) : null,
  }));
}

export function wordRunTitle(verification: Verification, tasks: readonly TaskState[]): string {
  if (verification.title !== "") {
    return verification.title;
  }
  const verifying = tasks.find((each) => each.status === "verifying");
  return verifying === undefined ? "" : `task ${verifying.id}`;
}

export function outputTail(output: string): string[] {
  return textLines(output).slice(-OUTPUT_TAIL_LINES);
}

export const PANEL_LABEL = "Panel";

export const PIPELINE_LABEL = "Pipeline";

export const STEPS_LABEL = "Steps";
