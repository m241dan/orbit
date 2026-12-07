/** The detail pane: opened on a marked tool call, its output copied, then closed. */

import { expect, test } from "@playwright/test";
import { entriesOf, viewSession } from "./support/journey";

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
  const call = entriesOf(page).filter({ hasText: "Read src/x.py" });

  // The turn's rule is the latest entry, which enter marks; the call is the one above it.
  await page.keyboard.press("Enter");
  await page.keyboard.press("k");
  await expect(call).toHaveAttribute("aria-current", "true");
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
  const call = entriesOf(page).filter({ hasText: "Read src/long.py" });

  await page.keyboard.press("Enter");
  await page.keyboard.press("ArrowUp");
  await expect(call).toHaveAttribute("aria-current", "true");
  await page.keyboard.press("Enter");
  const pane = page.getByRole("region", { name: /^Detail · Read src\/long\.py/ });
  const body = pane.locator(".detail-body");
  await expect(pane).toContainText("row 200");
  await expect(body).toHaveJSProperty("scrollTop", 0);

  await page.keyboard.press("Shift+J");
  await expect.poll(() => body.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
  await page.keyboard.press("Shift+K");
  await expect.poll(() => body.evaluate((element) => element.scrollTop)).toBe(0);
  await expect(call).toHaveAttribute("aria-current", "true");
});
