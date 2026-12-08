/** Deciding on the agents' calls and the consultations held for approval, from their cards. */

import { expect, test } from "@playwright/test";
import { viewSession } from "./support/journey";

/** The agent's call `call` to `create_issue`, held. */
function holdCall(call: number) {
  return {
    type: "tool_call_held" as const,
    call,
    agent_id: "agent-1",
    role: "coder",
    server: "github",
    tool: "github__create_issue",
    arguments: { title: "Flaky test" },
  };
}

test("a held call's card allows it by its button and a, a consultation another frontend decides goes, d denies one", {
  tag: ["@key:enter", "@key:a", "@key:d"],
}, async ({ page }) => {
  const plane = await viewSession(page);

  plane.push(holdCall(1));
  const call = page.getByRole("region", { name: "Tool call waiting for approval" });
  await expect(call).toContainText("The coder wants to call github__create_issue with:");
  await expect(call.locator("pre")).toHaveText('{"title": "Flaky test"}');
  await expect(page.getByRole("alertdialog")).toHaveCount(0);
  await call.getByRole("button", { name: "Allow" }).click();
  expect((await plane.next("decide_tool_call")).payload).toEqual({
    type: "decide_tool_call",
    call: 1,
    decision: "allow",
  });
  await expect(call).toBeHidden();

  plane.push(holdCall(2));
  await expect(call).toBeVisible();
  await page.keyboard.press("a");
  expect((await plane.next("decide_tool_call", 1)).payload).toEqual({
    type: "decide_tool_call",
    call: 2,
    decision: "allow",
  });
  await expect(call).toBeHidden();

  plane.push({
    type: "approval_requested",
    consultation: 1,
    asker: "planner",
    consultant: "experimenter",
    title: "Check X",
    asked: 6,
  });
  const consultation = page.getByRole("region", { name: "Consultation past the hourly limit" });
  await expect(consultation).toContainText("It has asked 6 times this hour.");
  plane.push({ type: "approval_decided", consultation: 1, decision: "allow" });
  await expect(consultation).toBeHidden();
  expect(plane.sent("decide_approval")).toEqual([]);

  plane.push({
    type: "approval_requested",
    consultation: 2,
    asker: "planner",
    consultant: "experimenter",
    title: "Check Y",
    asked: 7,
  });
  await expect(consultation).toContainText("It has asked 7 times this hour.");
  await expect(page.getByRole("alertdialog")).toHaveCount(0);
  await page.keyboard.press("d");
  expect((await plane.next("decide_approval")).payload).toEqual({
    type: "decide_approval",
    consultation: 2,
    decision: "deny",
  });
  await expect(consultation).toBeHidden();
});
