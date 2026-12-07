/** The batch view's state: its highlight, note and question, and following the batches. */

import type { BatchSummary } from "../protocol";
import {
  askBatchView,
  BATCH_CLOSED,
  chooseFiles,
  followBatchView,
  highlightBatchView,
  moveBatchView,
  noteBatchView,
  noteStart,
  openBatchView,
  START_CLOSED,
  START_OPENED,
} from "./batches";

/** The batch `name` over the repositories `repos`. */
function batch(name: string, ...repos: string[]): BatchSummary {
  const progress = repos.map((repo) => ({
    repo,
    workspace_id: null,
    stage: 0,
    state: "queued" as const,
    reason: "",
    phase: 0,
  }));
  return { name, state: "running", repos: progress, spec: { name } };
}

test("a closed view stays closed whatever happens to it", () => {
  expect(highlightBatchView(BATCH_CLOSED, 1, 3)).toBe(BATCH_CLOSED);
  expect(moveBatchView(BATCH_CLOSED, 1, 3)).toBe(BATCH_CLOSED);
  expect(noteBatchView(BATCH_CLOSED, "no")).toBe(BATCH_CLOSED);
  expect(askBatchView(BATCH_CLOSED, "delete")).toBe(BATCH_CLOSED);
  expect(followBatchView(BATCH_CLOSED, [], [batch("a")])).toBe(BATCH_CLOSED);
});

test("an open view's highlight moves within its rows", () => {
  const view = openBatchView("a");

  expect(moveBatchView(view, 5, 3)).toEqual({ ...view, highlighted: 2 });
  expect(moveBatchView(view, -1, 3)).toEqual(view);
  expect(highlightBatchView(view, 3, 0)).toEqual(view);
});

test("an open view notes and asks", () => {
  const view = openBatchView("a");

  expect(noteBatchView(view, "no")).toEqual({ ...view, note: "no" });
  expect(askBatchView(view, "stop_now")).toEqual({ ...view, asking: "stop_now" });
});

test("following the batches keeps the highlight on its repository, and closes once it's gone", () => {
  const view = highlightBatchView(openBatchView("a"), 1, 2);
  const before = [batch("a", "/one", "/two")];

  expect(followBatchView(view, before, [batch("a", "/two", "/one")])).toEqual({
    ...view,
    highlighted: 0,
  });
  expect(followBatchView(view, [], [batch("a", "/one", "/two")])).toEqual({
    ...view,
    highlighted: 1,
  });
  expect(followBatchView(view, before, [batch("b")])).toBe(BATCH_CLOSED);
});

test("the dialog starting a batch stays closed whatever's chosen or said", () => {
  expect(chooseFiles(START_CLOSED, [{ name: "a.toml", text: "" }])).toBe(START_CLOSED);
  expect(noteStart(START_CLOSED, "no")).toBe(START_CLOSED);
});

test("choosing files clears what the dialog said", () => {
  const said = noteStart(START_OPENED, "no");

  expect(chooseFiles(said, [{ name: "a.toml", text: "x" }])).toEqual({
    kind: "open",
    chosen: [{ name: "a.toml", text: "x" }],
    note: null,
  });
});
