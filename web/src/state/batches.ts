/**
 * The batch view as the user moves through it, as `orbit.tui.view.batches.BatchList` follows it:
 * the batch it shows, its filter, its highlight, the note under its list, and the confirmation it
 * asks; and
 * the dialog starting a batch from files chosen in the browser.
 */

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

/** What the batch view asks over its list: nothing, whether to stop the batch now, or to delete it. */
export type BatchAsking = "nothing" | "stop_now" | "delete";

/**
 * The batch view: closed, or open on the batch `name`, its table showing the repositories `filter`
 * keeps, the row `highlighted` among those shown, the `note` under its list, such as why a change
 * was refused, and what it's `asking`.
 */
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

/** The batch view while it's open. */
export type OpenBatchView = Extract<BatchView, { kind: "open" }>;

/** The batch view closed. */
export const BATCH_CLOSED: BatchView = { kind: "closed" };

/** The batch view open on the batch `name`, showing every repository, the first highlighted. */
export function openBatchView(name: string): BatchView {
  return { kind: "open", name, filter: NO_FILTER, highlighted: 0, note: null, asking: "nothing" };
}

/** `view` with its chip `chip` pressed and the first row it shows highlighted, if it's open. */
export function pressBatchChip(view: BatchView, chip: RepoChip): BatchView {
  return view.kind === "closed"
    ? view
    : { ...view, filter: { ...view.filter, chip }, highlighted: 0 };
}

/** `view` filtering its repositories by `text` and the first row it shows highlighted, if it's open. */
export function filterBatchView(view: BatchView, text: string): BatchView {
  return view.kind === "closed"
    ? view
    : { ...view, filter: { ...view.filter, text }, highlighted: 0 };
}

/** `view` with row `index` highlighted, kept within its `rows`, if it's open. */
export function highlightBatchView(view: BatchView, index: number, rows: number): BatchView {
  if (view.kind === "closed") {
    return view;
  }
  return { ...view, highlighted: Math.max(0, Math.min(index, rows - 1)) };
}

/** `view` with its highlight moved `by` rows, kept within its `rows`, if it's open. */
export function moveBatchView(view: BatchView, by: number, rows: number): BatchView {
  return view.kind === "closed" ? view : highlightBatchView(view, view.highlighted + by, rows);
}

/** `view` with `note` under its list, or none there for `null`, if it's open. */
export function noteBatchView(view: BatchView, note: string | null): BatchView {
  return view.kind === "closed" ? view : { ...view, note };
}

/** `view` asking `asking` over its list, if it's open. */
export function askBatchView(view: BatchView, asking: BatchAsking): BatchView {
  return view.kind === "closed" ? view : { ...view, asking };
}

/**
 * `view` once the batches `before` are `after`, their repositories named among `workspaces`:
 * closed once its batch is gone, else with the highlight kept on the repository it was on, or
 * where it was, within the rows its filter shows.
 */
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

/**
 * The dialog starting a batch from files: closed, or open holding the files `chosen` so far and
 * the `note` saying why the server refused the batch, if it did.
 */
export type BatchStart =
  | { readonly kind: "closed" }
  | {
      readonly kind: "open";
      readonly chosen: readonly ChosenFile[];
      readonly note: string | null;
    };

/** The dialog starting a batch closed. */
export const START_CLOSED: BatchStart = { kind: "closed" };

/** The dialog starting a batch as it opens, holding no files. */
export const START_OPENED: BatchStart = { kind: "open", chosen: [], note: null };

/**
 * `start` once the files `chosen` are chosen, if it's open: holding them in place of those of
 * their names, the note cleared.
 */
export function chooseFiles(start: BatchStart, chosen: readonly ChosenFile[]): BatchStart {
  return start.kind === "closed"
    ? start
    : { ...start, chosen: keepChosen(start.chosen, chosen), note: null };
}

/** `start` saying `note`, or nothing for `null`, if it's open. */
export function noteStart(start: BatchStart, note: string | null): BatchStart {
  return start.kind === "closed" ? start : { ...start, note };
}
