/** A session halted because storage failed: retried by key, refused, closed, then lifted. */

import { expect, test } from "@playwright/test";
import { viewSession } from "./support/journey";

const EVENT_LOG =
  "Orbit stopped this session: saving the event log to /s/orbit.db failed.\n" +
  "The error (disk full): database or disk is full";

const STILL_FULL =
  "Orbit stopped this session: saving the review count to /s/orbit.db failed.\n" +
  "The error (disk full): database or disk is full";

test("a storage halt is retried with enter, refused, closed with esc, then lifts", {
  tag: ["@key:enter", "@key:esc"],
}, async ({ page }) => {
  const plane = await viewSession(page);

  plane.haltStorage(EVENT_LOG, STILL_FULL);
  const modal = page.getByRole("alertdialog", { name: "Session stopped: storage failed" });
  const status = page.getByText("Session stopped: event log failed; see the transcript");
  await expect(modal).toContainText("saving the event log");
  await expect(status).toBeVisible();

  await page.keyboard.press("Enter");
  await plane.next("resume_storage");
  await expect(modal).toContainText("saving the review count");
  await expect(
    page.getByText("Session stopped: review count failed; see the transcript"),
  ).toBeVisible();

  await page.keyboard.press("Escape");
  await expect(modal).toBeHidden();
  const stillHalted = page.getByText("Session stopped: review count failed; see the transcript");
  await expect(stillHalted).toBeVisible();

  plane.liftStorage();
  await expect(stillHalted).toBeHidden();
  await expect(modal).toBeHidden();
});
