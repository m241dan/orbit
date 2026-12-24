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
import { changeOpen } from "./open";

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
  return changeOpen(view, (open) => ({
    ...open,
    filter: { ...open.filter, chip },
    highlighted: 0,
  }));
}

export function filterBatchView(view: BatchView, text: string): BatchView {
  return changeOpen(view, (open) => ({
    ...open,
    filter: { ...open.filter, text },
    highlighted: 0,
  }));
}

export function highlightBatchView(view: BatchView, index: number, rows: number): BatchView {
  return changeOpen(view, (open) => ({
    ...open,
    highlighted: Math.max(0, Math.min(index, rows - 1)),
  }));
}

export function moveBatchView(view: BatchView, by: number, rows: number): BatchView {
  return changeOpen(view, (open) => highlightBatchView(open, open.highlighted + by, rows));
}

export function noteBatchView(view: BatchView, note: string | null): BatchView {
  return changeOpen(view, (open) => ({ ...open, note }));
}

export function askBatchView(view: BatchView, asking: BatchAsking): BatchView {
  return changeOpen(view, (open) => ({ ...open, asking }));
}

export function followBatchView(
  view: BatchView,
  before: readonly BatchSummary[],
  after: readonly BatchSummary[],
  workspaces: readonly Served[],
): BatchView {
  return changeOpen(view, (open) => {
    const batch = findBatch(after, open.name);
    if (batch === null) {
      return BATCH_CLOSED;
    }
    const listKeys = (summary: BatchSummary | null) =>
      summary === null
        ? []
        : filterRepos(summary, open.filter, workspaces).map((progress) => progress.repo);
    const keys = listKeys(batch);
    const shown = listKeys(findBatch(before, open.name));
    const highlighted = keptHighlight(shown, open.highlighted, keys);
    return highlightBatchView(open, highlighted, keys.length);
  });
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
  return changeOpen(start, (open) => ({
    ...open,
    chosen: keepChosen(open.chosen, chosen),
    note: null,
  }));
}

export function noteStart(start: BatchStart, note: string | null): BatchStart {
  return changeOpen(start, (open) => ({ ...open, note }));
}
