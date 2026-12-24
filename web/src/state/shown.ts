import type { BatchSummary, RepoProgress } from "../protocol";
import { filterRepos, findBatch } from "../view/batches";
import { type AppState, isWorkspaceShown, listSessionRows, type SessionsShown } from "./app";
import type { OpenBatchView } from "./batches";

export interface ShownBatch {
  readonly view: OpenBatchView;
  readonly batch: BatchSummary;
  readonly rows: readonly RepoProgress[];
}

export function findOpenBatch(state: AppState): Omit<ShownBatch, "rows"> | null {
  const picker = state.picker;
  if (picker.kind === "closed" || picker.batch.kind === "closed") {
    return null;
  }
  const view = picker.batch;
  const batch = findBatch(state.batches, view.name);
  return batch === null ? null : { view, batch };
}

export function isBatchShown(state: AppState): boolean {
  return findOpenBatch(state) !== null;
}

export function findShownBatch(state: AppState): ShownBatch | null {
  const open = findOpenBatch(state);
  return open === null
    ? null
    : { ...open, rows: filterRepos(open.batch, open.view.filter, state.workspaces) };
}

export function findShownSessions(state: AppState): SessionsShown | null {
  const picker = state.sessions;
  if (picker.kind === "closed") {
    return null;
  }
  return { picker, ...listSessionRows(state, picker) };
}

export function isPageShown(state: AppState): boolean {
  return isBatchShown(state) || state.reports.kind !== "closed";
}

export function isSidebarShown(state: AppState): boolean {
  return isWorkspaceShown(state) && state.sidebar === "shown";
}

export function isRightPanelShown(state: AppState): boolean {
  return !isPageShown(state) && (state.detail.kind === "open" || isSidebarShown(state));
}

export function isTabStripShown(state: AppState): boolean {
  return isWorkspaceShown(state) && state.flow.view === "conversation";
}
