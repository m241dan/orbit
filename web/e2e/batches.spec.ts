/** The batches: a batch's row in the workspace picker, its view, and the toast as it finishes. */

import { expect, type Page, test } from "@playwright/test";
import type { BatchSummary, WorkspaceEntry } from "../src/protocol";
import { conversationOf, openApp, rowsOf, servedWith, viewServed } from "./support/journey";

/** The workspace serving the batch's first repository, with its batch session. */
const ONE: WorkspaceEntry = {
  id: "w3",
  label: "one",
  path: "/src/one",
  sessions: [
    { id: "s8", name: "today", active: true },
    { id: "s9", name: "batch: bug-sweep" },
  ],
};

/** The running batch `bug-sweep`, running in `one` and queued for `/code/two`. */
const SWEEP: BatchSummary = {
  name: "bug-sweep",
  state: "running",
  spec: {
    name: "bug-sweep",
    repos: ["/src/one", "/code/two"],
    stages: [{ title: "Find bugs", goal: "Find them." }],
  },
  repos: [
    { repo: "/src/one", workspace_id: "w3", stage: 0, state: "running", reason: "", phase: 2 },
    { repo: "/code/two", workspace_id: null, stage: 0, state: "queued", reason: "", phase: 0 },
  ],
};

test("a batch opens from the picker, stops, stops now, resumes, opens a repository's session and toasts as it finishes", {
  tag: ["@key:j", "@key:enter", "@key:s", "@key:S", "@key:n", "@key:y"],
}, async ({ page }) => {
  const served = servedWith();
  const plane = await openApp(page, {
    ...served,
    workspaces: [...served.workspaces, ONE],
    batches: [SWEEP],
  });
  const workspaces = page.getByRole("dialog", { name: "Workspaces" });
  await expect(rowsOf(workspaces)).toHaveText([
    /^orbit/,
    /^notes/,
    "Batch bug-sweep · running · 0/2 done · 1 running",
    "Start a batch from a file…",
    "Add a path or URL…",
  ]);

  await page.keyboard.press("j");
  await page.keyboard.press("j");
  await page.keyboard.press("Enter");
  const batch = page.getByRole("dialog", { name: "Batch" });
  const repos = batch.locator("tbody tr");
  await expect(batch.getByText("2 repositories · 1 stage")).toBeVisible();
  await expect(repos.first().getByRole("cell")).toHaveText([
    "one",
    "1/1 Find bugs",
    "running phase 2",
    "Open session",
  ]);
  await expect(repos.last().getByRole("cell")).toHaveText([
    "/code/two",
    "1/1 Find bugs",
    "queued",
    "no session yet",
  ]);
  await expect(repos.last().getByRole("button")).toHaveCount(0);
  await expect(batch.getByText(/j\/k move/)).toHaveCount(0);

  await page.keyboard.press("s");
  expect((await plane.next("stop_batch")).payload).toEqual({
    type: "stop_batch",
    name: "bug-sweep",
    mode: "finish",
  });
  await expect(batch.locator("header .pill")).toHaveText("stopped");

  await page.keyboard.press("Shift+S");
  const question = page.getByRole("alertdialog", { name: "Stop the batch now" });
  await expect(question).toContainText("Cancel the running work in 1 repository?");
  await page.keyboard.press("n");
  await expect(question).toBeHidden();
  expect(plane.sent("stop_batch")).toHaveLength(1);
  await page.keyboard.press("Shift+S");
  await expect(question).toBeVisible();
  await page.keyboard.press("y");
  await expect(question).toBeHidden();
  expect((await plane.next("stop_batch", 1)).payload).toEqual({
    type: "stop_batch",
    name: "bug-sweep",
    mode: "now",
  });
  await expect(batch.locator("header .pill")).toHaveText("stopped");

  await batch.getByRole("button", { name: "Resume" }).click();
  expect((await plane.next("resume_batch")).payload).toEqual({
    type: "resume_batch",
    name: "bug-sweep",
  });
  expect(plane.sent("stop_batch")).toHaveLength(2);
  await expect(batch.locator("header .pill")).toHaveText("running");

  await page.keyboard.press("Enter");
  expect((await plane.next("attach")).payload).toEqual({
    type: "attach",
    workspace: "w3",
    session: "s9",
  });
  await expect(conversationOf(page, "batch: bug-sweep")).toBeVisible();
  await expect(batch).toBeHidden();

  plane.finishBatch("bug-sweep");
  const toast = page.getByRole("button", {
    name: "Batch bug-sweep finished: 0 done, 0 stuck, 0 failed.",
  });
  await expect(toast).toBeVisible();
  await toast.click();
  await expect(toast).toBeHidden();
});

/** The stuck batch `lint`, stuck in `one`, with its batch session there. */
const LINT: BatchSummary = {
  name: "lint",
  state: "finished",
  spec: { name: "lint", repos: ["/src/one"], stages: [{ title: "Lint", goal: "Lint it." }] },
  repos: [
    {
      repo: "/src/one",
      workspace_id: "w3",
      stage: 0,
      state: "stuck",
      reason: "the planner planned nothing more",
      phase: 1,
    },
  ],
};

/** The page on `auth rework`, served the workspace `one` and the batch `lint`. */
async function serveViewingLint(page: Page) {
  const served = servedWith();
  const one = { ...ONE, sessions: [{ id: "s9", name: "batch: lint" }] };
  return viewServed(page, { ...served, workspaces: [...served.workspaces, one], batches: [LINT] });
}

/** Open the batch view of the batch after the workspaces in the workspace picker. */
async function openBatchView(page: Page) {
  await page.keyboard.press("Alt+w");
  await expect(page.getByRole("dialog", { name: "Workspaces" })).toBeVisible();
  await page.keyboard.press("j");
  await page.keyboard.press("j");
  await page.keyboard.press("Enter");
  return page.getByRole("dialog", { name: "Batch" });
}

test("a batch page hides the sidebar, shows a stuck repository's pill and reason, and esc twice brings the sidebar back", {
  tag: ["@key:alt+w", "@key:j", "@key:enter", "@key:esc"],
}, async ({ page }) => {
  await serveViewingLint(page);
  const sidebar = page.getByRole("complementary", { name: "Sidebar" });
  await expect(sidebar).toBeVisible();

  const batch = await openBatchView(page);
  await expect(batch).toBeVisible();
  await expect(sidebar).toBeHidden();
  const stuck = batch.locator("tbody tr").first();
  await expect(stuck.locator(".pill.warn")).toHaveText("stuck");
  await expect(stuck.getByText("the planner planned nothing more")).toBeVisible();

  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog", { name: "Workspaces" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog", { name: "Workspaces" })).toBeHidden();
  await expect(sidebar).toBeVisible();
});

test("a sidebar ctrl+b hid stays hidden after the batch page closes", {
  tag: ["@key:ctrl+b", "@key:alt+w", "@key:esc"],
}, async ({ page }) => {
  await serveViewingLint(page);
  const sidebar = page.getByRole("complementary", { name: "Sidebar" });
  await page.keyboard.press("Control+b");
  await expect(sidebar).toBeHidden();

  const batch = await openBatchView(page);
  await expect(batch).toBeVisible();
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");

  await expect(page.getByRole("dialog", { name: "Workspaces" })).toBeHidden();
  await expect(sidebar).toBeHidden();
});
