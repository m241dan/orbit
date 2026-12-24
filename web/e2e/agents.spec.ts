import { expect, test } from "@playwright/test";
import { entriesOf, viewSession } from "./support/journey";

test("a row clicked, j and c cancel the second agent, which goes on AgentExited; an entry clicked takes j back", {
  tag: ["@key:j", "@key:c"],
}, async ({ page }) => {
  const plane = await viewSession(
    page,
    { type: "assistant_message", turn_id: "t0", text: "Reading the parser" },
    { type: "assistant_message", turn_id: "t0", text: "Fixing the parser" },
  );
  const reading = entriesOf(page).filter({ hasText: "Reading the parser" });
  const fixing = entriesOf(page).filter({ hasText: "Fixing the parser" });
  const agents = page.getByRole("region", { name: "Agents" });
  const rows = agents.getByRole("listitem");
  await expect(rows).toHaveText(["No agents running"]);

  plane.push({ type: "agent_started", agent_id: "agent-1", role: "coder", task_id: "7" });
  plane.push({ type: "agent_started", agent_id: "agent-2", role: "reviewer", task_id: "8" });
  await expect(rows).toHaveCount(2);
  await expect(rows.nth(0)).toContainText("agent-1 coder · task 7 · working");
  await expect(rows.nth(1)).toContainText("agent-2 reviewer · task 8 · working");

  await rows.nth(0).getByText("agent-1").click();
  await expect(rows.nth(0)).toHaveAttribute("aria-current", "true");
  await page.keyboard.press("j");
  await expect(rows.nth(1)).toHaveAttribute("aria-current", "true");
  await expect(fixing).not.toHaveAttribute("aria-current", "true");
  await page.keyboard.press("c");

  const cancel = await plane.next("cancel_agent");
  expect(cancel.payload).toEqual({ type: "cancel_agent", agent_id: "agent-2" });
  await expect(rows).toHaveCount(2);
  plane.push({ type: "agent_exited", agent_id: "agent-2", reason: "killed" });
  await expect(rows).toHaveCount(1);
  await expect(rows.nth(0)).toContainText("agent-1 coder · task 7 · working");
  await expect(rows.nth(0)).toHaveAttribute("aria-current", "true");

  await reading.getByText("Reading the parser").click();
  await expect(reading).toHaveAttribute("aria-current", "true");
  await expect(rows.nth(0)).not.toHaveAttribute("aria-current", "true");
  await page.keyboard.press("j");
  await expect(fixing).toHaveAttribute("aria-current", "true");
});

interface Box {
  readonly x: number;
  readonly y: number;
  readonly width: number;
  readonly height: number;
}

test("agent rows put the avatar on their first line, clamp what they do to two lines, and show whole under many tasks", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const plane = await viewSession(page);
  plane.push({
    type: "tasks_changed",
    tasks: Array.from({ length: 14 }, (_, index) => ({
      id: `${index + 1}`,
      status: "pending",
      task: { prompt: `Task number ${index + 1}` },
    })),
  });
  for (const [index, role] of ["coder", "reviewer", "fit-reviewer"].entries()) {
    const agent = `agent-${index + 1}`;
    plane.push({ type: "agent_started", agent_id: agent, role, task_id: `${index + 1}` });
    plane.push({
      type: "agent_request",
      agent_id: agent,
      request_id: `r${index}`,
      tool: "complete_task",
      arguments: {},
    });
  }
  const agents = page.getByRole("region", { name: "Agents" });
  const rows = agents.getByRole("listitem");
  await expect(rows).toHaveCount(3);
  await expect(rows.last()).toContainText("waiting on complete_task");

  for (const row of await rows.all()) {
    const avatar = (await row.locator(".avatar").boundingBox()) as Box;
    const id = (await row.locator(".agent-id").boundingBox()) as Box;
    const what = row.locator(".what");
    const lineHeight = await what.evaluate((element) =>
      parseFloat(getComputedStyle(element).lineHeight),
    );
    expect(Math.abs(avatar.y - id.y)).toBeLessThanOrEqual(4);
    expect(((await what.boundingBox()) as Box).height).toBeLessThanOrEqual(lineHeight * 2 + 1);
  }
  const body = page.locator("aside.panel > .panel-body");
  const card = (await agents.boundingBox()) as Box;
  const view = (await body.boundingBox()) as Box;
  expect(await body.evaluate((element) => element.scrollTop)).toBe(0);
  expect(card.y + card.height).toBeLessThanOrEqual(view.y + view.height);
});
