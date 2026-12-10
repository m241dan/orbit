/** The task list: its rows, held and moved through, why a task failed, and hiding the sidebar. */

import { expect, type Locator, type Page, test } from "@playwright/test";
import type { TaskState } from "../src/protocol";
import { viewSession } from "./support/journey";

declare global {
  interface Window {
    /** Whether the app took each `ctrl+b` the page saw pressed from the browser. */
    sidebarKeys: boolean[];
  }
}

test("l selects the task list, enter and j reach a failed task, f says why, ctrl+b hides it", {
  tag: ["@key:enter", "@key:l", "@key:j", "@key:f", "@key:esc", "@key:ctrl+b"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  plane.push({
    type: "tasks_changed",
    tasks: [
      { id: "7", status: "completed", task: { prompt: "Add a flag" } },
      { id: "39", status: "running", task: { prompt: "Fix the parser" } },
      {
        id: "40",
        status: "error",
        task: { prompt: "Tidy the docs" },
        reason: "Unit tests failed",
        reason_detail: "3 tests failed in tests/test_parser.py",
      },
    ],
  });
  const list = page.getByRole("region", { name: /^Task list/ });
  const rows = list.getByRole("listitem");
  await expect(rows).toHaveCount(3);
  await expect(rows.nth(0)).toContainText("7 Add a flag");
  await expect(rows.nth(2)).toContainText("↳ Unit tests failed");

  await page.keyboard.press("l");
  await page.keyboard.press("Enter");
  await expect(rows.nth(1)).toHaveAttribute("aria-current", "true");
  await page.keyboard.press("j");
  await expect(rows.nth(2)).toHaveAttribute("aria-current", "true");
  await page.keyboard.press("f");
  const why = page.getByRole("dialog", { name: "Why task 40 failed" });
  await expect(why).toContainText("3 tests failed in tests/test_parser.py");

  await page.keyboard.press("Escape");
  await expect(why).toBeHidden();
  await page.keyboard.press("Escape");
  await expect(list).toHaveAccessibleName("Task list · held");
  await expect(list.locator(".card-head .sub")).toHaveText("held");

  await page.evaluate(() => {
    window.sidebarKeys = [];
    window.addEventListener("keydown", (event) => {
      if (event.ctrlKey && event.key === "b") {
        window.sidebarKeys.push(event.defaultPrevented);
      }
    });
  });
  await page.keyboard.press("Control+b");
  await expect(list).toBeHidden();
  expect(await page.evaluate(() => window.sidebarKeys)).toEqual([true]);
  expect(await page.evaluate(() => document.hasFocus())).toBe(true);
});

test("L narrows the active task list to each lane in turn, then shows every task again", {
  tag: ["@key:enter", "@key:l", "@key:L"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  plane.push({
    type: "tasks_changed",
    tasks: [
      { id: "7", status: "completed", task: { prompt: "Add a flag" } },
      { id: "8", status: "pending", task: { prompt: "Plan the rename", role: "planner" } },
      { id: "9", status: "pending", task: { prompt: "Fix the parser" } },
    ],
  });
  const rows = page.getByRole("region", { name: /^Task list/ }).getByRole("listitem");
  await expect(rows).toHaveCount(3);

  await page.keyboard.press("l");
  await page.keyboard.press("Enter");
  await page.keyboard.press("Shift+L");
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText("Plan the rename");
  await page.keyboard.press("Shift+L");
  await expect(rows).toHaveCount(2);
  await expect(rows.nth(0)).toContainText("Add a flag");
  await expect(rows.nth(1)).toContainText("Fix the parser");
  await page.keyboard.press("Shift+L");
  await expect(rows).toHaveCount(3);
});

test("twelve tasks scroll in the task list card's own body, the panel body showing the cards under it whole", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1280, height: 600 });
  const plane = await viewSession(page);
  plane.push({ type: "tasks_changed", tasks: twelveTasks(0) });
  const list = page.getByRole("region", { name: /^Task list/ });
  await expect(list.getByRole("listitem")).toHaveCount(12);
  await expect(list.locator(".tid").first()).toHaveText("1");

  const rows = list.locator(".task-rows");
  expect(await rows.evaluate((element) => element.scrollHeight > element.clientHeight)).toBe(true);
  const body = page.locator("aside.panel > .panel-body");
  expect(await body.evaluate((element) => element.scrollHeight - element.clientHeight)).toBe(0);
});

/** Twelve tasks, the one numbered `running` running and the rest pending. */
function twelveTasks(running: number): TaskState[] {
  return Array.from({ length: 12 }, (_, index) => ({
    id: `${index + 1}`,
    status: index + 1 === running ? "running" : "pending",
    task: { prompt: `Task number ${index + 1}` },
  }));
}

test("wheeling the task list's body to its end holds the task list where it was", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1280, height: 600 });
  const plane = await viewSession(page);
  plane.push({ type: "tasks_changed", tasks: twelveTasks(2) });
  const list = page.getByRole("region", { name: /^Task list/ });
  await expect(list.getByRole("listitem")).toHaveCount(12);
  const rows = list.locator(".task-rows");

  await list.locator('[data-task="1"]').hover();
  await page.mouse.wheel(0, 5000);
  await expect(list).toHaveAccessibleName("Task list · held");
  await expect
    .poll(() =>
      rows.evaluate((element) => element.scrollTop + element.clientHeight - element.scrollHeight),
    )
    .toBeGreaterThanOrEqual(-1);
  const scrolled = await rows.evaluate((element) => element.scrollTop);
  plane.push({ type: "tasks_changed", tasks: twelveTasks(3) });
  await expect(list.locator('[data-task="3"] .status')).toHaveAccessibleName("running");

  expect(await rows.evaluate((element) => element.scrollTop)).toBe(scrolled);
});

test("wheeling over the task rows scrolls the task list's body and holds it", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 600 });
  const plane = await viewSession(page);
  plane.push({ type: "tasks_changed", tasks: twelveTasks(0) });
  const list = page.getByRole("region", { name: /^Task list/ });
  await expect(list.getByRole("listitem")).toHaveCount(12);
  const rows = list.locator(".task-rows");
  expect(await rows.evaluate((element) => element.scrollTop)).toBe(0);

  await list.locator('[data-task="1"]').hover();
  await page.mouse.wheel(0, 300);

  await expect.poll(() => rows.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
  await expect(list).toHaveAccessibleName("Task list · held");
});

test("wheeling inside the verification card's own body leaves the task list following", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1280, height: 600 });
  const plane = await viewSession(page);
  plane.push({
    type: "verification_changed",
    steps: Array.from({ length: 30 }, (_, index) => ({
      name: `Step ${index + 1}`,
      status: "pending" as const,
    })),
  });
  plane.push({ type: "tasks_changed", tasks: twelveTasks(0).slice(0, 2) });
  const list = page.getByRole("region", { name: /^Task list/ });
  await expect(list.getByRole("listitem")).toHaveCount(2);
  const steps = page.locator("aside.panel .card.verification .card-body");
  await expect(steps).toContainText("Step 30");
  expect(await steps.evaluate((element) => element.scrollHeight > element.clientHeight)).toBe(true);
  const rows = list.locator(".task-rows");

  await steps.hover();
  await page.mouse.wheel(0, 100);
  await expect.poll(() => steps.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
  expect(await rows.evaluate((element) => element.scrollTop)).toBe(0);
  await expect(list).toHaveAccessibleName("Task list");

  plane.push({ type: "tasks_changed", tasks: twelveTasks(11) });
  await expect(list.getByRole("listitem")).toHaveCount(12);
  await settle(page);
  await expect(list).toHaveAccessibleName("Task list");
  await expect(list.locator(".card-head .sub")).toHaveText("following #11");
  await expectInView(list.locator('[data-task="11"]'), rows);
});

test("the task list's body follows a running task near the bottom into view", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 600 });
  const plane = await viewSession(page);
  plane.push({ type: "tasks_changed", tasks: twelveTasks(11) });
  const list = page.getByRole("region", { name: /^Task list/ });
  await expect(list.getByRole("listitem")).toHaveCount(12);
  await expect(list).toHaveAccessibleName("Task list");
  const rows = list.locator(".task-rows");
  expect(await rows.evaluate((element) => element.scrollHeight > element.clientHeight)).toBe(true);

  await expectInView(list.locator('[data-task="11"]'), rows);
});

/**
 * Eighteen review tasks, six from each of three origins, the one numbered `running` running and
 * the rest completed; the origin of tasks 1 to 6 groups last, as its newest task comes earliest.
 */
function reviewTasks(running: number): TaskState[] {
  const origins = ["fit-review", "merge-pass", "super-review"];
  return Array.from({ length: 18 }, (_, index) => ({
    id: `${index + 1}`,
    status: index + 1 === running ? "running" : "completed",
    origin: origins[Math.floor(index / 6)] ?? "",
    queued_as: "review",
    task: { prompt: `Review number ${index + 1}` },
  }));
}

/**
 * The Reviews tab chosen at a short window, its `tasks` pushed, every group's rows shown by a click
 * on its disclosure, the task list's body overflowing.
 */
async function viewReviews(page: Page, tasks: TaskState[]) {
  await page.setViewportSize({ width: 1280, height: 600 });
  const plane = await viewSession(page);
  plane.push({ type: "tasks_changed", tasks });
  await page.getByRole("tablist", { name: "Panel" }).getByRole("tab").nth(1).click();
  const list = page.getByRole("region", { name: /^Task list/ });
  const groups = list.getByRole("group");
  await expect(groups).toHaveCount(3);
  await expect(groups.last()).toHaveAccessibleName("Fit review");
  for (const disclosure of await list.locator(".group-disclosure").all()) {
    await disclosure.click();
    await expect(disclosure).toHaveAttribute("aria-expanded", "true");
  }
  const body = list.locator(".review-groups");
  expect(await body.evaluate((element) => element.scrollHeight > element.clientHeight)).toBe(true);
  return { plane, list, groups, body };
}

/**
 * Expect the row `row` to lie within the visible rect of the scrolling body `body`, to the pixel,
 * as the offsets the list follows by are whole pixels.
 */
async function expectInView(row: Locator, body: Locator): Promise<void> {
  const box = (await row.boundingBox()) as Box;
  const view = (await body.boundingBox()) as Box;
  expect(box.y).toBeGreaterThanOrEqual(view.y - 1);
  expect(box.y + box.height).toBeLessThanOrEqual(view.y + view.height + 1);
}

test("j down the Reviews tab into its last group scrolls the task list's body to the highlighted row", {
  tag: ["@key:j"],
}, async ({ page }) => {
  const { groups, body } = await viewReviews(page, reviewTasks(0));
  await body.evaluate((element) => {
    element.scrollTop = 0;
  });
  await expect.poll(() => body.evaluate((element) => element.scrollTop)).toBe(0);

  await groups.first().getByRole("listitem").first().click();
  for (let step = 0; step < 15; step += 1) {
    await page.keyboard.press("j");
  }
  const row = groups.last().locator('[data-task="4"]');
  await expect(row).toHaveAttribute("aria-current", "true");

  await expect.poll(() => body.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
  await expectInView(row, body);
});

test("the Reviews tab follows a running task in its last group into view", async ({ page }) => {
  const { plane, list, groups, body } = await viewReviews(page, reviewTasks(0));
  plane.push({ type: "tasks_changed", tasks: reviewTasks(5) });
  await expect(list).toHaveAccessibleName("Task list");
  const row = groups.last().locator('[data-task="5"]');
  await expect(row.locator(".status")).toHaveAccessibleName("running");

  await expect.poll(() => body.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
  await expectInView(row, body);
});

test("wheeling over the Reviews groups, after a switch from Work, scrolls the task list's body and holds it", async ({
  page,
}) => {
  const { list, groups, body } = await viewReviews(page, reviewTasks(0));
  await body.evaluate((element) => {
    element.scrollTop = 0;
  });
  await expect.poll(() => body.evaluate((element) => element.scrollTop)).toBe(0);
  await expect(list).toHaveAccessibleName("Task list");

  await groups.first().locator('[data-task="13"]').hover();
  await page.mouse.wheel(0, 300);

  await expect.poll(() => body.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
  await expect(list).toHaveAccessibleName("Task list · held");
});

/** The task list's body as Work lays it out, following task 12 of twelve, scrolled to its end. */
async function followAtEnd(page: Page) {
  await page.setViewportSize({ width: 1280, height: 600 });
  const plane = await viewSession(page);
  plane.push({ type: "tasks_changed", tasks: twelveTasks(12) });
  const list = page.getByRole("region", { name: /^Task list/ });
  await expect(list.locator(".card-head .sub")).toHaveText("following #12");
  const body = list.locator(".task-rows");
  await body.evaluate((element) => {
    element.scrollTop = element.scrollHeight;
  });
  await expect
    .poll(() =>
      body.evaluate((element) => element.scrollTop + element.clientHeight - element.scrollHeight),
    )
    .toBeGreaterThanOrEqual(-1);
  return { plane, list, body };
}

/** Wait two frames of `page`, for the scroll events a layout fires to land. */
async function settle(page: Page): Promise<void> {
  await page.evaluate(
    () => new Promise((settled) => requestAnimationFrame(() => requestAnimationFrame(settled))),
  );
}

test("the task list's body clamped as fewer tasks leave it shorter leaves the task list following", async ({
  page,
}) => {
  const { plane, list, body } = await followAtEnd(page);
  const scrolled = await body.evaluate((element) => element.scrollTop);

  plane.push({ type: "tasks_changed", tasks: twelveTasks(12).slice(8) });
  await expect(list.getByRole("listitem")).toHaveCount(4);
  await expect.poll(() => body.evaluate((element) => element.scrollTop)).toBeLessThan(scrolled);
  await settle(page);

  await expect(list).toHaveAccessibleName("Task list");
});

test("the window resized under a task list scrolled to its end leaves the task list following", async ({
  page,
}) => {
  const { list, body } = await followAtEnd(page);
  const scrolled = await body.evaluate((element) => element.scrollTop);

  await page.setViewportSize({ width: 1280, height: 500 });
  await settle(page);
  await page.setViewportSize({ width: 1280, height: 800 });
  await expect.poll(() => body.evaluate((element) => element.scrollTop)).toBeLessThan(scrolled);
  await settle(page);

  await expect(list).toHaveAccessibleName("Task list");
});

test("the task list's body anchors no scroll, the task list placing the row it follows", async ({
  page,
}) => {
  await viewSession(page);
  const body = page.getByRole("region", { name: /^Task list/ }).locator(".task-rows");

  expect(await body.evaluate((element) => getComputedStyle(element).overflowAnchor)).toBe("none");
});

/** A box on the page, as Playwright measures it. */
interface Box {
  readonly x: number;
  readonly y: number;
  readonly width: number;
  readonly height: number;
}

test("a draft's Accept sits at the row's right edge, a title fitting up to it staying on one line", async ({
  page,
}) => {
  const plane = await viewSession(page);
  plane.push({
    type: "tasks_changed",
    tasks: [{ id: "12", status: "draft", task: { prompt: "Document the limit in the API" } }],
  });
  const row = page.getByRole("region", { name: /^Task list/ }).locator('[data-task="12"]');
  const title = row.locator(".t-title");
  await expect(title).toHaveText("12 Document the limit in the API");
  const rowBox = (await row.boundingBox()) as Box;
  const acceptBox = (await row.getByRole("button", { name: "Accept" }).boundingBox()) as Box;
  const titleBox = (await title.boundingBox()) as Box;
  const lineHeight = await title.evaluate((element) =>
    parseFloat(getComputedStyle(element).lineHeight),
  );

  expect(rowBox.x + rowBox.width - (acceptBox.x + acceptBox.width)).toBeLessThanOrEqual(12);
  expect(titleBox.height).toBeLessThan(lineHeight * 1.5);
});

test("a highlighted draft's menu, under its Accept, opens by a click", async ({ page }) => {
  const plane = await viewSession(page);
  plane.push({
    type: "tasks_changed",
    tasks: [{ id: "12", status: "draft", task: { prompt: "Tidy the docs" } }],
  });
  const row = page.getByRole("region", { name: /^Task list/ }).locator('[data-task="12"]');
  await row.click();
  await expect(row).toHaveAttribute("aria-current", "true");
  const menuButton = row.getByRole("button", { name: "Actions for task 12" });
  const acceptBox = (await row.getByRole("button", { name: "Accept" }).boundingBox()) as Box;
  const menuBox = (await menuButton.boundingBox()) as Box;

  expect(menuBox.y).toBeGreaterThanOrEqual(acceptBox.y + acceptBox.height);
  await menuButton.click();
  const menu = page.getByRole("menu", { name: "Task 12" });
  await expect(menu.getByRole("menuitem")).toHaveText(["Accept", "Remove", "Edit"]);
});
