/** The detail pane: opened on a marked tool call, its output copied, then closed. */

import { expect, test } from "@playwright/test";
import { callsOf, conversationOf, viewSession } from "./support/journey";

// Wide enough that the right panel is a column, which the pane fills in place of the task list;
// the journeys narrow the window where they want it a drawer.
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
  const tasks = page.getByRole("region", { name: /^Task list/ });
  await expect(pane).toBeVisible();
  await expect(tasks).toBeHidden();
  await expect(pane).toContainText("line 12");

  await page.keyboard.press("y");
  await expect(pane.getByRole("status")).toHaveText("Copied 12 lines");
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(OUTPUT);

  await page.keyboard.press("Escape");
  await expect(pane).toBeHidden();
  await expect(tasks).toBeVisible();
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
  const body = pane.locator(".inspector-body");
  await expect(pane).toContainText("row 200");
  await expect(body).toHaveJSProperty("scrollTop", 0);

  await page.keyboard.press("Shift+J");
  await expect.poll(() => body.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
  await page.keyboard.press("Shift+K");
  await expect.poll(() => body.evaluate((element) => element.scrollTop)).toBe(0);
  await expect(call).toHaveAttribute("aria-selected", "true");
});

test("a Bash call's pane shows its output in colour, and is a drawer on a narrow window", {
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

  await page.setViewportSize({ width: 900, height: 800 });
  await expect(pane).toBeVisible();
  await expect(pane).toHaveCSS("position", "fixed");

  await page.setViewportSize(original ?? { width: 1280, height: 800 });
  await expect(pane).not.toHaveCSS("position", "fixed");

  await page.keyboard.press("Escape");
  await expect(pane).toBeHidden();
});

test("from the detail pane left selected, j selects the prompt and l skips the task list it covers, as the TUI's", {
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
  const prompt = page.locator(".composer");
  const accent = await page.evaluate(() => {
    const probe = document.createElement("span");
    probe.style.color = "var(--accent)";
    document.body.append(probe);
    const color = getComputedStyle(probe).color;
    probe.remove();
    return color;
  });
  await page.keyboard.press("Tab");
  await page.keyboard.press("Escape");
  await expect(pane).toHaveClass(/\bselected\b/);
  await expect(pane.locator(".panel-head")).toHaveCSS("color", accent);
  await expect(pane).toHaveCSS("box-shadow", "none");

  await page.keyboard.press("j");
  await expect(prompt).toHaveClass(/selected/);
  await expect(pane).toBeVisible();
  await expect(pane.locator(".panel-head")).not.toHaveCSS("color", accent);
  await page.keyboard.press("k");
  await page.keyboard.press("j");
  await expect(pane).toHaveClass(/\bselected\b/);

  // The task list is under the pane, which fills its column: l skips it, leaving the pane selected.
  await page.keyboard.press("l");
  await expect(pane).toHaveClass(/\bselected\b/);
  await expect(pane).toBeVisible();
});
