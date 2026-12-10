/** The Flow view: switching to it, its tabs and filters, and the selection it shares. */

import { expect, type Page, test } from "@playwright/test";
import type { ControlPlane } from "./support/controlPlane";
import { viewSession } from "./support/journey";

/** A locator's box on the page. */
interface Box {
  readonly x: number;
  readonly y: number;
  readonly width: number;
  readonly height: number;
}

const TASKS = [
  { id: "7", status: "completed", task: { prompt: "Add a flag" } },
  { id: "8", status: "running", task: { prompt: "Fix the parser" } },
] as const;

/**
 * Click Flow's `Session` window in `page`, so tasks timed on 2026-12-09 draw as they did, not
 * folded into Live's summary of earlier work.
 */
async function showSession(page: Page): Promise<void> {
  await page.locator(".flow-windows").getByRole("button", { name: "Session" }).click();
}

/** Push 30 landed tasks a minute apart to `plane`, merges held by stress and #30 waiting. */
function pushThirtyLanded(plane: ControlPlane): void {
  plane.push({
    type: "tasks_changed",
    tasks: Array.from({ length: 30 }, (_, n) => ({
      id: String(n + 1),
      status: "completed",
      commit: `${n + 1}e41c2a99`,
      started_at: new Date(Date.parse("2026-12-09T10:00:00Z") + n * 60_000).toISOString(),
      ended_at: new Date(Date.parse("2026-12-09T10:05:00Z") + n * 60_000).toISOString(),
      task: { prompt: `task ${n + 1}` },
    })),
  });
  plane.push({
    type: "session_state_changed",
    session: "s1",
    active: true,
    state: "idle",
    viewers: 1,
    merge_holds: [{ set: "stress", commit: "1a2b3c4d5e", reason: "stress failed" }],
    waiting_to_merge: ["30"],
  });
}

test("alt+v shows Flow in place of the composer, 3, 1 and 2 pick its tabs, alt+v goes back", {
  tag: ["@key:enter", "@key:alt+v", "@key:1", "@key:2", "@key:3"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  plane.push({ type: "tasks_changed", tasks: [...TASKS] });
  const flow = page.getByRole("region", { name: "Flow" });
  const prompt = page.getByRole("textbox", { name: /^Prompt/ });

  await page.keyboard.press("Alt+v");
  await expect(flow).toBeVisible();
  await expect(prompt).toBeHidden();
  await expect(page.getByRole("tab", { name: "Metro" })).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("3");
  await expect(page.getByRole("tab", { name: "Trace" })).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("1");
  await expect(page.getByRole("tab", { name: "Orbital" })).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("2");
  await expect(page.getByRole("tab", { name: "Metro" })).toHaveAttribute("aria-selected", "true");
  const attention = page.getByRole("button", { name: "Needs attention" });
  await attention.click();
  await expect(attention).toHaveAttribute("aria-pressed", "true");

  await page.keyboard.press("Alt+v");
  await expect(flow).toBeHidden();
  await expect(prompt).toBeVisible();
  await prompt.click();
  await page.keyboard.press("Alt+v");
  await expect(flow).toBeHidden();
});

test("j and k select a task in Flow, highlighting its row; enter shows the hidden panel on it", {
  tag: ["@key:enter", "@key:alt+v", "@key:j", "@key:k", "@key:ctrl+b"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  plane.push({ type: "tasks_changed", tasks: [...TASKS] });
  plane.push({ type: "task_started", task_id: "8" });
  const list = page.getByRole("region", { name: /^Task list/ });
  const row = (id: string) => list.locator(`li[data-task="${id}"]`);

  await page.keyboard.press("Alt+v");
  // Session runs Metro's lines in task order; Live's order by last activity reads the clock.
  await showSession(page);
  await page.keyboard.press("j");
  await page.keyboard.press("j");
  await page.keyboard.press("k");
  await expect(row("7")).toHaveAttribute("aria-current", "true");
  await page.keyboard.press("j");
  await expect(row("8")).toHaveAttribute("aria-current", "true");
  await page.keyboard.press("Control+b");
  await expect(list).toBeHidden();

  await page.keyboard.press("Enter");
  await expect(list).toHaveAccessibleName("Task list · held");
  await expect(row("8")).toHaveAttribute("aria-current", "true");

  await page.keyboard.press("Alt+v");
  await expect(page.locator('.timeline [aria-current="true"]')).toContainText("8");
});

test("Flow opens on Metro, drawing a line per task, and j selects the top line, the newest", {
  tag: ["@key:alt+v", "@key:j"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  plane.push({ type: "tasks_changed", tasks: [...TASKS] });
  const flow = page.getByRole("region", { name: "Flow" });
  const line = (id: string) => flow.locator(`.metro-line[data-task="${id}"]`);

  await page.keyboard.press("Alt+v");
  await expect(page.getByRole("tab", { name: "Metro" })).toHaveAttribute("aria-selected", "true");
  await expect(flow.getByRole("img", { name: "Metro" })).toBeVisible();
  await expect(line("8").locator(".metro-label")).toHaveText("#8 Fix the parser");

  await page.keyboard.press("j");
  await expect(line("8")).toHaveAttribute("aria-current", "true");
  await expect(
    page.getByRole("region", { name: /^Task list/ }).locator('li[data-task="8"]'),
  ).toHaveAttribute("aria-current", "true");
});

test("3 opens Trace, whose Why card reads the sentence saying why merges are held", {
  tag: ["@key:alt+v", "@key:3"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  plane.push({
    type: "tasks_changed",
    tasks: [
      {
        id: "7",
        status: "completed",
        commit: "8e41c2a99",
        started_at: "2026-12-09T10:00:00Z",
        ended_at: "2026-12-09T10:10:00Z",
        task: { prompt: "Add a flag" },
      },
      { id: "8", status: "completed", task: { prompt: "Fix the parser" } },
    ],
  });
  plane.push({
    type: "session_state_changed",
    session: "s1",
    active: true,
    state: "idle",
    viewers: 1,
    merge_holds: [{ set: "stress", commit: "1a2b3c4d5e", reason: "stress failed" }],
    waiting_to_merge: ["8"],
  });
  const flow = page.getByRole("region", { name: "Flow" });

  await page.keyboard.press("Alt+v");
  await showSession(page);
  await page.keyboard.press("3");
  await expect(page.getByRole("tab", { name: "Trace" })).toHaveAttribute("aria-selected", "true");
  await expect(flow.getByRole("region", { name: "Why merges are held" })).toContainText(
    "Merges are held by stress: stress failed. Waiting to merge: #8.",
  );
  await expect(flow.locator('.trace-gates tr[data-task="7"]')).toContainText("8e41c2a");
  await expect(flow.locator('.trace-label[data-task="7"] b')).toHaveText("#7 Add a flag");
});

test("Trace's axis sticks to the top as the waterfall scrolls; the Why card matches the Gates", {
  tag: ["@key:alt+v", "@key:3"],
}, async ({ page }) => {
  pushThirtyLanded(await viewSession(page));
  const flow = page.getByRole("region", { name: "Flow" });
  const trace = flow.locator(".trace");

  await page.keyboard.press("Alt+v");
  await showSession(page);
  await page.keyboard.press("3");
  await expect(flow.locator('.trace-label[data-task="30"]')).toBeAttached();
  await trace.evaluate((element) => {
    element.scrollTop = element.scrollHeight;
  });
  await expect.poll(() => trace.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
  const traceBox = (await trace.boundingBox()) as Box;
  const axisBox = (await flow.locator(".trace-axis").boundingBox()) as Box;
  const why = flow.getByRole("region", { name: "Why merges are held" });
  const whyBox = (await why.boundingBox()) as Box;
  const gatesBox = (await flow
    .getByRole("region", { name: "Gates by landing" })
    .boundingBox()) as Box;

  expect(Math.abs(axisBox.y - traceBox.y)).toBeLessThanOrEqual(2);
  expect(Math.abs(whyBox.height - gatesBox.height)).toBeLessThanOrEqual(1);
});

test("Trace's bars and ticks span the axis's right cell, not the label column beside it", {
  tag: ["@key:alt+v", "@key:3"],
}, async ({ page }) => {
  pushThirtyLanded(await viewSession(page));
  const flow = page.getByRole("region", { name: "Flow" });
  const cell = flow.locator(".trace-axis > div");
  const cellWidth = () => cell.evaluate((element) => element.getBoundingClientRect().width);
  const widthOf = (selector: string) =>
    flow.locator(selector).evaluate((element) => element.getBoundingClientRect().width);

  await page.keyboard.press("Alt+v");
  await page.keyboard.press("3");
  await expect(flow.locator('.trace-label[data-task="30"]')).toBeAttached();
  await expect.poll(cellWidth).toBeGreaterThan(0);
  await expect
    .poll(async () => Math.abs((await widthOf(".trace-bars svg")) - (await cellWidth())))
    .toBeLessThanOrEqual(1);
  const cellBox = (await cell.boundingBox()) as Box;
  const axisBox = (await flow.locator(".trace-axis svg").boundingBox()) as Box;
  const nowBox = (await flow.locator(".trace-ticks text").last().boundingBox()) as Box;

  expect(Math.abs(axisBox.width - cellBox.width)).toBeLessThanOrEqual(1);
  expect(nowBox.x + nowBox.width).toBeLessThanOrEqual(cellBox.x + cellBox.width);
});

test("1 opens Orbital, drawing a spoke per task, and a click on a spoke selects its task", {
  tag: ["@key:alt+v", "@key:1"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  plane.push({ type: "tasks_changed", tasks: [...TASKS] });
  const flow = page.getByRole("region", { name: "Flow" });
  const spoke = (id: string) => flow.locator(`.orbital-spoke[data-task="${id}"]`);

  await page.keyboard.press("Alt+v");
  await page.keyboard.press("1");
  await expect(flow.getByRole("img", { name: "Orbital" })).toBeVisible();
  await expect(spoke("8").locator(".orbital-label")).toHaveText("#8 Fix the parser");

  await spoke("8").locator(".orbital-node").click();
  await expect(spoke("8")).toHaveAttribute("aria-current", "true");
  await expect(
    page.getByRole("region", { name: /^Task list/ }).locator('li[data-task="8"]'),
  ).toHaveAttribute("aria-current", "true");
});

test("with 18 tasks, enter on Orbital's landed spoke lists them; a click on one selects it", {
  tag: ["@key:alt+v", "@key:1", "@key:j", "@key:enter"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  const tasks = Array.from({ length: 18 }, (_, at) => ({
    id: String(at + 1),
    status: at < 10 ? ("completed" as const) : ("running" as const),
    task: { prompt: `Task ${at + 1}` },
  }));
  plane.push({ type: "tasks_changed", tasks });
  const flow = page.getByRole("region", { name: "Flow" });
  const card = page.getByRole("region", { name: "Landed" });

  await page.keyboard.press("Alt+v");
  await page.keyboard.press("1");
  await expect(flow.locator('.orbital-spoke[data-task="landed"] .orbital-label')).toHaveText(
    "10 landed",
  );
  await page.keyboard.press("j");
  await page.keyboard.press("Enter");
  await expect(card.getByRole("button")).toHaveCount(10);

  await card.getByRole("button", { name: "3 Task 3" }).click();
  await expect(card).toBeHidden();
  await expect(
    page.getByRole("region", { name: /^Task list/ }).locator('li[data-task="3"]'),
  ).toHaveAttribute("aria-current", "true");
});

test("v switches Metro to 3D, drawing its canvas and a #7 label, and back to 2D", {
  tag: ["@key:alt+v", "@key:v"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  plane.push({ type: "tasks_changed", tasks: [...TASKS] });
  const flow = page.getByRole("region", { name: "Flow" });
  const scene = flow.getByRole("figure", { name: "Metro in 3D" });

  await page.keyboard.press("Alt+v");
  await page.keyboard.press("v");

  await expect(scene.locator("canvas")).toBeVisible();
  await expect(scene.locator('[data-task="7"]')).toHaveText("#7 Add a flag");
  await expect(page.getByRole("button", { name: "3D" })).toHaveAttribute("aria-pressed", "true");
  await page.keyboard.press("v");
  await expect(scene).toBeHidden();
  await expect(flow.getByRole("img", { name: "Metro" })).toBeVisible();
});

test("Trace in 3D draws its skyline, a #7 label and where the tokens went", {
  tag: ["@key:alt+v", "@key:3", "@key:v"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  plane.push({
    type: "tasks_changed",
    tasks: [
      {
        id: "7",
        status: "completed",
        commit: "8e41c2a99",
        started_at: "2026-12-09T10:00:00Z",
        ended_at: "2026-12-09T10:10:00Z",
        task: { prompt: "Add a flag" },
        usage: { input_tokens: 600_000 },
      },
    ],
  });
  const flow = page.getByRole("region", { name: "Flow" });
  const scene = flow.getByRole("figure", { name: "Trace in 3D" });

  await page.keyboard.press("Alt+v");
  await showSession(page);
  await page.keyboard.press("3");
  await page.keyboard.press("v");

  await expect(scene.locator("canvas")).toBeVisible();
  await expect(scene.getByText("Where the tokens went")).toBeVisible();
  await expect(scene).toContainText("code 100%");
  await expect(scene.locator('[data-task="7"]')).toHaveText("#7");
});

test("1 then v opens Orbital in 3D, its core reading Plan and the count of tasks", {
  tag: ["@key:alt+v", "@key:1", "@key:v"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  plane.push({ type: "tasks_changed", tasks: [...TASKS] });
  const flow = page.getByRole("region", { name: "Flow" });
  const scene = flow.getByRole("figure", { name: "Orbital in 3D" });

  await page.keyboard.press("Alt+v");
  await page.keyboard.press("1");
  await page.keyboard.press("v");

  await expect(scene.locator("canvas")).toBeVisible();
  await expect(scene.locator(".l3.core")).toHaveText(`Plan · ${TASKS.length} tasks`);
  await expect(scene.locator('[data-task="7"]')).toHaveText("#7 Add a flag");
});
