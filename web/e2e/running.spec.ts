/** Running, stopping and resetting by key, the browser left from acting on the keys itself. */

import { expect, type Page, test } from "@playwright/test";
import { viewSession } from "./support/journey";

declare global {
  interface Window {
    /** Set once the session is viewed, so a reload would drop it. */
    viewedBefore?: boolean;
    /** Whether the app took each held key the page saw pressed, by its name. */
    heldKeys: string[];
  }
}

/**
 * Have the page note, from now on, each letter held with `ctrl` or `alt` and whether the app took
 * it.
 */
async function noteHeldKeys(page: Page): Promise<void> {
  await page.evaluate(() => {
    window.viewedBefore = true;
    window.heldKeys = [];
    window.addEventListener("keydown", (event) => {
      if ((event.ctrlKey || event.altKey) && event.code.startsWith("Key")) {
        window.heldKeys.push(`${event.code} ${event.defaultPrevented}`);
      }
    });
  });
}

test("ctrl+r and ctrl+s reach the control plane, without reloading or saving the page", {
  tag: ["@key:enter", "@key:ctrl+r", "@key:ctrl+s"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  await noteHeldKeys(page);

  await page.keyboard.press("Control+r");
  expect((await plane.next("run_tasks")).payload).toEqual({ type: "run_tasks" });
  await page.keyboard.press("Control+s");
  expect((await plane.next("cancel_turn")).payload).toEqual({ type: "cancel_turn", lane: "work" });

  expect(await page.evaluate(() => window.viewedBefore)).toBe(true);
  expect(await page.evaluate(() => window.heldKeys)).toEqual(["KeyR true", "KeyS true"]);
});

test("alt+n, y resets the planner, and the browser opens no new window", {
  tag: ["@key:enter", "@key:alt+n", "@key:y"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  await noteHeldKeys(page);

  await page.keyboard.press("Alt+n");
  const dialog = page.getByRole("alertdialog", { name: "Reset the planner?" });
  await expect(dialog).toBeVisible();
  await page.keyboard.press("y");
  await expect(dialog).toBeHidden();

  const reset = await plane.next("reset_conversation");
  expect(reset.payload).toEqual({ type: "reset_conversation", agent: "planner" });
  expect(page.context().pages()).toHaveLength(1);
  expect(await page.evaluate(() => window.heldKeys)).toEqual(["KeyN true"]);
});
