/**
 * Running, stopping and resetting by key, the browser left from acting on the keys itself, and the
 * panel header's Run looking enabled while it isn't offered.
 */

import { expect, type Page, test } from "@playwright/test";
import { servedWith, viewServed, viewSession } from "./support/journey";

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

test("ctrl+r, ctrl+s and ctrl+x reach the control plane, without reloading, saving or cutting", {
  tag: ["@key:enter", "@key:ctrl+r", "@key:ctrl+s", "@key:ctrl+x"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  await noteHeldKeys(page);

  await page.keyboard.press("Control+r");
  expect((await plane.next("run_tasks")).payload).toEqual({ type: "run_tasks" });
  await page.keyboard.press("Control+s");
  expect((await plane.next("cancel_turn")).payload).toEqual({ type: "cancel_turn", lane: "work" });
  await page.keyboard.press("Control+x");
  expect((await plane.next("cancel_turn", 1)).payload).toEqual({
    type: "cancel_turn",
    lane: "planner",
  });

  expect(await page.evaluate(() => window.viewedBefore)).toBe(true);
  expect(await page.evaluate(() => window.heldKeys)).toEqual([
    "KeyR true",
    "KeyS true",
    "KeyX true",
  ]);
});

test("alt+n, y resets the planner, and the browser opens no new window", {
  tag: ["@key:enter", "@key:alt+n", "@key:n", "@key:y"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  await noteHeldKeys(page);

  await page.keyboard.press("Alt+n");
  const dialog = page.getByRole("alertdialog", { name: "Reset the planner?" });
  await expect(dialog).toBeVisible();
  await page.keyboard.press("n");
  await expect(dialog).toBeHidden();
  expect(plane.sent("reset_conversation")).toEqual([]);

  await page.keyboard.press("Alt+n");
  await expect(dialog).toBeVisible();
  await page.keyboard.press("y");
  await expect(dialog).toBeHidden();

  const reset = await plane.next("reset_conversation");
  expect(reset.payload).toEqual({ type: "reset_conversation", agent: "planner" });
  // A later command of another type on the same socket, so a stray reset from n would be in.
  await page.keyboard.press("i");
  await page.keyboard.type("After the reset");
  await page.keyboard.press("Enter");
  expect((await plane.next("send_message")).payload).toEqual({
    type: "send_message",
    agent: "planner",
    text: "After the reset",
  });
  expect(plane.sent("reset_conversation")).toHaveLength(1);
  expect(page.context().pages()).toHaveLength(1);
  expect(await page.evaluate(() => window.heldKeys)).toEqual(["KeyN true", "KeyN true"]);
});

test("ctrl+f, y releases the merge hold, and the browser opens no find bar", {
  tag: ["@key:enter", "@key:ctrl+f", "@key:y"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  await noteHeldKeys(page);
  plane.push({
    type: "session_state_changed",
    session: "s1",
    active: true,
    state: "idle",
    viewers: 1,
    merge_holds: [{ set: "stress", commit: "1a2b3c4d5e", reason: "Stress tests failed" }],
  });
  await expect(
    page.getByRole("region", { name: "Task list · merges held: stress failed" }),
  ).toBeVisible();

  await page.keyboard.press("Control+f");
  const dialog = page.getByRole("alertdialog", { name: "Release the merge hold?" });
  await expect(dialog).toBeVisible();
  await page.keyboard.press("y");
  await expect(dialog).toBeHidden();

  expect((await plane.next("release_hold")).payload).toEqual({ type: "release_hold" });
  expect(await page.evaluate(() => window.heldKeys)).toEqual(["KeyF true"]);
  expect(await page.evaluate(() => window.viewedBefore)).toBe(true);
});

test("the panel header's Run, not offered while the run works, is drawn at full opacity", {
  tag: ["@key:enter"],
}, async ({ page }) => {
  await viewServed(page, { ...servedWith(), snapshots: { s1: { busy: { work: true } } } });
  const run = page
    .getByRole("complementary", { name: "Sidebar" })
    .getByRole("button", { name: "Run tasks" });

  await expect(run).toHaveAttribute("aria-disabled", "true");
  expect(await run.evaluate((element) => (element as HTMLButtonElement).disabled)).toBe(false);
  expect(await run.evaluate((element) => getComputedStyle(element).opacity)).toBe("1");
});
