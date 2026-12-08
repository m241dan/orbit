/** The batches: a batch's row in the workspace picker, its view, and the toast as it finishes. */

import { expect, test } from "@playwright/test";
import type { BatchSummary, WorkspaceEntry } from "../src/protocol";
import { conversationOf, openApp, rowsOf, servedWith } from "./support/journey";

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
  await expect(repos.first().getByRole("cell")).toHaveText([
    "one",
    "stage 1/1 Find bugs",
    "running",
    "phase 2",
    "Open session",
  ]);
  await expect(repos.last().getByRole("cell")).toHaveText([
    "/code/two",
    "stage 1/1 Find bugs",
    "queued",
    "",
    "Open session",
  ]);

  await page.keyboard.press("s");
  expect((await plane.next("stop_batch")).payload).toEqual({
    type: "stop_batch",
    name: "bug-sweep",
    mode: "finish",
  });
  await expect(batch.getByText(/^Batch bug-sweep · stopped/)).toBeVisible();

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
  await expect(batch.getByText(/^Batch bug-sweep · stopped/)).toBeVisible();

  await batch.getByRole("button", { name: "Resume" }).click();
  expect((await plane.next("resume_batch")).payload).toEqual({
    type: "resume_batch",
    name: "bug-sweep",
  });
  expect(plane.sent("stop_batch")).toHaveLength(2);
  await expect(batch.getByText(/^Batch bug-sweep · running/)).toBeVisible();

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
