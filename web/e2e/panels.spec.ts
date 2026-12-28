import { expect, type Page, test } from "@playwright/test";
import type { ScenarioChanged, StepState, TaskState } from "../src/protocol";
import { viewSession } from "./support/journey";

function panel(page: Page, name: string) {
  return page.getByRole("complementary", { name: "Sidebar" }).getByRole("region", { name });
}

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
  await expect(lines).toHaveText([/^Lint \d+s$/, "Unit tests"]);
  plane.push({ type: "verification_changed", steps: steps("passed", "running") });
  plane.push({ type: "verification_finished", task_id: "7", step: 0, result: "passed" });
  await expect(lines).toHaveText(["Lint", /^Unit tests \d+s$/]);
  plane.push({ type: "verification_changed", steps: steps("passed", "failed") });
  plane.push({ type: "verification_finished", task_id: "7", step: 1, result: "failed" });
  await expect(lines).toHaveText(["Lint", "Unit tests"]);

  const output = Array.from({ length: 30 }, (_, index) => `FAILED test_${index + 1}`).join("\n");
  plane.push({
    type: "verification_changed",
    steps: [{ name: "Mutation", status: "failed" }],
    title: "mutation",
    output,
  });
  await expect(verification.getByText("mutation", { exact: true })).toBeVisible();
  await expect(lines).toHaveText(["Mutation"]);
  const tail = Array.from({ length: 10 }, (_, index) => `FAILED test_${index + 21}`).join("\n");
  await expect(verification.locator(".output")).toHaveText(tail);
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

  const body = verification.locator(".card-body");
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

test("a merge hold names the holding set in the task list's title and the waiting task's row", {
  tag: ["@key:enter"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  const list = page.getByRole("region", { name: /^Task list/ });
  const state = {
    type: "session_state_changed",
    session: "s1",
    active: true,
    state: "idle",
    viewers: 1,
  } as const;
  plane.push({
    type: "tasks_changed",
    tasks: [{ id: "7", status: "completed", task: { prompt: "Add login" } }],
  });
  await expect(list).toHaveAccessibleName("Task list");

  plane.push({
    ...state,
    merge_holds: [{ set: "stress", commit: "1a2b3c4d5e", reason: "Stress tests failed" }],
    waiting_to_merge: ["7"],
  });
  await expect(list).toHaveAccessibleName("Task list · merges held: stress failed");
  await expect(list.getByRole("heading")).toHaveText("Work");
  await expect(list.getByRole("listitem").first()).toContainText("waiting to merge");
  await expect(panel(page, "Merge holds")).toHaveCount(0);
  plane.push(state);
  await expect(list).toHaveAccessibleName("Task list");
});

test("the Reviews tab, picked by click, draws its tasks in a group per origin, newest first", {
  tag: ["@key:j"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  const review = (id: string, origin: string, status: "running" | "completed"): TaskState => ({
    id,
    status,
    origin,
    queued_as: "review",
    task: { prompt: `Review ${id}` },
  });
  plane.push({
    type: "tasks_changed",
    tasks: [
      review("1", "merge-pass", "completed"),
      review("2", "fit-review", "running"),
      review("3", "merge-pass", "completed"),
    ],
  });
  const list = page.getByRole("region", { name: /^Task list/ });

  await page.getByRole("tablist", { name: "Panel" }).getByRole("tab").nth(1).click();
  const groups = list.getByRole("group");
  await expect(groups).toHaveCount(2);
  await expect(groups.locator(".card-head")).toHaveText([
    "Merge passdone",
    "Fit review1 of 1 running",
  ]);
  await expect(groups.nth(1).getByRole("img").first()).toHaveAccessibleName("running");
  await expect(groups.nth(0).getByRole("listitem")).toHaveCount(0);
  await groups.nth(0).getByRole("button", { name: "2 review tasks" }).click();
  await expect(groups.nth(0).getByRole("listitem")).toHaveText([/^1 Merge pass/, /^3 Merge pass/]);

  await groups.nth(0).getByRole("listitem").last().click();
  await page.keyboard.press("j");
  await expect(groups.nth(1).getByRole("listitem")).toHaveAttribute("aria-current", "true");
});

test("a reviewed task's Work row carries its lens strip, and the fix filed from it its origin", async ({
  page,
}) => {
  const plane = await viewSession(page);
  const lens = (id: string, role: string, status: "running" | "completed"): TaskState => ({
    id,
    status,
    queued_as: "review",
    reviewed: ["7"],
    task: { prompt: `Review 7 as ${role}`, role },
  });
  plane.push({
    type: "tasks_changed",
    tasks: [
      { id: "7", status: "completed", commit: "8e41c2a9d0", task: { prompt: "Add a bucket" } },
      { id: "14", status: "pending", fixes: "7", task: { prompt: "Guard the bucket" } },
      lens("r1", "fit-reviewer", "completed"),
      lens("r2", "bugs-reviewer", "running"),
      {
        ...lens("r3", "security-reviewer", "completed"),
        findings: [
          {
            id: "F1",
            title: "Skew",
            lens: "security-reviewer",
            blocking: true,
            outcome: "filed",
            task: "14",
          },
        ],
      },
    ],
  });
  const list = page.getByRole("region", { name: /^Task list/ });
  const reviewed = list.getByRole("listitem").filter({ hasText: "Add a bucket" });

  await expect(list.getByRole("listitem")).toHaveCount(2);
  await expect(reviewed).toContainText("landed 8e41c2a");
  const squares = reviewed.locator(".review-strip").getByRole("img");
  await expect(squares).toHaveCount(3);
  for (const [index, name] of ["Fit: clean", "Bugs: running", "Security: blocking"].entries()) {
    await expect(squares.nth(index)).toHaveAccessibleName(name);
  }
  await expect(reviewed.locator(".review-strip")).toContainText("1 finding");
  await expect(reviewed.locator(".review-strip")).toContainText("→ fixes #14");
  await expect(list.getByRole("listitem").filter({ hasText: "Guard the bucket" })).toContainText(
    "from review of #7 · blocking",
  );
});

test("whether review is paused shows under the agents pane", {
  tag: ["@key:enter"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  const agents = panel(page, "Agents");

  plane.push({ type: "review_status", paused: false, open_batches: 2 });
  await expect(agents.locator(".pane-subtitle")).toHaveText("review: active · 2 open");
  plane.push({ type: "review_status", paused: true, open_batches: 0 });
  await expect(agents.locator(".pane-subtitle")).toHaveText("review: paused");
});

test("the verification card is headed Verification, the task being verified beside it on one line", async ({
  page,
}) => {
  const plane = await viewSession(page);
  plane.push({
    type: "tasks_changed",
    tasks: [{ id: "8", status: "verifying", task: { prompt: "Wire the limiter into login" } }],
  });
  plane.push({ type: "verification_changed", steps: steps("running", "pending") });
  const head = panel(page, "Verification steps").locator(".card-head");

  await expect(head.getByRole("heading")).toHaveText("Verification");
  await expect(head.locator(".sub")).toHaveText("task 8");
  const title = await head.getByRole("heading").boundingBox();
  const sub = await head.locator(".sub").boundingBox();
  expect(
    title && sub && Math.abs(title.y + title.height / 2 - (sub.y + sub.height / 2)),
  ).toBeLessThan(2);
});

test("the panel head's tabs switch by click to Reviews' rows, then Checks' steps and holds", {
  tag: ["@key:enter"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  const tabs = page.getByRole("tablist", { name: "Panel" }).getByRole("tab");
  const list = page.getByRole("region", { name: /^Task list/ });
  plane.push({
    type: "tasks_changed",
    tasks: [
      { id: "3", status: "completed", queued_as: "task", task: { prompt: "Add login" } },
      { id: "4", status: "pending", queued_as: "review", task: { prompt: "Review task 3" } },
      { id: "5", status: "completed", task: { prompt: "Fix the parser" } },
    ],
  });
  await expect(tabs).toHaveText(["Work 2", "Reviews 1", "Checks"]);
  await expect(list.getByRole("listitem")).toHaveCount(2);

  await tabs.nth(1).click();
  await expect(tabs.nth(1)).toHaveAttribute("aria-selected", "true");
  await expect(list.getByRole("heading")).toHaveText("Reviews");
  await list.getByRole("button", { name: "1 review task" }).click();
  await expect(list.getByRole("listitem")).toHaveText([/4 Review task 3/]);
  await expect(list.getByText("New task")).toHaveCount(0);

  plane.push({
    type: "session_state_changed",
    session: "s1",
    active: true,
    state: "idle",
    viewers: 1,
    merge_holds: [{ set: "stress", commit: "1a2b3c4d5e", reason: "Stress tests failed" }],
    waiting_to_merge: ["5", "3"],
  });
  await tabs.nth(2).click();
  await expect(list).toHaveCount(0);
  const sidebar = page.getByRole("complementary", { name: "Sidebar" });
  await expect(sidebar.getByRole("region")).toHaveCount(2);
  await expect(sidebar.getByRole("region").first()).toHaveAccessibleName("Verification steps");
  const holds = panel(page, "Merge holds");
  await expect(holds.getByRole("list", { name: "Holds" })).toContainText("stress");
  await expect(
    holds.getByRole("list", { name: "Waiting to merge" }).getByRole("listitem"),
  ).toHaveText(["5 Fix the parser", "3 Add login"]);
});

function buildScenario(id: number, approval: string, status: string): ScenarioChanged {
  return {
    type: "scenario_changed",
    scenario_id: id,
    title: `Scenario ${id} holds`,
    sentence: `Given ${id}, when it runs, then it holds.`,
    author: "planner",
    approval,
    status,
    needs: [],
  };
}

test("Checks lists the scenarios after the holds, and Approve all approves every draft", {
  tag: ["@key:enter"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  await page.getByRole("tablist", { name: "Panel" }).getByRole("tab").nth(2).click();
  const scenarios = panel(page, "Scenarios");
  await expect(scenarios).toHaveCount(0);

  plane.push(buildScenario(1, "draft", "failing"));
  plane.push(buildScenario(2, "draft", "waiting"));
  plane.push(buildScenario(3, "approved", "passing"));
  const sidebar = page.getByRole("complementary", { name: "Sidebar" });
  await expect(sidebar.getByRole("region").last()).toHaveAccessibleName("Scenarios");
  await expect(scenarios.getByText("2 to approve")).toBeVisible();
  await expect(scenarios.getByRole("listitem")).toHaveText([
    /^S1Scenario 1 holdsdraft · failingApprove$/,
    /^S2Scenario 2 holdsdraft · waitingApprove$/,
    /^S3Scenario 3 holdspassing$/,
  ]);

  await scenarios.getByRole("button", { name: "Approve all" }).click();
  expect((await plane.next("approve_scenarios")).payload.scenario_ids).toEqual([1, 2]);
  plane.push(buildScenario(1, "approved", "failing"));
  plane.push(buildScenario(2, "approved", "waiting"));
  await expect(scenarios.getByRole("button")).toHaveCount(0);
  await expect(scenarios.getByText("2 to approve")).toHaveCount(0);
});

function lensOf(
  reviewed: string,
  id: string,
  role: string,
  status: "running" | "completed",
): TaskState {
  return {
    id,
    status,
    queued_as: "review",
    reviewed: [reviewed],
    task: { prompt: `Review ${reviewed} as ${role}`, role },
  };
}

const REVIEW_OF_7: TaskState[] = ["fit", "bugs", "tests", "logic", "security", "performance"].map(
  (lens, index) => ({
    ...lensOf("7", `r${index + 1}`, `${lens}-reviewer`, "completed"),
    ...(lens === "security"
      ? {
          findings: [
            {
              id: "F1",
              title: "Clock skew",
              lens: "security-reviewer",
              blocking: true,
              outcome: "filed",
              task: "14",
            },
          ],
        }
      : {}),
  }),
);

const REVIEWED_TASKS: TaskState[] = [
  { id: "6", status: "completed", commit: "5d0c3b19aa", task: { prompt: "Add a limit" } },
  { id: "7", status: "completed", commit: "8e41c2a9d0", task: { prompt: "Add a bucket" } },
  { id: "14", status: "pending", fixes: "7", task: { prompt: "Guard the bucket" } },
  ...REVIEW_OF_7,
  lensOf("6", "q1", "fit-reviewer", "running"),
  lensOf("6", "q2", "bugs-reviewer", "running"),
];

test("a Reviews group shows its strip and findings over its folded rows, running or done, its lens rows titled by lens", {
  tag: ["@key:enter"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  plane.push({ type: "tasks_changed", tasks: REVIEWED_TASKS });
  const list = page.getByRole("region", { name: /^Task list/ });

  await page.getByRole("tablist", { name: "Panel" }).getByRole("tab").nth(1).click();
  const done = list.getByRole("group", { name: "Review of #7" });
  const running = list.getByRole("group", { name: "Review of #6" });
  const disclosure = done.getByRole("button", { name: "6 review tasks" });
  await expect(done.locator(".review-strip").getByRole("img")).toHaveCount(6);
  await expect(done.locator(".finding")).toHaveText([
    "F1Clock skewblockingsecurity · filed as #14",
  ]);
  await expect(disclosure).toHaveAttribute("aria-expanded", "false");
  await expect(done.getByRole("listitem")).toHaveCount(0);
  await expect(running.getByRole("listitem")).toHaveCount(0);

  await disclosure.click();
  await running.getByRole("button", { name: "2 review tasks" }).click();

  await expect(disclosure).toHaveAttribute("aria-expanded", "true");
  await expect(done.getByRole("listitem")).toHaveCount(6);
  await expect(running.getByRole("listitem")).toHaveText([/^q1 Fit/, /^q2 Bugs/]);
});

test("on Reviews, a click closes a done group holding the highlight, and j/k reopen it on entry", {
  tag: ["@key:j", "@key:k"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  plane.push({ type: "tasks_changed", tasks: REVIEWED_TASKS });
  const list = page.getByRole("region", { name: /^Task list/ });
  await page.getByRole("tablist", { name: "Panel" }).getByRole("tab").nth(1).click();
  const running = list.getByRole("group", { name: "Review of #6" });
  const done = list.getByRole("group", { name: "Review of #7" });
  const disclosure = done.getByRole("button", { name: "6 review tasks" });
  await running.getByRole("button", { name: "2 review tasks" }).click();
  await running.getByRole("listitem").last().click();
  await page.keyboard.press("j");
  await expect(disclosure).toHaveAttribute("aria-expanded", "true");

  await disclosure.click();

  await expect(disclosure).toHaveAttribute("aria-expanded", "false");
  await expect(done.getByRole("listitem")).toHaveCount(0);

  await disclosure.click();

  await expect(disclosure).toHaveAttribute("aria-expanded", "true");
  await expect(done.getByRole("listitem")).toHaveCount(6);

  await disclosure.click();
  await expect(done.getByRole("listitem")).toHaveCount(0);
  await page.keyboard.press("k");
  await expect(running.getByRole("listitem").last()).toHaveAttribute("aria-current", "true");
  await expect(disclosure).toHaveAttribute("aria-expanded", "false");
  await page.keyboard.press("j");

  await expect(disclosure).toHaveAttribute("aria-expanded", "true");
  await expect(done.getByRole("listitem").first()).toHaveAttribute("aria-current", "true");
  await page.keyboard.press("j");
  await expect(done.getByRole("listitem").nth(1)).toHaveAttribute("aria-current", "true");
});

test("on Reviews, j from the last row of an open group moves into the next group, opening it", {
  tag: ["@key:j"],
}, async ({ page }) => {
  const plane = await viewSession(page);
  plane.push({ type: "tasks_changed", tasks: REVIEWED_TASKS });
  const list = page.getByRole("region", { name: /^Task list/ });
  await page.getByRole("tablist", { name: "Panel" }).getByRole("tab").nth(1).click();
  const running = list.getByRole("group", { name: "Review of #6" });
  const done = list.getByRole("group", { name: "Review of #7" });
  await expect(list.getByRole("group").first()).toHaveAccessibleName("Review of #6");
  await expect(done.getByRole("listitem")).toHaveCount(0);

  await running.getByRole("button", { name: "2 review tasks" }).click();
  await running.getByRole("listitem").last().click();
  await page.keyboard.press("j");

  await expect(done.getByRole("button", { name: "6 review tasks" })).toHaveAttribute(
    "aria-expanded",
    "true",
  );
  await expect(done.getByRole("listitem").first()).toHaveAttribute("aria-current", "true");
});

test("the pipeline's chevrons sit on their stages' numbers' line", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await viewSession(page);
  const stages = page.getByRole("region", { name: "Pipeline" }).locator(".pipe-stage");
  await expect(stages).toHaveCount(6);

  const offsets = await stages.evaluateAll((items) =>
    items.slice(1).map((stage) => {
      const chevron = getComputedStyle(stage, "::before");
      const box = stage.getBoundingClientRect();
      const centre = box.top + parseFloat(chevron.top) + parseFloat(chevron.lineHeight) / 2;
      const number = (stage.querySelector(".n") as HTMLElement).getBoundingClientRect();
      return Math.abs(centre - (number.top + number.height / 2));
    }),
  );
  expect(offsets).toHaveLength(5);
  for (const offset of offsets) {
    expect(offset).toBeLessThanOrEqual(3);
  }
});
