import type { Attach, BatchFinished, BatchSummary, RepoProgress, StageSpec } from "../protocol";
import { findById } from "../state/ids";
import { type ConfirmNotice, noticeConfirm } from "./confirm";
import type { StatusLook, StatusShown } from "./status";
import { countNoun } from "./wording";
import { findAddedWorkspace } from "./workspaces";

export const SEPARATOR = " · ";
export const BATCH_PREFIX = "Batch ";
export const BATCH_TITLE = "Batch";
export const BATCH_BUTTONS: Readonly<Record<BatchAction, string>> = {
  stop: "Stop",
  stop_now: "Stop now",
  resume: "Resume",
  delete: "Delete",
};
export const BATCH_BACK_LABEL = "Back";
export const OPEN_SESSION_LABEL = "Open session";
export const REPO_COLUMNS: readonly string[] = ["Repository", "Stage", "State"];
export const NO_SESSION_LABEL = "no session yet";
export const DONE_LABEL = "Done";
export const FILTER_PLACEHOLDER = "Filter repositories…";
export const FILTER_LABEL = "Filter repositories";
export const CHIPS_LABEL = "Repository states";
export const NO_MATCH = "No repositories match.";
export const NOT_STARTED = "Not started yet.";
export const STOP_NOW_TITLE = "Stop the batch now";
export const STOP_NOW_YES = "stop now";
export const DELETE_BATCH_TITLE = "Delete the batch";
export const DELETE_BATCH_YES = "delete";
export const TOAST_TIMEOUT_MS = 5_000;

type RepoState = RepoProgress["state"];
type BatchState = BatchSummary["state"];

export const RUNNING_STATES: readonly RepoState[] = ["running", "cloning"];
export const WAITING_STATES: readonly RepoState[] = ["waiting", "queued"];
export const ATTENTION_STATES: readonly RepoState[] = ["stuck", "failed"];
export const DONE_STATES: readonly RepoState[] = ["done"];

export function countRepos(batch: BatchSummary, states: readonly RepoState[]): number {
  return batch.repos.filter((progress) => states.includes(progress.state)).length;
}

const COUNTED: readonly (readonly [string, readonly RepoState[]])[] = [
  ["running", RUNNING_STATES],
  ["waiting", ["waiting"]],
  ["stuck", ["stuck"]],
  ["failed", ["failed"]],
];

export const BATCH_TONES: Readonly<Record<BatchState, "running" | "warn" | "ok">> = {
  running: "running",
  stopped: "warn",
  finished: "ok",
};

export const REPO_TONES: Readonly<Record<RepoState, PillTone>> = {
  queued: "plain",
  waiting: "plain",
  cloning: "running",
  running: "running",
  stuck: "warn",
  done: "ok",
  failed: "error",
};

export const REPO_STATES = Object.keys(REPO_TONES) as RepoState[];

export function listToneStates(tone: PillTone): RepoState[] {
  return REPO_STATES.filter((state) => REPO_TONES[state] === tone);
}

export type PillTone = "plain" | "running" | "warn" | "ok" | "error";

const PAGE_COUNTS: readonly (readonly [string, readonly RepoState[], PillTone])[] = [
  ["Running", RUNNING_STATES, REPO_TONES.running],
  ["Waiting", WAITING_STATES, REPO_TONES.waiting],
  ["Stuck", ["stuck"], REPO_TONES.stuck],
  ["Failed", ["failed"], REPO_TONES.failed],
];

const REPO_LOOKS: Readonly<Record<RepoState, StatusLook>> = {
  queued: "pending",
  waiting: "pending",
  cloning: "running",
  running: "running",
  stuck: "stopped",
  done: "done",
  failed: "failed",
};

const REASONED: readonly RepoState[] = ["stuck", "failed", "waiting"];

export type BatchAction = "stop" | "stop_now" | "resume" | "delete";

/** Deleting a running batch is sent anyway, for the server to refuse saying why. */
const ACTIONABLE: Readonly<Record<BatchAction, readonly BatchState[]>> = {
  stop: ["running"],
  stop_now: ["running", "stopped"],
  resume: ["stopped", "finished"],
  delete: ["running", "stopped", "finished"],
};

export function canAct(act: BatchAction, state: BatchState): boolean {
  return ACTIONABLE[act].includes(state);
}

export function findBatch(batches: readonly BatchSummary[], name: string): BatchSummary | null {
  return batches.find((batch) => batch.name === name) ?? null;
}

export function putBatch(kept: readonly BatchSummary[], batch: BatchSummary): BatchSummary[] {
  if (kept.every((other) => other.name !== batch.name)) {
    return [...kept, batch];
  }
  return kept.map((other) => (other.name === batch.name ? batch : other));
}

export function dropBatch(kept: readonly BatchSummary[], name: string): BatchSummary[] {
  return kept.filter((batch) => batch.name !== name);
}

export function wordBatchParts(batch: BatchSummary): string[] {
  const counts = COUNTED.map(([label, states]) => [label, countRepos(batch, states)] as const);
  return [
    batch.state,
    `${countDone(batch)}/${batch.repos.length} done`,
    ...counts.filter(([, number]) => number > 0).map(([label, number]) => `${number} ${label}`),
  ];
}

export function wordBatch(batch: BatchSummary): string {
  return [BATCH_PREFIX + batch.name, ...wordBatchParts(batch)].join(SEPARATOR);
}

export function wordBatchMeta(batch: BatchSummary): string {
  return [
    countNoun(batch.repos.length, "repository", "repositories"),
    countNoun(batch.spec.stages?.length ?? 0, "stage"),
  ].join(SEPARATOR);
}

/** An index past `stages` words the last, as a repository done has one. */
export function wordStage(stage: number, stages: readonly StageSpec[]): string {
  const shown = Math.min(stage, stages.length - 1);
  const title = stages[shown]?.title ?? "";
  return `${shown + 1}/${stages.length} ${title}`.trimEnd();
}

export function wordRepoDetail(progress: RepoProgress): string {
  if (REASONED.includes(progress.state)) {
    return progress.reason;
  }
  return progress.state === "running" && progress.phase ? `phase ${progress.phase}` : "";
}

export interface Served {
  readonly id: string;
  readonly label: string;
  readonly path: string | null;
  readonly sessions: readonly { readonly id: string; readonly name: string }[];
}

export function nameRepo(progress: RepoProgress, workspaces: readonly Served[]): string {
  return findRepoWorkspace(progress, workspaces)?.label ?? progress.repo;
}

export function findRepoWorkspace(
  progress: RepoProgress,
  workspaces: readonly Served[],
): Served | null {
  return findById(workspaces, progress.workspace_id);
}

export function findRepoLook(state: RepoState): StatusShown {
  return { look: REPO_LOOKS[state], word: state };
}

export interface BatchCount {
  readonly label: string;
  readonly count: number;
  readonly tone: PillTone;
}

export function listBatchCounts(batch: BatchSummary): BatchCount[] {
  return PAGE_COUNTS.map(([label, states, tone]) => ({
    label,
    count: countRepos(batch, states),
    tone,
  }));
}

export type RepoChip = "all" | "attention" | "running" | "done";

export interface RepoFilter {
  readonly chip: RepoChip;
  readonly text: string;
}

export const NO_FILTER: RepoFilter = { chip: "all", text: "" };

const CHIPS: readonly RepoChip[] = ["all", "attention", "running", "done"];

const CHIP_LABELS: Readonly<Record<RepoChip, string>> = {
  all: "All",
  attention: "Needs attention",
  running: "Running",
  done: "Done",
};

const CHIP_STATES: Readonly<Record<RepoChip, readonly RepoState[]>> = {
  all: REPO_STATES,
  attention: ATTENTION_STATES,
  running: RUNNING_STATES,
  done: DONE_STATES,
};

export interface ChipCount {
  readonly chip: RepoChip;
  readonly label: string;
  readonly count: number;
}

export function listRepoChips(batch: BatchSummary): ChipCount[] {
  return CHIPS.map((chip) => ({
    chip,
    label: CHIP_LABELS[chip],
    count: countRepos(batch, CHIP_STATES[chip]),
  }));
}

export function filterRepos(
  batch: BatchSummary,
  filter: RepoFilter,
  workspaces: readonly Served[],
): RepoProgress[] {
  const states = CHIP_STATES[filter.chip];
  const text = filter.text.toLowerCase();
  const names = (progress: RepoProgress) => [progress.repo, nameRepo(progress, workspaces)];
  return batch.repos.filter(
    (progress) =>
      states.includes(progress.state) &&
      names(progress).some((name) => name.toLowerCase().includes(text)),
  );
}

export function wordNoMatch(shown: readonly RepoProgress[]): string | null {
  return shown.length === 0 ? NO_MATCH : null;
}

export function countDone(batch: BatchSummary): number {
  return countRepos(batch, DONE_STATES);
}

export function nameBatchSession(name: string): string {
  return `batch: ${name}`;
}

export function findBatchSession(
  progress: RepoProgress,
  name: string,
  workspaces: readonly Served[],
): Attach | null {
  const workspace = findRepoWorkspace(progress, workspaces);
  const session = workspace?.sessions.find((summary) => summary.name === nameBatchSession(name));
  if (workspace === null || session === undefined) {
    return null;
  }
  return { type: "attach", workspace: workspace.id, session: session.id };
}

export function findBatchedWorkspaces(
  batches: readonly BatchSummary[],
  workspaces: readonly Served[],
): Set<string> {
  const repos = batches.flatMap((batch) => batch.repos.map((progress) => progress.workspace_id));
  const hubs = batches.map((batch) => findHubWorkspace(batch, workspaces));
  return new Set([...repos, ...hubs].filter((id): id is string => id !== null));
}

function findHubWorkspace(batch: BatchSummary, workspaces: readonly Served[]): string | null {
  const hub = batch.spec.hub;
  if (!hub) {
    return null;
  }
  return findAddedWorkspace(workspaces, hub)?.id ?? null;
}

export function wordStopNow(batch: BatchSummary): string {
  const running = countRepos(batch, RUNNING_STATES);
  return `Cancel the running work in ${countNoun(running, "repository", "repositories")}?`;
}

export function wordDelete(name: string): string {
  return `Delete batch ${name}? Its sessions are kept.`;
}

export function confirmStopNow(batch: BatchSummary): ConfirmNotice {
  return noticeConfirm({ title: STOP_NOW_TITLE, message: wordStopNow(batch), yes: STOP_NOW_YES });
}

export function confirmDeleteBatch(name: string): ConfirmNotice {
  return noticeConfirm({
    title: DELETE_BATCH_TITLE,
    message: wordDelete(name),
    yes: DELETE_BATCH_YES,
  });
}

export type ToastSeverity = "information" | "warning";

export const TOAST_LOOKS: Readonly<Record<ToastSeverity, StatusLook>> = {
  information: "done",
  warning: "failed",
};

export interface Toast {
  readonly message: string;
  readonly severity: ToastSeverity;
}

export function wordBatchFinish(event: BatchFinished): Toast {
  const { name, done, stuck, failed } = event;
  return {
    message: `Batch ${name} finished: ${done} done, ${stuck} stuck, ${failed} failed.`,
    severity: stuck || failed ? "warning" : "information",
  };
}

export const TOASTS_LABEL = "Notifications";
