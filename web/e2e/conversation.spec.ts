/**
 * The conversation: a reply rendered as markdown, a tool call updated in place, output whose call
 * isn't shown starting collapsed, and a refusal nothing awaits.
 */

import { expect, test } from "@playwright/test";
import { conversationOf, entriesOf, viewSession } from "./support/journey";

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
  await expect(conversation.getByText("❯")).toBeVisible();
  await expect(conversation.getByText("Plan the login")).toBeVisible();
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
  const call = entriesOf(page).filter({ hasText: "Read src/x.py" });
  const working = page.getByRole("list", { name: "Working" });
  await expect(call).toHaveText(/◜\s*Read src\/x\.py/);
  await expect(working).toContainText("planner · Read src/x.py");

  plane.push({ type: "tool_call_finished", turn_id: "t1", call_id: "k1", output: TWELVE_LINES });

  await expect(call).toHaveText(/Read src\/x\.py\s*✓ 12 lines/);
  await expect(call).not.toContainText("◜");
  await expect(call).toHaveCount(1);
  await expect(working).not.toContainText("Read src/x.py");

  plane.push({ type: "tool_call_finished", turn_id: "t1", call_id: "k9", output: TWELVE_LINES });
  const output = entriesOf(page).filter({ hasText: "line 1 (+11 lines)" });
  await expect(output.getByRole("button", { expanded: false })).toHaveText("▸ line 1 (+11 lines)");
  await expect(output).not.toContainText("line 12");

  plane.refuse("c-elsewhere", "No such stream");
  await expect(entriesOf(page).last()).toHaveText("No such stream");
});
