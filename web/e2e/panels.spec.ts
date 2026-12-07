/** The sidebar's panels following a task's verification, a set's failed run and a merge hold. */

import { expect, type Page, test } from "@playwright/test";
import type { StepState } from "../src/protocol";
import { viewSession } from "./support/journey";

/** The sidebar's panel titled `name`. */
function panel(page: Page, name: string) {
  return page.getByRole("complementary", { name: "Sidebar" }).getByRole("region", { name });
}

/** The steps `Lint` and `Unit tests`, each of the `statuses` given. */
function steps(...statuses: NonNullable<StepState["status"]>[]): StepState[] {
  return statuses.map((status, index) => ({ name: ["Lint", "Unit tests"][index] ?? "", status }));
}

test("the verification panel follows a task's steps, then a set's failed run", {
  tag: ["@key:enter"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  const verification = panel(page, "Verification steps");
  const lines = verification.getByRole("listitem");
  await expect(verification).toContainText(
    "No verification steps — work with the planner to set them up.",
  );

  plane.push({ type: "tasks_changed", tasks: [{ id: "7", task: { prompt: "Add login" } }] });
  plane.push({ type: "verification_changed", steps: steps("running", "pending") });
  plane.push({ type: "verification_started", task_id: "7", step: 0 });
  await expect(lines).toHaveText([/^◜ Lint · \d+s$/, "⏳ Unit tests"]);
  plane.push({ type: "verification_changed", steps: steps("passed", "running") });
  plane.push({ type: "verification_finished", task_id: "7", step: 0, passed: true });
  await expect(lines).toHaveText(["✅ Lint", /^◜ Unit tests · \d+s$/]);
  plane.push({ type: "verification_changed", steps: steps("passed", "failed") });
  plane.push({ type: "verification_finished", task_id: "7", step: 1, passed: false });
  await expect(lines).toHaveText(["✅ Lint", "❌ Unit tests"]);

  const output = Array.from({ length: 30 }, (_, index) => `FAILED test_${index + 1}`).join("\n");
  plane.push({
    type: "verification_changed",
    steps: [{ name: "Mutation", status: "failed" }],
    title: "mutation",
    output,
  });
  await expect(verification.getByText("mutation", { exact: true })).toBeVisible();
  await expect(lines).toHaveText(["❌ Mutation"]);
  const tail = Array.from({ length: 10 }, (_, index) => `FAILED test_${index + 21}`).join("\n");
  await expect(verification.locator(".panel-output")).toHaveText(tail);
});

test("a long failing output scrolls within its panel", { tag: ["@key:enter"] }, async ({
  page,
}) => {
  await page.setViewportSize({ width: 1280, height: 600 });
  const plane = await viewSession(page);
  const verification = panel(page, "Verification steps");
  const output = Array.from({ length: 10 }, (_, index) => `FAILED test_${index + 1}`).join("\n");

  plane.push({
    type: "verification_changed",
    steps: steps("failed", "skipped"),
    title: "mutation",
    output,
  });

  const body = verification.locator(".panel-body");
  await expect(body).toContainText("FAILED test_10");
  const sidebar = await page.getByRole("complementary", { name: "Sidebar" }).boundingBox();
  const box = await verification.boundingBox();
  expect(box && sidebar && box.y + box.height <= sidebar.y + sidebar.height + 1).toBe(true);
  const scrolled = await body.evaluate((element) => {
    element.scrollTop = element.scrollHeight;
    return element.scrollTop;
  });
  expect(scrolled).toBeGreaterThan(0);
});

test("a merge hold shows the holding set and the waiting work, and clears when it lifts", {
  tag: ["@key:enter"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  const holds = panel(page, "Merge holds");
  const state = {
    type: "session_state_changed",
    session: "s1",
    active: true,
    state: "idle",
    viewers: 1,
  } as const;
  await expect(holds).toBeHidden();

  plane.push({
    ...state,
    merge_holds: [{ set: "stress", commit: "1a2b3c4d5e", reason: "Stress tests failed" }],
    waiting_to_merge: ["7"],
  });
  await expect(holds.getByRole("listitem")).toHaveText([
    "stress failed on 1a2b3c4: Stress tests failed",
    "waiting to merge: task 7",
  ]);
  plane.push(state);
  await expect(holds).toBeHidden();
});
