import type { BatchSummary } from "../protocol";
import {
  filterRepos,
  findBatch,
  NO_FILTER,
  type RepoChip,
  type RepoFilter,
  type Served,
} from "../view/batches";
import { type ChosenFile, keepChosen } from "../view/batchStart";
import { keptHighlight } from "../view/keptHighlight";

export type BatchAsking = "nothing" | "stop_now" | "delete";

export type BatchView =
  | { readonly kind: "closed" }
  | {
      readonly kind: "open";
      readonly name: string;
      readonly filter: RepoFilter;
      readonly highlighted: number;
      readonly note: string | null;
      readonly asking: BatchAsking;
    };

export type OpenBatchView = Extract<BatchView, { kind: "open" }>;

export const BATCH_CLOSED: BatchView = { kind: "closed" };

export function openBatchView(name: string): BatchView {
  return { kind: "open", name, filter: NO_FILTER, highlighted: 0, note: null, asking: "nothing" };
}

export function pressBatchChip(view: BatchView, chip: RepoChip): BatchView {
  return view.kind === "closed"
    ? view
    : { ...view, filter: { ...view.filter, chip }, highlighted: 0 };
}

export function filterBatchView(view: BatchView, text: string): BatchView {
  return view.kind === "closed"
    ? view
    : { ...view, filter: { ...view.filter, text }, highlighted: 0 };
}

export function highlightBatchView(view: BatchView, index: number, rows: number): BatchView {
  if (view.kind === "closed") {
    return view;
  }
  return { ...view, highlighted: Math.max(0, Math.min(index, rows - 1)) };
}

export function moveBatchView(view: BatchView, by: number, rows: number): BatchView {
  return view.kind === "closed" ? view : highlightBatchView(view, view.highlighted + by, rows);
}

export function noteBatchView(view: BatchView, note: string | null): BatchView {
  return view.kind === "closed" ? view : { ...view, note };
}

export function askBatchView(view: BatchView, asking: BatchAsking): BatchView {
  return view.kind === "closed" ? view : { ...view, asking };
}

export function followBatchView(
  view: BatchView,
  before: readonly BatchSummary[],
  after: readonly BatchSummary[],
  workspaces: readonly Served[],
): BatchView {
  if (view.kind === "closed") {
    return view;
  }
  const batch = findBatch(after, view.name);
  if (batch === null) {
    return BATCH_CLOSED;
  }
  const listKeys = (summary: BatchSummary | null) =>
    summary === null
      ? []
      : filterRepos(summary, view.filter, workspaces).map((progress) => progress.repo);
  const keys = listKeys(batch);
  const shown = listKeys(findBatch(before, view.name));
  const highlighted = keptHighlight(shown, view.highlighted, keys);
  return highlightBatchView(view, highlighted, keys.length);
}

export type BatchStart =
  | { readonly kind: "closed" }
  | {
      readonly kind: "open";
      readonly chosen: readonly ChosenFile[];
      readonly note: string | null;
    };

export const START_CLOSED: BatchStart = { kind: "closed" };

export const START_OPENED: BatchStart = { kind: "open", chosen: [], note: null };

export function chooseFiles(start: BatchStart, chosen: readonly ChosenFile[]): BatchStart {
  return start.kind === "closed"
    ? start
    : { ...start, chosen: keepChosen(start.chosen, chosen), note: null };
}

export function noteStart(start: BatchStart, note: string | null): BatchStart {
  return start.kind === "closed" ? start : { ...start, note };
}
