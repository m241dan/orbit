/** Usage in the app: the usage panel, the breakdown by role `u` and its button open, and a paused run. */

import { expect, type Page, test } from "@playwright/test";
import { ControlPlane } from "./support/controlPlane";
import { servedWith } from "./support/journey";

/** The sidebar's usage panel. */
function usagePanel(page: Page) {
  return page
    .getByRole("complementary", { name: "Sidebar" })
    .getByRole("region", { name: "Usage" });
}

test("the user reads the usage and the breakdown by role, then sees the run pause", {
  tag: ["@key:enter", "@key:u", "@key:esc"],
}, async ({ page }) => {
  const served = servedWith();
  const plane = await ControlPlane.attach(page, {
    ...served,
    snapshots: {
      s1: {
        session: { id: "s1", name: "auth rework", active: true, usage: { cost_usd: 1.52 } },
        role_spent: { planner: { cost_usd: 0.42 }, experimenter: { cost_usd: 1.1 } },
        caused_spent: { planner: { experimenter: { cost_usd: 1.1 } } },
      },
    },
    usage: {
      type: "usage_changed",
      limits: [
        { label: "Session", percent: 42 },
        { label: "Week", percent: 91 },
      ],
    },
  });
  await page.goto("/");
  await expect(page.getByRole("dialog", { name: "Workspaces" })).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog", { name: "Sessions" })).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Conversation — auth rework" })).toBeVisible();

  const usage = usagePanel(page);
  await expect(usage.locator(".usage-header")).toHaveText(["Session  42%", "Week  91%"]);
  await expect(usage.getByText("claude")).toHaveCount(0);
  await expect(page.locator(".corner")).toHaveText("session $1.52");
  const list = page.getByRole("region", { name: /^Task list/ });
  await expect(list.locator(":scope > :last-child")).toHaveText("session: 0 tok · $1.52");
  const toolbar = page.getByRole("toolbar", { name: "Actions" });
  const byRole = toolbar.getByRole("button", { name: "Usage by role" });
  await expect(byRole).toHaveCount(0);

  await page.getByRole("tab", { name: "planner" }).click();
  await expect(page.locator(".corner")).toHaveText(
    "planner $0.42 · via experimenter $1.10 · $1.52",
  );
  await page.keyboard.press("u");
  const breakdown = page.getByRole("dialog", { name: "Usage by role" });
  await expect(breakdown.locator(".why-text")).toHaveText(
    "planner: $0.42 itself\n  caused experimenter: $1.10\nexperimenter: $1.10 itself",
  );
  await page.keyboard.press("Escape");
  await expect(breakdown).toBeHidden();
  await byRole.click();
  await expect(breakdown).toBeVisible();
  await breakdown.getByRole("button", { name: "Close" }).click();
  await expect(breakdown).toBeHidden();

  const until = new Date(2026, 9, 16, 18, 1).toISOString();
  plane.push({
    type: "session_state_changed",
    session: "s1",
    active: true,
    state: "running",
    viewers: 1,
    paused_until: until,
    paused_for: "usage_limit",
  });
  await expect(
    page.getByText("run paused: usage limit on claude; starts again at 18:01"),
  ).toBeVisible();
});
