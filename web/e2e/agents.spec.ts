/** The agents pane: the agents running listed, reached by key, and one's work cancelled. */

import { expect, test } from "@playwright/test";
import { viewSession } from "./support/journey";

test("l, j and j reach the agents pane, enter, j and c cancel the second agent, which goes on AgentExited", {
  tag: ["@key:enter", "@key:l", "@key:j", "@key:c"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  const agents = page.getByRole("region", { name: "Agents" });
  const rows = agents.getByRole("listitem");
  await expect(rows).toHaveText(["No agents running"]);

  plane.push({ type: "agent_started", agent_id: "agent-1", role: "coder", task_id: "7" });
  plane.push({ type: "agent_started", agent_id: "agent-2", role: "reviewer", task_id: "8" });
  await expect(rows).toHaveCount(2);
  await expect(rows.nth(0)).toContainText("agent-1 coder · task 7 · working");
  await expect(rows.nth(1)).toContainText("agent-2 reviewer · task 8 · working");

  await page.keyboard.press("l");
  await page.keyboard.press("j");
  await page.keyboard.press("j");
  await expect(agents).toHaveClass(/selected/);
  await page.keyboard.press("Enter");
  await expect(rows.nth(0)).toHaveAttribute("aria-current", "true");
  await expect(page.getByRole("list", { name: "Keys" })).toContainText("c Cancel agent");
  await page.keyboard.press("j");
  await expect(rows.nth(1)).toHaveAttribute("aria-current", "true");
  await page.keyboard.press("c");

  const cancel = await plane.next("cancel_agent");
  expect(cancel.payload).toEqual({ type: "cancel_agent", agent_id: "agent-2" });
  await expect(rows).toHaveCount(2);
  plane.push({ type: "agent_exited", agent_id: "agent-2", reason: "killed" });
  await expect(rows).toHaveCount(1);
  await expect(rows.nth(0)).toContainText("agent-1 coder · task 7 · working");
  await expect(rows.nth(0)).toHaveAttribute("aria-current", "true");
});
