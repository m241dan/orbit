/** Renaming and deleting saved sessions in the session picker. */

import { expect, test } from "@playwright/test";
import { servedWith, viewServed } from "./support/journey";

/** `servedWith()`, with two saved sessions besides `auth rework` in `orbit`. */
function servedWithSaved() {
  const served = servedWith();
  const [orbit, ...others] = served.workspaces;
  if (orbit === undefined) {
    throw new Error("No workspace served.");
  }
  const sessions = [...orbit.sessions, { id: "s3", name: "spike" }, { id: "s4", name: "scratch" }];
  return { ...served, workspaces: [{ ...orbit, sessions }, ...others] };
}

test("ctrl+p opens the session picker, where r renames a session and x y deletes another", {
  tag: ["@key:enter", "@key:ctrl+p", "@key:j", "@key:r", "@key:x", "@key:y"],
}, async ({ page }) => {
  const plane = await viewServed(page, servedWithSaved());
  await page.keyboard.press("Control+p");
  const sessions = page.getByRole("dialog", { name: "Sessions" });
  const rows = sessions.getByRole("listitem");
  await expect(rows).toHaveCount(4);

  await page.keyboard.press("j");
  await page.keyboard.press("r");
  const box = sessions.getByRole("textbox", { name: "Session name" });
  await expect(box).toHaveValue("spike");
  await box.fill("spike two");
  await page.keyboard.press("Enter");

  const rename = await plane.next("rename_session");
  expect(rename.payload).toEqual({ type: "rename_session", session_id: "s3", name: "spike two" });
  await expect(rows.nth(1).getByRole("button").first()).toHaveText(/^spike two/);

  await page.keyboard.press("j");
  await page.keyboard.press("x");
  await expect(page.getByRole("alertdialog", { name: "Delete session" })).toBeVisible();
  await page.keyboard.press("y");

  const deleted = await plane.next("delete_session");
  expect(deleted.payload).toEqual({ type: "delete_session", session_id: "s4" });
  await expect(rows).toHaveCount(3);
  await expect(sessions.getByText(/^scratch/)).toHaveCount(0);
});
