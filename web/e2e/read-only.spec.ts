/**
 * Making a session viewed read-only the active one, offered again once the active session is
 * idle, and taking over a freed repository.
 */

import { expect, test } from "@playwright/test";
import { servedWith, viewServed } from "./support/journey";

/**
 * `servedWith()`, `orbit` owned by another orbit, its active session `auth rework` viewed by
 * another frontend too, beside the saved session `spike`.
 */
function servedReadOnly() {
  return servedWithActive("idle", true);
}

/**
 * `servedWith()`, its active session `auth rework` standing at `state` and viewed by another
 * frontend too, beside the saved session `spike`, `orbit` owned by another orbit if `owned`.
 */
function servedWithActive(state: "idle" | "running", owned: boolean) {
  const served = servedWith();
  const [orbit, ...others] = served.workspaces;
  if (orbit === undefined) {
    throw new Error("No workspace served.");
  }
  const sessions = [
    { id: "s1", name: "auth rework", active: true, state, viewers: 2 },
    { id: "s3", name: "spike" },
  ];
  return { ...served, workspaces: [{ ...orbit, read_only: owned, sessions }, ...others] };
}

test("enter in a read-only view's prompt makes it active, then the user takes the repository over", {
  tag: ["@key:enter", "@key:ctrl+p", "@key:j", "@key:esc", "@key:i"],
}, async ({ page }) => {
  const plane = await viewServed(page, servedReadOnly());
  const prompt = page.getByRole("textbox", { name: /^Prompt/ });
  await expect(page.getByText("Prompt · planner · read-only")).toBeVisible();

  await page.keyboard.press("Control+p");
  await page.keyboard.press("j");
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("heading", { name: "Conversation — spike · read-only" }),
  ).toBeVisible();
  const offer = page.getByRole("alertdialog", { name: "Not the active session" });
  await expect(offer).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(offer).toHaveCount(0);
  expect(plane.sent("activate_session")).toEqual([]);

  await page.keyboard.press("i");
  await expect(prompt).toHaveAttribute(
    "placeholder",
    "Press i to talk to Planner, esc to stop typing",
  );
  await page.keyboard.press("Enter");
  await expect(offer).toContainText("spike is a read-only view; auth rework is the active session");
  await offer.getByRole("button", { name: "Make this the active session" }).click();

  const activated = await plane.next("activate_session");
  expect(activated.payload).toEqual({ type: "activate_session", session: "s3" });
  await expect(page.getByRole("heading", { name: "Conversation — spike" })).toBeVisible();
  await expect(prompt).toHaveAttribute("placeholder", /^Press i to talk to Planner/);

  plane.offerOwnership();
  const takeover = page.getByRole("alertdialog", { name: "The repository is free" });
  await expect(takeover).toBeVisible();
  await takeover.getByRole("button", { name: "take over" }).click();

  const taken = await plane.next("take_ownership");
  expect(taken.payload).toEqual({ type: "take_ownership", take: true });
  await expect(takeover).toHaveCount(0);
  await expect(page.getByText("Prompt · planner", { exact: true })).toBeVisible();
});

test("a pick held back while the active session runs is offered again once it's idle", {
  tag: ["@key:enter", "@key:ctrl+p", "@key:j", "@key:esc"],
}, async ({ page }) => {
  const plane = await viewServed(page, servedWithActive("running", false));

  await page.keyboard.press("Control+p");
  await page.keyboard.press("j");
  await page.keyboard.press("Enter");
  const offer = page.getByRole("alertdialog", { name: "Not the active session" });
  await expect(offer).toContainText("you can switch once it's idle.");
  await page.keyboard.press("Escape");
  await expect(offer).toHaveCount(0);

  plane.push({
    type: "session_state_changed",
    session: "s1",
    active: true,
    state: "idle",
    viewers: 1,
  });
  await expect(offer).toContainText("auth rework is idle now.");
  await offer.getByRole("button", { name: "Make this the active session" }).click();
  const activated = await plane.next("activate_session");
  expect(activated.payload).toEqual({ type: "activate_session", session: "s3" });
});
