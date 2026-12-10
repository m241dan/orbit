/**
 * The prompt: typing and sending to the planner, busy from the moment it sends, cleared once
 * accepted, kept when refused.
 */

import { expect, test } from "@playwright/test";
import { conversationOf, viewSession } from "./support/journey";

test("enter sends the prompt, cleared once accepted and kept when refused; shift+enter does nothing", {
  tag: ["@key:enter", "@key:i", "@key:shift+enter"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  plane.hold("send_message");
  const box = page.getByLabel(/^Prompt · planner/);

  await page.keyboard.press("i");
  await expect(box).toBeFocused();
  await page.keyboard.type("Add a flag");
  await page.keyboard.press("Enter");
  const sent = await plane.next("send_message");
  expect(sent.payload).toEqual({ type: "send_message", agent: "planner", text: "Add a flag" });
  await expect(box).toHaveValue("Add a flag");
  await expect(page.getByLabel("Prompt · planner · busy")).toBeVisible();
  plane.accept(sent.command_id);
  await expect(box).toHaveValue("");
  await expect(conversationOf(page).getByText("Add a flag")).toBeVisible();
  await expect(page.getByLabel("Prompt · planner · busy")).toBeVisible();
  plane.push({ type: "busy_changed", lane: "planner", busy: false });
  await expect(page.getByLabel("Prompt · planner", { exact: true })).toBeVisible();

  await page.keyboard.type("Add another");
  await page.keyboard.press("Enter");
  const refused = await plane.next("send_message", 1);
  plane.refuse(refused.command_id, "The planner is stopped.");

  await expect(page.getByRole("alert")).toContainText("The planner is stopped.");
  await expect(box).toHaveValue("Add another");
  await expect(page.getByLabel("Prompt · planner", { exact: true })).toBeVisible();

  await page.keyboard.press("Shift+Enter");
  await expect(box).toHaveValue("Add another");
  await expect(box).toBeFocused();

  await page.keyboard.type(" now");
  await page.keyboard.press("Enter");
  const resent = await plane.next("send_message", 2);
  expect(resent.payload).toEqual({
    type: "send_message",
    agent: "planner",
    text: "Add another now",
  });
  expect(plane.sent("send_message")).toHaveLength(3);
  plane.accept(resent.command_id);
  await expect(box).toHaveValue("");
});

test("the send button's arrow is centred in its circle", async ({ page }) => {
  await viewSession(page);
  const send = page.getByRole("button", { name: "Send", exact: true });
  const button = await send.boundingBox();
  const icon = await send.locator("svg.ico").boundingBox();
  if (button === null || icon === null) throw new Error("The send button or its icon has no box.");

  expect(Math.abs(icon.x + icon.width / 2 - (button.x + button.width / 2))).toBeLessThanOrEqual(1);
  expect(Math.abs(icon.y + icon.height / 2 - (button.y + button.height / 2))).toBeLessThanOrEqual(
    1,
  );
});
