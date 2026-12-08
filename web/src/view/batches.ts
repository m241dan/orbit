/**
 * The batches' wording and rules, ported from `orbit.protocol.batches`, `orbit.tui.view.batches`,
 * the batch rows of `orbit.tui.view.workspaces` and `orbit.tui.view.batch_end`: a batch's row and
 * its repositories', the workspaces the batches hold, which acts apply to a batch, what stopping it
 * now and deleting it ask, the batch session a repository's row opens, and the toast a batch
 * finishing shows.
 */

import type { Attach, BatchFinished, BatchSummary, RepoProgress, StageSpec } from "../protocol";
import { CONFIRM_NO, type ConfirmNotice, confirmHint } from "./confirm";
import type { StatusLook } from "./status";
import { findAddedWorkspace } from "./workspaces";

/** What joins the parts of a batch's line and a repository's. */
export const SEPARATOR = " · ";
/** What a batch's row in the workspace picker starts with, before its name. */
export const BATCH_PREFIX = "Batch ";
/** The batch view's title. */
export const BATCH_TITLE = "Batch";
/** The batch view's keys, under its list. */
export const BATCH_HINT =
  "j/k move · enter open · s stop · S stop now · r resume · x delete · esc back";
/** What the batch view's buttons say, each doing what its key does. */
export const BATCH_BUTTONS: Readonly<Record<BatchAction, string>> = {
  stop: "Stop",
  stop_now: "Stop now",
  resume: "Resume",
  delete: "Delete",
};
/** What the batch view's button going back to the workspace picker says. */
export const BATCH_BACK_LABEL = "Back";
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

/** The counts a batch's line gives besides those done, each with the states it counts, in order. */
const COUNTED: readonly (readonly [string, readonly RepoState[]])[] = [
  ["running", ["running", "cloning"]],
  ["waiting", ["waiting"]],
  ["stuck", ["stuck"]],
  ["failed", ["failed"]],
];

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
  const count = (states: readonly RepoState[]) =>
    batch.repos.filter((progress) => states.includes(progress.state)).length;
  const counts = COUNTED.map(([label, states]) => [label, count(states)] as const);
  return [
    batch.state,
    `${count(["done"])}/${batch.repos.length} done`,
    ...counts.filter(([, number]) => number > 0).map(([label, number]) => `${number} ${label}`),
  ];
}

/** The row saying `batch`: `Batch bug-sweep · running · 37/100 done · 4 running · 2 stuck`. */
export function wordBatch(batch: BatchSummary): string {
  return [BATCH_PREFIX + batch.name, ...wordBatchParts(batch)].join(SEPARATOR);
}

/**
 * The stage at index `stage` of `stages`, counted from 1 with its title, such as `stage 2/4 Find
 * bugs`; the last for an index past them, as a repository done is.
 */
export function wordStage(stage: number, stages: readonly StageSpec[]): string {
  const shown = Math.min(stage, stages.length - 1);
  const title = stages[shown]?.title ?? "";
  return `stage ${shown + 1}/${stages.length} ${title}`.trimEnd();
}

/** The state `progress` gives, with its reason for one stuck, failed or waiting: `stuck: no tests`. */
export function wordRepoState(progress: RepoProgress): string {
  if (REASONED.includes(progress.state) && progress.reason) {
    return `${progress.state}: ${progress.reason}`;
  }
  return progress.state;
}

/**
 * The parts of a repository's line after its name, for a batch with `stages`, as `progress` says:
 * its stage, its state with its reason, and its run's phase once it has one.
 */
export function wordRepoParts(progress: RepoProgress, stages: readonly StageSpec[]): string[] {
  const phase = progress.phase ? [`phase ${progress.phase}`] : [];
  return [wordStage(progress.stage, stages), wordRepoState(progress), ...phase];
}

/** What the batch rules read of a workspace served: its id, label, path and sessions. */
export interface Served {
  readonly id: string;
  readonly label: string;
  readonly path: string | null;
  readonly sessions: readonly { readonly id: string; readonly name: string }[];
}

/**
 * The batch view's row for a repository of a batch with `stages`, as `progress` says: its
 * workspace's label among `workspaces` once served, else its entry, then `wordRepoParts`, such as
 * `one · stage 2/4 Find bugs · running · phase 3`.
 */
export function wordRepo(
  progress: RepoProgress,
  stages: readonly StageSpec[],
  workspaces: readonly Served[],
): string {
  const entry = workspaces.find((workspace) => workspace.id === progress.workspace_id);
  const name = entry === undefined ? progress.repo : entry.label;
  return [name, ...wordRepoParts(progress, stages)].join(SEPARATOR);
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
  const entry = workspaces.find((workspace) => workspace.id === progress.workspace_id);
  const session = entry?.sessions.find((summary) => summary.name === nameBatchSession(name));
  if (entry === undefined || session === undefined) {
    return null;
  }
  return { type: "attach", workspace: entry.id, session: session.id };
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

/** The question stopping `batch` now asks: `Cancel the running work in 3 repositories?`. */
export function wordStopNow(batch: BatchSummary): string {
  const running = batch.repos.filter((progress) => progress.state === "running").length;
  const noun = running === 1 ? "repository" : "repositories";
  return `Cancel the running work in ${running} ${noun}?`;
}

/** The question deleting the batch `name` asks. */
export function wordDelete(name: string): string {
  return `Delete batch ${name}? Its sessions are kept.`;
}

/** The modal asking before stopping `batch` now, cancelling first, so `esc` and a stray `enter` don't. */
export function confirmStopNow(batch: BatchSummary): ConfirmNotice {
  return {
    title: STOP_NOW_TITLE,
    message: `${wordStopNow(batch)} (${confirmHint(STOP_NOW_YES)})`,
    choices: [CONFIRM_NO, STOP_NOW_YES],
    primary: STOP_NOW_YES,
  };
}

/** The modal asking before deleting the batch `name`, cancelling first. */
export function confirmDeleteBatch(name: string): ConfirmNotice {
  return {
    title: DELETE_BATCH_TITLE,
    message: `${wordDelete(name)} (${confirmHint(DELETE_BATCH_YES)})`,
    choices: [CONFIRM_NO, DELETE_BATCH_YES],
    primary: DELETE_BATCH_YES,
  };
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
