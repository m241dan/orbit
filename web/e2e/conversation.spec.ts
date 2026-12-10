/**
 * The conversation: a reply rendered as markdown, a tool call updated in place in its group,
 * output whose call isn't shown starting collapsed, a refusal nothing awaits, and working rows
 * whose clocks line up.
 */

import { expect, test } from "@playwright/test";
import { callsOf, conversationOf, entriesOf, viewSession } from "./support/journey";

const TWELVE_LINES = Array.from({ length: 12 }, (_, index) => `line ${index + 1}`).join("\n");

test("a reply renders as markdown, and a tool call turns from running to done in place", {
  tag: ["@key:enter"],
}, async ({ page }) => {
  const plane = await viewSession(
    page,
    { type: "message_sent", agent: "planner", command_id: "m1", text: "Plan the login" },
    {
      type: "assistant_message",
      turn_id: "t0",
      text: "# The plan\n\n- read the code\n- **add** a flag",
    },
  );
  const conversation = conversationOf(page);
  await expect(conversation.locator(".user-msg .bubble")).toHaveText("Plan the login");
  await expect(conversation.getByRole("heading", { level: 1, name: "The plan" })).toBeVisible();
  await expect(conversation.getByText("add", { exact: true })).toHaveCSS("font-weight", "700");

  plane.push({ type: "turn_started", turn_id: "t1" });
  plane.push({
    type: "tool_call_started",
    turn_id: "t1",
    call_id: "k1",
    name: "Read",
    arguments: { file_path: "src/x.py" },
  });
  const call = callsOf(page).filter({ hasText: "Read src/x.py" });
  const working = page.getByRole("list", { name: "Working" });
  await expect(call).toHaveText(/Read\s*src\/x\.py/);
  await expect(call.getByRole("img", { name: "running" })).toBeVisible();
  await expect(working).toContainText("planner Read src/x.py");

  plane.push({ type: "tool_call_finished", turn_id: "t1", call_id: "k1", output: TWELVE_LINES });

  await expect(call).toHaveText(/Read\s*src\/x\.py\s*12 lines/);
  await expect(call).not.toContainText("✓");
  await expect(call.getByRole("img", { name: "running" })).toHaveCount(0);
  await expect(call).toHaveCount(1);
  await expect(working).not.toContainText("Read src/x.py");

  plane.push({ type: "tool_call_finished", turn_id: "t1", call_id: "k9", output: TWELVE_LINES });
  const output = entriesOf(page).filter({ hasText: "line 1 (+11 lines)" });
  await expect(output.getByRole("button", { expanded: false })).toHaveText("line 1 (+11 lines)");
  await expect(output).not.toContainText("line 12");

  plane.refuse("c-elsewhere", "No such stream");
  await expect(entriesOf(page).last()).toHaveText("No such stream");
});

test("working rows with one time and with two line up their turn clocks", async ({ page }) => {
  const plane = await viewSession(page);
  plane.push({ type: "agent_started", agent_id: "agent-3", role: "coder", task_id: "1" });
  plane.push({ type: "turn_started", turn_id: "t1" });
  plane.push({
    type: "tool_call_started",
    turn_id: "t1",
    call_id: "k1",
    name: "Read",
    arguments: { file_path: "src/x.py" },
  });
  plane.push({ type: "turn_started", agent_id: "agent-3", turn_id: "t2" });
  const rows = page.getByRole("list", { name: "Working" }).locator(".working-row");
  await expect(rows).toHaveCount(2);
  await expect(rows.nth(0).locator(".call-clock")).not.toBeEmpty();
  await expect(rows.nth(1).locator(".call-clock")).toBeEmpty();

  const rightEdges = await rows
    .locator(".turn-clock")
    .evaluateAll((clocks) => clocks.map((clock) => clock.getBoundingClientRect().right));
  const callLefts = await rows
    .locator(".call-clock")
    .evaluateAll((clocks) => clocks.map((clock) => clock.getBoundingClientRect().left));
  expect(rightEdges[0]).toBe(rightEdges[1]);
  expect(callLefts[0]).toBe(callLefts[1]);
});
