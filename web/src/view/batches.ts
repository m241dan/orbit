/**
 * The batches' wording and rules, ported from `orbit.protocol.batches`, `orbit.tui.view.batches`,
 * the batch rows of `orbit.tui.view.workspaces` and `orbit.tui.view.batch_end`: a batch's row, its
 * page's counts and its repositories' cells, the workspaces the batches hold, which acts apply to
 * a batch, what stopping it now and deleting it ask, the batch session a repository's row opens,
 * and the toast a batch finishing shows.
 */

import type { Attach, BatchFinished, BatchSummary, RepoProgress, StageSpec } from "../protocol";
import { type ConfirmNotice, noticeConfirm } from "./confirm";
import type { StatusLook, StatusShown } from "./status";
import { countNoun } from "./wording";
import { findAddedWorkspace } from "./workspaces";

/** What joins the parts of a batch's line and a repository's. */
export const SEPARATOR = " · ";
/** What a batch's row in the workspace picker starts with, before its name. */
export const BATCH_PREFIX = "Batch ";
/** The batch view's title. */
export const BATCH_TITLE = "Batch";
/** What the batch view's buttons say, each doing what its key does. */
export const BATCH_BUTTONS: Readonly<Record<BatchAction, string>> = {
  stop: "Stop",
  stop_now: "Stop now",
  resume: "Resume",
  delete: "Delete",
};
/** What the batch view's button going back to the workspace picker says. */
export const BATCH_BACK_LABEL = "Back";
/** What the batch page's button opening a repository's batch session says, as `enter` does. */
export const OPEN_SESSION_LABEL = "Open session";
/** The headings of the batch page's repository table, before the column of its buttons. */
export const REPO_COLUMNS: readonly string[] = ["Repository", "Stage", "State"];
/** What the batch page shows in place of a repository's Open session button before it has one. */
export const NO_SESSION_LABEL = "no session yet";
/** What the batch page's count of the repositories done says. */
export const DONE_LABEL = "Done";
/** What the box filtering the batch page's repositories says while it's empty. */
export const FILTER_PLACEHOLDER = "Filter repositories…";
/** The label of the box filtering the batch page's repositories. */
export const FILTER_LABEL = "Filter repositories";
/** The label of the batch page's chips, each keeping the repositories in some states. */
export const CHIPS_LABEL = "Repository states";
/** What the batch page's table says once no repository matches its filter. */
export const NO_MATCH = "No repositories match.";
/** What the batch view says of a repository without its batch session yet. */
export const NOT_STARTED = "Not started yet.";
/** The title asking before stopping a batch now. */
export const STOP_NOW_TITLE = "Stop the batch now";
/** What `y` does in the confirmation stopping a batch now. */
export const STOP_NOW_YES = "stop now";
/** The title asking before deleting a batch. */
export const DELETE_BATCH_TITLE = "Delete the batch";
/** What `y` does in the confirmation deleting a batch. */
export const DELETE_BATCH_YES = "delete";
/** How long a toast shows before it goes by itself, as long as the TUI's. */
export const TOAST_TIMEOUT_MS = 5_000;

type RepoState = RepoProgress["state"];
type BatchState = BatchSummary["state"];

/** The repository states counted as running: those running a stage and those being cloned. */
export const RUNNING_STATES: readonly RepoState[] = ["running", "cloning"];
/**
 * The repository states the batch page counts as waiting: for another session to be idle, or in
 * line; a batch's line counts only those `waiting`, as the TUI's does.
 */
export const WAITING_STATES: readonly RepoState[] = ["waiting", "queued"];
/** The repository states needing attention: stuck short of a stage's goal, or failed. */
export const ATTENTION_STATES: readonly RepoState[] = ["stuck", "failed"];
/** The repository states counted as done. */
export const DONE_STATES: readonly RepoState[] = ["done"];

/** How many of `batch`'s repositories are in one of `states`. */
export function countRepos(batch: BatchSummary, states: readonly RepoState[]): number {
  return batch.repos.filter((progress) => states.includes(progress.state)).length;
}

/**
 * The counts a batch's line gives besides those done, each with the states it counts, in order;
 * queued repositories go uncounted, as in the TUI's line.
 */
const COUNTED: readonly (readonly [string, readonly RepoState[]])[] = [
  ["running", RUNNING_STATES],
  // Only those `waiting`, not WAITING_STATES: the line leaves out queued ones, as the TUI's does.
  ["waiting", ["waiting"]],
  ["stuck", ["stuck"]],
  ["failed", ["failed"]],
];

/** The tone of each batch state's pill on its page. */
export const BATCH_TONES: Readonly<Record<BatchState, "running" | "warn" | "ok">> = {
  running: "running",
  stopped: "warn",
  finished: "ok",
};

/**
 * The tone each repository state shows in, wherever it shows: its pill, the batch page's count of
 * it and the progress bar, where the plain ones are left as the track.
 */
export const REPO_TONES: Readonly<Record<RepoState, PillTone>> = {
  queued: "plain",
  waiting: "plain",
  cloning: "running",
  running: "running",
  stuck: "warn",
  done: "ok",
  failed: "error",
};

/** Every repository state, in `REPO_TONES`' order. */
export const REPO_STATES = Object.keys(REPO_TONES) as RepoState[];

/** The repository states that show in `tone`, in `REPO_STATES`' order. */
export function listToneStates(tone: PillTone): RepoState[] {
  return REPO_STATES.filter((state) => REPO_TONES[state] === tone);
}

/** The tone of a pill on the batch page: plain, or that of the state it shows. */
export type PillTone = "plain" | "running" | "warn" | "ok" | "error";

/**
 * The counts the batch page gives besides those done, each with the states it counts and its tone,
 * the one their pills show.
 */
const PAGE_COUNTS: readonly (readonly [string, readonly RepoState[], PillTone])[] = [
  ["Running", RUNNING_STATES, REPO_TONES.running],
  ["Waiting", WAITING_STATES, REPO_TONES.waiting],
  ["Stuck", ["stuck"], REPO_TONES.stuck],
  ["Failed", ["failed"], REPO_TONES.failed],
];

/** The look of each repository state as an icon. */
const REPO_LOOKS: Readonly<Record<RepoState, StatusLook>> = {
  queued: "pending",
  waiting: "pending",
  cloning: "running",
  running: "running",
  stuck: "stopped",
  done: "done",
  failed: "failed",
};

/** The repository states a repository's line gives the reason for. */
const REASONED: readonly RepoState[] = ["stuck", "failed", "waiting"];

/** The acts the batch view's keys do to its batch: stop it, stop it now, resume it or delete it. */
export type BatchAction = "stop" | "stop_now" | "resume" | "delete";

/**
 * The states of a batch each action applies to; deleting a running batch is sent, for the server
 * to refuse saying why.
 */
const ACTIONABLE: Readonly<Record<BatchAction, readonly BatchState[]>> = {
  stop: ["running"],
  stop_now: ["running", "stopped"],
  resume: ["stopped", "finished"],
  delete: ["running", "stopped", "finished"],
};

/** Whether `act` applies to a batch in `state`. */
export function canAct(act: BatchAction, state: BatchState): boolean {
  return ACTIONABLE[act].includes(state);
}

/** The batch among `batches` named `name`, if there is one. */
export function findBatch(batches: readonly BatchSummary[], name: string): BatchSummary | null {
  return batches.find((batch) => batch.name === name) ?? null;
}

/**
 * The batches `kept` once `batch` is kept too: in place of the batch of its name, where that one
 * is, or after them all if there's none.
 */
export function putBatch(kept: readonly BatchSummary[], batch: BatchSummary): BatchSummary[] {
  if (kept.every((other) => other.name !== batch.name)) {
    return [...kept, batch];
  }
  return kept.map((other) => (other.name === batch.name ? batch : other));
}

/** The batches `kept` once the batch `name` is deleted, the others in their order. */
export function dropBatch(kept: readonly BatchSummary[], name: string): BatchSummary[] {
  return kept.filter((batch) => batch.name !== name);
}

/**
 * The parts of `batch`'s line after its name: its state, how many of its repositories are done,
 * then how many are running, waiting, stuck and failed, each only if any are, such as `running`,
 * `37/100 done`, `4 running`, `2 stuck`.
 */
export function wordBatchParts(batch: BatchSummary): string[] {
  const counts = COUNTED.map(([label, states]) => [label, countRepos(batch, states)] as const);
  return [
    batch.state,
    `${countDone(batch)}/${batch.repos.length} done`,
    ...counts.filter(([, number]) => number > 0).map(([label, number]) => `${number} ${label}`),
  ];
}

/** The row saying `batch`: `Batch bug-sweep · running · 37/100 done · 4 running · 2 stuck`. */
export function wordBatch(batch: BatchSummary): string {
  return [BATCH_PREFIX + batch.name, ...wordBatchParts(batch)].join(SEPARATOR);
}

/** The batch page's line under its name: `100 repositories · 4 stages`, from `batch`'s spec. */
export function wordBatchMeta(batch: BatchSummary): string {
  return [
    countNoun(batch.repos.length, "repository", "repositories"),
    countNoun(batch.spec.stages?.length ?? 0, "stage"),
  ].join(SEPARATOR);
}

/**
 * The stage at index `stage` of `stages`, counted from 1 with its title, such as `2/4 Find bugs`;
 * the last for an index past them, as a repository done is.
 */
export function wordStage(stage: number, stages: readonly StageSpec[]): string {
  const shown = Math.min(stage, stages.length - 1);
  const title = stages[shown]?.title ?? "";
  return `${shown + 1}/${stages.length} ${title}`.trimEnd();
}

/**
 * What the batch page says after `progress`'s state: its reason for one stuck, failed or waiting
 * (`no tests`), the phase a running one's run is in (`phase 3`), else nothing.
 */
export function wordRepoDetail(progress: RepoProgress): string {
  if (REASONED.includes(progress.state)) {
    return progress.reason;
  }
  return progress.state === "running" && progress.phase ? `phase ${progress.phase}` : "";
}

/** What the batch rules read of a workspace served: its id, label, path and sessions. */
export interface Served {
  readonly id: string;
  readonly label: string;
  readonly path: string | null;
  readonly sessions: readonly { readonly id: string; readonly name: string }[];
}

/**
 * The name of `progress`'s repository: its workspace's label among `workspaces` once served, else
 * its entry.
 */
export function nameRepo(progress: RepoProgress, workspaces: readonly Served[]): string {
  return findRepoWorkspace(progress, workspaces)?.label ?? progress.repo;
}

/** The workspace among `workspaces` serving `progress`'s repository, if it's served. */
export function findRepoWorkspace(
  progress: RepoProgress,
  workspaces: readonly Served[],
): Served | null {
  const id = progress.workspace_id;
  return id === null ? null : (mapWorkspaces(workspaces).get(id) ?? null);
}

/**
 * The workspaces indexed by id, built once for each array of them: a batch serves each of its
 * repositories as a workspace, so finding them one by one would cost repositories × workspaces.
 */
const WORKSPACE_INDEXES = new WeakMap<readonly Served[], ReadonlyMap<string, Served>>();

/** `workspaces` by id, the first of an id winning, as a search through them finds it. */
function mapWorkspaces(workspaces: readonly Served[]): ReadonlyMap<string, Served> {
  const cached = WORKSPACE_INDEXES.get(workspaces);
  if (cached !== undefined) {
    return cached;
  }
  const index = new Map(workspaces.toReversed().map((workspace) => [workspace.id, workspace]));
  WORKSPACE_INDEXES.set(workspaces, index);
  return index;
}

/** The look of a repository's state as an icon, named by the state itself. */
export function findRepoLook(state: RepoState): StatusShown {
  return { look: REPO_LOOKS[state], word: state };
}

/** A count on the batch page: what it counts, how many, and the tone it shows in. */
export interface BatchCount {
  readonly label: string;
  readonly count: number;
  readonly tone: PillTone;
}

/**
 * The counts the batch page gives of `batch`'s repositories after those done: running, waiting
 * (those queued too), stuck and failed, each even when none is.
 */
export function listBatchCounts(batch: BatchSummary): BatchCount[] {
  return PAGE_COUNTS.map(([label, states, tone]) => ({
    label,
    count: countRepos(batch, states),
    tone,
  }));
}

/** A chip over the batch page's table: all the repositories, those needing attention, running or done. */
export type RepoChip = "all" | "attention" | "running" | "done";

/** What the batch page's table keeps: the repositories of the `chip` pressed whose names hold `text`. */
export interface RepoFilter {
  readonly chip: RepoChip;
  readonly text: string;
}

/** The batch page's filter as it opens, keeping every repository. */
export const NO_FILTER: RepoFilter = { chip: "all", text: "" };

/** The chips, in order. */
const CHIPS: readonly RepoChip[] = ["all", "attention", "running", "done"];

/** What each chip says. */
const CHIP_LABELS: Readonly<Record<RepoChip, string>> = {
  all: "All",
  attention: "Needs attention",
  running: "Running",
  done: "Done",
};

/** The states each chip keeps. */
const CHIP_STATES: Readonly<Record<RepoChip, readonly RepoState[]>> = {
  all: REPO_STATES,
  attention: ATTENTION_STATES,
  running: RUNNING_STATES,
  done: DONE_STATES,
};

/** A chip over the batch page's table: which it is, what it says, and how many it keeps of all. */
export interface ChipCount {
  readonly chip: RepoChip;
  readonly label: string;
  readonly count: number;
}

/** The chips over `batch`'s table, in order, each counting the repositories it keeps of them all. */
export function listRepoChips(batch: BatchSummary): ChipCount[] {
  return CHIPS.map((chip) => ({
    chip,
    label: CHIP_LABELS[chip],
    count: countRepos(batch, CHIP_STATES[chip]),
  }));
}

/**
 * The repositories of `batch` that `filter` keeps, in order: in a state its chip keeps, their
 * entry or name among `workspaces` holding its text, whatever the case.
 */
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

/** What the batch page's table says over the repositories `shown`: that none matches, once none is. */
export function wordNoMatch(shown: readonly RepoProgress[]): string | null {
  return shown.length === 0 ? NO_MATCH : null;
}

/** How many of `batch`'s repositories are done. */
export function countDone(batch: BatchSummary): number {
  return countRepos(batch, DONE_STATES);
}

/** The name of the session the batch `name` runs in, in each of its repositories. */
export function nameBatchSession(name: string): string {
  return `batch: ${name}`;
}

/**
 * The `Attach` to the `batch: <name>` session of the batch `name` in `progress`'s repository, as
 * `workspaces` list it; none until it's served and has one.
 */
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

/**
 * The ids of the workspaces among `workspaces` that `batches` hold: each repository's, once
 * served, and each hub's, the workspace at its path.
 */
export function findBatchedWorkspaces(
  batches: readonly BatchSummary[],
  workspaces: readonly Served[],
): Set<string> {
  const repos = batches.flatMap((batch) => batch.repos.map((progress) => progress.workspace_id));
  const hubs = batches.map((batch) => findHubWorkspace(batch, workspaces));
  return new Set([...repos, ...hubs].filter((id): id is string => id !== null));
}

/** The id of the workspace among `workspaces` at `batch`'s hub, if it has one served. */
function findHubWorkspace(batch: BatchSummary, workspaces: readonly Served[]): string | null {
  const hub = batch.spec.hub;
  if (!hub) {
    return null;
  }
  return findAddedWorkspace(workspaces, hub)?.id ?? null;
}

/**
 * The question stopping `batch` now asks: `Cancel the running work in 3 repositories?`, counting
 * those running as the batch page does, cloning ones too.
 */
export function wordStopNow(batch: BatchSummary): string {
  const running = countRepos(batch, RUNNING_STATES);
  return `Cancel the running work in ${countNoun(running, "repository", "repositories")}?`;
}

/** The question deleting the batch `name` asks. */
export function wordDelete(name: string): string {
  return `Delete batch ${name}? Its sessions are kept.`;
}

/** The modal asking before stopping `batch` now, cancelling first, so `esc` and a stray `enter` don't. */
export function confirmStopNow(batch: BatchSummary): ConfirmNotice {
  return noticeConfirm({ title: STOP_NOW_TITLE, message: wordStopNow(batch), yes: STOP_NOW_YES });
}

/** The modal asking before deleting the batch `name`, cancelling first. */
export function confirmDeleteBatch(name: string): ConfirmNotice {
  return noticeConfirm({
    title: DELETE_BATCH_TITLE,
    message: wordDelete(name),
    yes: DELETE_BATCH_YES,
  });
}

/** How a toast shows: as news, or as a warning. */
export type ToastSeverity = "information" | "warning";

/** The status icon a toast shows with, by its severity: done for news, failed for a warning. */
export const TOAST_LOOKS: Readonly<Record<ToastSeverity, StatusLook>> = {
  information: "done",
  warning: "failed",
};

/** A toast saying `message`, shown with `severity`. */
export interface Toast {
  readonly message: string;
  readonly severity: ToastSeverity;
}

/**
 * The toast saying the batch `event` names finished, with how many of its repositories are done,
 * stuck and failed: news when none is stuck or failed, else a warning.
 */
export function wordBatchFinish(event: BatchFinished): Toast {
  const { name, done, stuck, failed } = event;
  return {
    message: `Batch ${name} finished: ${done} done, ${stuck} stuck, ${failed} failed.`,
    severity: stuck || failed ? "warning" : "information",
  };
}

/** The label of the region holding the toasts. */
export const TOASTS_LABEL = "Notifications";
