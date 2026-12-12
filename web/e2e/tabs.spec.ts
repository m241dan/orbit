/**
 * The conversation's tabs: where a coder's message and its working line show, switching tabs,
 * hiding thinking, and the planner's tab filled with its earlier messages on reopening a session.
 */

import { expect, test } from "@playwright/test";
import { conversationOf, servedWith, viewServed, viewSession } from "./support/journey";

test("a coder's message shows under coder, not planner, t hides thinking, shift+tab goes back", {
  tag: ["@key:enter", "@key:alt+t", "@key:t", "@key:shift+tab"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  const conversation = conversationOf(page);
  plane.push({ type: "agent_started", agent_id: "agent-3", role: "coder", task_id: "1" });
  plane.push({ type: "turn_started", agent_id: "agent-3", turn_id: "t1" });
  plane.push({
    type: "assistant_message",
    agent_id: "agent-3",
    turn_id: "t1",
    text: "Looking at the tests",
  });
  const message = conversation.getByText("Looking at the tests");
  const working = conversation.getByRole("list", { name: "Working" });
  await expect(message).toBeVisible();
  await expect(working).toContainText("agent-3");

  await conversation.getByRole("tab", { name: /coder/ }).click();
  await expect(conversation.getByRole("tab", { name: /coder/ })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(
    page.getByRole("heading", { name: "Conversation · coder — auth rework" }),
  ).toBeVisible();
  await expect(message).toBeVisible();
  await expect(working).toContainText("agent-3");

  await page.keyboard.press("Alt+t");
  await expect(conversation.getByRole("tab", { name: /planner/ })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(message).toBeHidden();
  await expect(working).toHaveCount(0);

  await conversation.getByRole("tab", { name: /All/ }).click();
  await expect(message).toBeVisible();
  await expect(working).toContainText("agent-3");
  await page.keyboard.press("t");
  await expect(
    page.getByRole("heading", { name: "Conversation · thinking hidden — auth rework" }),
  ).toBeVisible();
  await expect(message).toBeHidden();
  await page.keyboard.press("t");
  await expect(message).toBeVisible();

  // The All tab clicked has focus; shift+tab wraps round to the last tab, leaving focus there.
  const tabs = conversation.getByRole("tab");
  const focused = () => page.evaluate(() => document.activeElement?.textContent ?? "");
  const focusedBefore = await focused();
  await page.keyboard.press("Shift+Tab");
  await expect(tabs.last()).toHaveAttribute("aria-selected", "true");
  await expect(conversation.getByRole("tab", { name: /All/ })).toHaveAttribute(
    "aria-selected",
    "false",
  );
  expect(await focused()).toBe(focusedBefore);
});

test("reopening a session whose last 500 events are a coder's shows the planner's earlier message", async ({
  page,
}) => {
  const coding = Array.from({ length: 499 }, (_, index) => ({
    type: "progress_noted" as const,
    agent_id: "agent-3",
    task_id: "1",
    note: `step ${index + 1}`,
  }));
  const served = servedWith(
    { type: "agent_started", agent_id: "agent-3", role: "coder", task_id: "1" },
    ...coding,
  );
  const plane = await viewServed(page, {
    ...served,
    firstSeq: 1000,
    rolePages: {
      planner: [
        { type: "message_sent", agent: "planner", command_id: "m1", text: "Plan the login" },
      ],
    },
  });
  const conversation = conversationOf(page);

  await conversation.getByRole("tab", { name: /planner/ }).click();

  await expect(conversation.getByText("Plan the login")).toBeVisible();
  const asked = plane.sent("history").map((envelope) => envelope.payload);
  expect(asked).toEqual([expect.objectContaining({ role: "planner", limit: 200 })]);
});
