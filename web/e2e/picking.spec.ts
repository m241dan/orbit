/** Connecting, then picking a workspace and a session, by keys and by mouse. */

import { expect, test } from "@playwright/test";
import { openApp, rowsOf, servedWith } from "./support/journey";

test("connecting shows the workspace picker, and keys pick a workspace and its session", {
  tag: ["@key:j", "@key:enter"],
}, async ({ page }) => {
  const plane = await openApp(page, servedWith());
  const workspaces = page.getByRole("dialog", { name: "Workspaces" });
  await expect(rowsOf(workspaces)).toHaveText([
    /^orbit · \/src\/orbit/,
    /^notes/,
    "Start a batch from a file…",
    "Add a path or URL…",
  ]);

  await page.keyboard.press("j");
  await page.keyboard.press("Enter");
  const sessions = page.getByRole("dialog", { name: "Sessions" });
  await expect(sessions.getByRole("button").first()).toHaveText(/^Resume drafts/);
  await page.keyboard.press("Enter");

  await expect(page.getByRole("heading", { name: "Conversation — drafts" })).toBeVisible();
  await expect(sessions).toBeHidden();
  const attach = await plane.next("attach");
  expect(attach.payload).toEqual({ type: "attach", workspace: "w2", session: "s2" });
});

test("a click picks a workspace, and another its session", async ({ page }) => {
  await openApp(page, servedWith());

  await page
    .getByRole("dialog", { name: "Workspaces" })
    .getByRole("button", { name: /^orbit/ })
    .click();
  await page
    .getByRole("dialog", { name: "Sessions" })
    .getByRole("button", { name: /^Resume auth rework/ })
    .click();

  await expect(page.getByRole("heading", { name: "Conversation — auth rework" })).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
});
