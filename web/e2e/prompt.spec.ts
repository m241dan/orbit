/**
 * The prompt: typing and sending to the planner, busy from the moment it sends, cleared once
 * accepted, kept when refused; and a file attached with the chooser sent with it.
 */

import { expect, type Locator, test } from "@playwright/test";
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

test("a file attached with the chooser is sent with the prompt, its chip cleared once accepted", {
  tag: ["@key:enter"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  plane.hold("send_message");
  const chips = page.getByRole("list", { name: "Attached files" });

  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "Attach files" }).click();
  await (await chooser).setFiles({
    name: "spec.md",
    mimeType: "text/markdown",
    buffer: Buffer.from("# Spec"),
  });
  await expect(chips).toHaveText("spec.md · 6 B");

  await page.getByLabel(/^Prompt · planner/).click();
  await page.keyboard.type("Build this");
  await page.keyboard.press("Enter");
  const sent = await plane.next("send_message");
  expect(sent.payload).toEqual({
    type: "send_message",
    agent: "planner",
    text: "Build this",
    attachments: [
      {
        name: "spec.md",
        media_type: "text/markdown",
        content: Buffer.from("# Spec").toString("base64"),
      },
    ],
  });
  plane.accept(sent.command_id);
  await expect(chips).toHaveCount(0);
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

/** The box's height, scroll height, client height and computed line height, in pixels. */
async function measure(box: Locator): Promise<{
  height: number;
  scroll: number;
  client: number;
  line: number;
}> {
  return box.evaluate((element: HTMLTextAreaElement) => ({
    height: element.getBoundingClientRect().height,
    scroll: element.scrollHeight,
    client: element.clientHeight,
    line: Number.parseFloat(getComputedStyle(element).lineHeight),
  }));
}

const LINES = Array.from({ length: 9 }, (_, index) => `line ${index + 1}`);

const WORDS = "the composer grows a line each time its text wraps onto another ";

test("the box grows with its wrapped text up to eight lines, then scrolls, and shrinks when cleared", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await viewSession(page);
  const box = page.getByLabel(/^Prompt · planner/);
  await page.keyboard.press("i");
  await expect(box).toBeFocused();
  const empty = await measure(box);

  await box.fill(WORDS.repeat(3));
  await expect.poll(async () => (await measure(box)).height).toBeGreaterThan(empty.height + 1);
  const wrapped = await measure(box);
  expect(wrapped.scroll).toBeLessThanOrEqual(wrapped.client);

  await box.fill(WORDS.repeat(30));
  const capped = await measure(box);
  expect(Math.abs(capped.height - 8 * capped.line)).toBeLessThanOrEqual(2);
  expect(capped.scroll).toBeGreaterThan(capped.client);
  await page.keyboard.type(WORDS.repeat(5));
  expect((await measure(box)).height).toBeCloseTo(capped.height, 0);

  await page.keyboard.press("ControlOrMeta+a");
  await page.keyboard.press("Delete");
  await expect(box).toHaveValue("");
  await expect.poll(async () => (await measure(box)).height).toBeCloseTo(empty.height, 0);
});

test("eight lines fit the box without a scroll bar, and a ninth scrolls it", async ({ page }) => {
  await viewSession(page);
  const box = page.getByLabel(/^Prompt · planner/);
  await page.keyboard.press("i");
  await expect(box).toBeFocused();

  await box.fill(LINES.slice(0, 8).join("\n"));
  const eight = await measure(box);
  expect(eight.scroll).toBeLessThanOrEqual(eight.client);
  expect(Math.abs(eight.height - 8 * eight.line)).toBeLessThanOrEqual(1);

  await box.fill(LINES.join("\n"));
  const nine = await measure(box);
  expect(nine.scroll).toBeGreaterThan(nine.client);
  expect(nine.height).toBeCloseTo(eight.height, 0);
});

test("the box refits as its width changes", async ({ page }) => {
  await page.setViewportSize({ width: 1000, height: 900 });
  await viewSession(page);
  const box = page.getByLabel(/^Prompt · planner/);
  await page.keyboard.press("i");
  await box.fill(WORDS.repeat(3));
  const wide = await measure(box);

  await page.setViewportSize({ width: 400, height: 900 });
  await expect.poll(async () => (await measure(box)).height).toBeGreaterThan(wide.height + 1);

  await page.setViewportSize({ width: 1000, height: 900 });
  await expect.poll(async () => (await measure(box)).height).toBeCloseTo(wide.height, 0);
});
