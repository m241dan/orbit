import type { BatchSummary } from "../protocol";
import { PICKER_OPENED } from "../testing/picker";
import { type AppState, INITIAL_STATE, reduce } from "./app";
import { openBatchView } from "./batches";
import { NOWHERE } from "./place";
import { openReports, REPORTS_CLOSED } from "./reports";
import {
  findOpenBatch,
  findShownBatch,
  findShownSessions,
  isBatchShown,
  isPageShown,
  isRightPanelShown,
  isSidebarShown,
  isTabStripShown,
} from "./shown";

const SWEEP: BatchSummary = {
  name: "bug-sweep",
  state: "running",
  repos: [
    { repo: "/repos/a", state: "queued", phase: 0, stage: 0, reason: "", workspace_id: null },
  ],
  spec: { name: "bug-sweep" },
};

const IN_WORKSPACE: AppState = {
  ...INITIAL_STATE,
  serverVersion: "1.0",
  place: { ...NOWHERE, workspace: "w1" },
};

const BATCH_OPEN: AppState = {
  ...IN_WORKSPACE,
  batches: [SWEEP],
  picker: { ...PICKER_OPENED, batch: openBatchView("bug-sweep") },
};

const REPORTS_OPEN: AppState = { ...IN_WORKSPACE, reports: openReports(REPORTS_CLOSED) };

const DETAIL_OPEN: AppState = {
  ...IN_WORKSPACE,
  sidebar: "hidden",
  detail: { kind: "open", note: null },
};

test.each<[string, AppState, boolean]>([
  ["with the picker closed", INITIAL_STATE, false],
  ["with the picker open on no batch", { ...INITIAL_STATE, picker: PICKER_OPENED }, false],
  ["with a view whose batch is gone", { ...BATCH_OPEN, batches: [] }, false],
  ["with a view on a listed batch", BATCH_OPEN, true],
])("a batch shows %s: %s", (_, state, shown) => {
  expect(isBatchShown(state)).toBe(shown);
  expect(findOpenBatch(state) !== null).toBe(shown);
  expect(findShownBatch(state) !== null).toBe(shown);
});

test("the shown batch carries its view, its summary and its repos' rows", () => {
  const shown = findShownBatch(BATCH_OPEN);

  expect(shown?.view.name).toBe("bug-sweep");
  expect(shown?.batch).toBe(SWEEP);
  expect(shown?.rows).toEqual(SWEEP.repos);
});

test("a closed session picker shows no sessions", () => {
  expect(findShownSessions(INITIAL_STATE)).toBeNull();
});

test("an open session picker shows its picker and its rows", () => {
  const state = reduce(IN_WORKSPACE, { kind: "sessionsOpened", workspace: "w1" });
  const shown = findShownSessions(state);

  expect(shown?.picker).toBe(state.sessions);
  expect(shown?.rows).toBeDefined();
});

test.each<[string, AppState, boolean]>([
  ["nothing is open", IN_WORKSPACE, false],
  ["a batch is shown", BATCH_OPEN, true],
  ["the reports are open", REPORTS_OPEN, true],
  ["a view's batch is gone", { ...BATCH_OPEN, batches: [] }, false],
])("a page is shown when %s: %s", (_, state, shown) => {
  expect(isPageShown(state)).toBe(shown);
});

test.each<[string, AppState, boolean]>([
  ["shown in a workspace", IN_WORKSPACE, true],
  ["hidden in a workspace", { ...IN_WORKSPACE, sidebar: "hidden" }, false],
  ["shown before the server's welcome", { ...IN_WORKSPACE, serverVersion: null }, false],
  ["shown with no workspace", { ...IN_WORKSPACE, place: NOWHERE }, false],
])("the sidebar set %s shows: %s", (_, state, shown) => {
  expect(isSidebarShown(state)).toBe(shown);
});

test.each<[string, AppState, boolean]>([
  ["the sidebar shows", IN_WORKSPACE, true],
  ["the detail pane is open", DETAIL_OPEN, true],
  [
    "the sidebar is hidden and the detail pane closed",
    { ...IN_WORKSPACE, sidebar: "hidden" },
    false,
  ],
  ["a batch page hides the sidebar", BATCH_OPEN, false],
  [
    "the reports page hides the detail pane",
    { ...DETAIL_OPEN, reports: REPORTS_OPEN.reports },
    false,
  ],
])("the right panel shows when %s: %s", (_, state, shown) => {
  expect(isRightPanelShown(state)).toBe(shown);
});

test.each<[string, AppState, boolean]>([
  ["the conversation in a workspace", IN_WORKSPACE, true],
  [
    "the flow in a workspace",
    { ...IN_WORKSPACE, flow: { ...IN_WORKSPACE.flow, view: "flow" } },
    false,
  ],
  ["the conversation with no workspace", { ...IN_WORKSPACE, place: NOWHERE }, false],
])("the tab strip shows over %s: %s", (_, state, shown) => {
  expect(isTabStripShown(state)).toBe(shown);
});
