/** The detail pane: opened on a marked tool call, its output copied, then closed. */

import { expect, test } from "@playwright/test";
import { callsOf, conversationOf, viewSession } from "./support/journey";

// Tall enough that the pane sits below the conversation, its area holding 20 lines under the top
// bar and the footer of keys; the journeys shrink the window where they want it covering.
test.use({ viewport: { width: 1280, height: 800 } });

const LONG_OUTPUT = Array.from({ length: 200 }, (_, index) => `row ${index + 1}`).join("\n");

const OUTPUT = Array.from({ length: 12 }, (_, index) => `line ${index + 1}`).join("\n");

test("enter on a marked tool call opens the detail pane, y copies its output, esc closes it", {
  tag: ["@key:enter", "@key:k", "@key:y", "@key:esc"],
}, async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await viewSession(
    page,
    { type: "turn_started", turn_id: "t1" },
    {
      type: "tool_call_started",
      turn_id: "t1",
      call_id: "k1",
      name: "Read",
      arguments: { file_path: "src/x.py" },
    },
    { type: "tool_call_finished", turn_id: "t1", call_id: "k1", output: OUTPUT },
    { type: "turn_finished", turn_id: "t1", reason: "completed" },
  );
  const call = callsOf(page).filter({ hasText: "Read src/x.py" });

  // The turn's rule is the latest entry, which enter marks; the call is the one above it, in a
  // group that arrived finished, collapsed, which the mark entering expands.
  await page.keyboard.press("Enter");
  await page.keyboard.press("k");
  await expect(call).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("Enter");
  const pane = page.getByRole("region", { name: /^Detail · Read src\/x\.py/ });
  await expect(pane).toBeVisible();
  await expect(pane).toContainText("line 12");

  await page.keyboard.press("y");
  await expect(pane.getByRole("status")).toHaveText("Copied 12 lines");
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(OUTPUT);

  await page.keyboard.press("Escape");
  await expect(pane).toBeHidden();
});

test("up marks a tool call, and J and K scroll its detail pane from the conversation", {
  tag: ["@key:enter", "@key:up", "@key:J", "@key:K"],
}, async ({ page }) => {
  await viewSession(
    page,
    { type: "turn_started", turn_id: "t1" },
    {
      type: "tool_call_started",
      turn_id: "t1",
      call_id: "k1",
      name: "Read",
      arguments: { file_path: "src/long.py" },
    },
    { type: "tool_call_finished", turn_id: "t1", call_id: "k1", output: LONG_OUTPUT },
    { type: "turn_finished", turn_id: "t1", reason: "completed" },
  );
  const call = callsOf(page).filter({ hasText: "Read src/long.py" });

  await page.keyboard.press("Enter");
  await page.keyboard.press("ArrowUp");
  await expect(call).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("Enter");
  const pane = page.getByRole("region", { name: /^Detail · Read src\/long\.py/ });
  const body = pane.locator(".detail-body");
  await expect(pane).toContainText("row 200");
  await expect(body).toHaveJSProperty("scrollTop", 0);

  await page.keyboard.press("Shift+J");
  await expect.poll(() => body.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
  await page.keyboard.press("Shift+K");
  await expect.poll(() => body.evaluate((element) => element.scrollTop)).toBe(0);
  await expect(call).toHaveAttribute("aria-selected", "true");
});

test("a Bash call's pane shows its output in colour, and covers a short conversation", {
  tag: ["@key:enter", "@key:esc"],
}, async ({ page }) => {
  await viewSession(
    page,
    { type: "turn_started", turn_id: "t1" },
    {
      type: "tool_call_started",
      turn_id: "t1",
      call_id: "k1",
      name: "Bash",
      arguments: { command: "make test" },
    },
    {
      type: "tool_call_finished",
      turn_id: "t1",
      call_id: "k1",
      output: "\u001b[31mfailed\u001b[0m 1\n\u001b[1;32mpassed\u001b[0m 9",
    },
  );
  const call = callsOf(page).filter({ hasText: "Bash make test" });
  const original = page.viewportSize();
  await conversationOf(page)
    .getByRole("button", { name: /^1 tool call/ })
    .click();

  await call.click();
  const pane = page.getByRole("region", { name: /^Detail · Bash make test/ });
  await expect(pane).toContainText("failed 1");
  await expect(pane).not.toContainText("[31m");
  await expect(pane.getByText("failed")).toHaveCSS("color", "rgb(247, 118, 142)");
  await expect(pane.getByText("passed")).toHaveCSS("font-weight", "700");

  await page.setViewportSize({ width: 1280, height: 320 });
  await expect(call).toBeHidden();
  await expect(pane).toHaveClass(/covering/);

  await page.setViewportSize(original ?? { width: 1280, height: 720 });
  await expect(call).toBeVisible();
  await expect(pane).not.toHaveClass(/covering/);

  await page.keyboard.press("Escape");
  await expect(pane).toBeHidden();
});

test("from the detail pane left selected, j selects the prompt and l the task list, as the TUI's", {
  tag: ["@key:enter", "@key:k", "@key:tab", "@key:esc", "@key:j", "@key:l"],
}, async ({ page }) => {
  await viewSession(
    page,
    { type: "turn_started", turn_id: "t1" },
    {
      type: "tool_call_started",
      turn_id: "t1",
      call_id: "k1",
      name: "Read",
      arguments: { file_path: "src/x.py" },
    },
    { type: "tool_call_finished", turn_id: "t1", call_id: "k1", output: OUTPUT },
    { type: "turn_finished", turn_id: "t1", reason: "completed" },
  );
  await page.keyboard.press("Enter");
  await page.keyboard.press("k");
  await page.keyboard.press("Enter");
  const pane = page.getByRole("region", { name: /^Detail · Read src\/x\.py/ });
  const prompt = page.locator("section.prompt");
  const tasks = page.getByRole("region", { name: /^Task list/ });
  await page.keyboard.press("Tab");
  await page.keyboard.press("Escape");
  await expect(pane).toHaveClass("detail selected");

  await page.keyboard.press("j");
  await expect(prompt).toHaveClass(/selected/);
  await expect(pane).toBeVisible();
  await page.keyboard.press("k");
  await page.keyboard.press("j");
  await expect(pane).toHaveClass("detail selected");

  await page.keyboard.press("l");
  await expect(tasks).toHaveClass(/selected/);
  await expect(pane).toBeVisible();
});
