/**
 * The redesigned screens, captured beside the mockups for review: each test serves the mockups'
 * moment, sets the theme by the stored choice, opens its screen by the keys a user presses and
 * saves it under its target's name, for the planner to compare by eye. It fails only when a scene
 * can't be reached or its data drifts from the mockup's, never on looks.
 */

import { fileURLToPath } from "node:url";
import { expect, type Locator, type Page, test } from "@playwright/test";
import type { ControlPlane } from "../e2e/support/controlPlane";
import { callsOf, viewServed } from "../e2e/support/journey";
import { FLOW_3D_KEY, FLOW_WINDOW_KEY } from "../src/state/flow";
import { THEME_KEY, type Theme } from "../src/view/theme";
import {
  FLOW_SCENE,
  FOLLOW_AGAIN,
  MOMENT,
  NIGHTLY_FINISHED,
  REVIEW_READ,
  REVIEW_STARTED,
  SCENE,
  WORK_SCENE,
} from "./support/scene";

/** Where the captures go, beside the targets they're compared with. */
const OUT = fileURLToPath(new URL("../../design/web-redesign/screenshots/actual", import.meta.url));

/** The most presses a scene makes to move a highlight onto the row it wants. */
const MOST_MOVES = 30;

/** The page, storing `theme` as the user's choice before it loads. */
async function chooseTheme(page: Page, theme: Theme): Promise<void> {
  await page.addInitScript(([key, value]) => localStorage.setItem(key, value), [
    THEME_KEY,
    theme,
  ] as const);
}

/** How long before the mockups' moment the page connects and its Snapshot arrives, in ms. */
const CONNECTED_AGO = 245_000;

/** How long before the mockups' moment agent-4's review turn starts, in ms, as the mockup's 3:40. */
const TURN_AGO = 220_000;

/** How long before the mockups' moment agent-4's Read starts, in ms, as the mockup's 0:12. */
const CALL_AGO = 12_000;

/** `agent`'s line in the working row. */
function workingLine(page: Page, agent: string): Locator {
  return page.locator(".working-row").filter({ hasText: agent });
}

/** agent-4's line in the working row. */
function reviewerLine(page: Page): Locator {
  return workingLine(page, "agent-4");
}

/**
 * Check the clocks read the mockup's times at its moment: agent-4's call `0:12` and turn `3:40`,
 * agent-3's turn `4:05`, and the verification card's running Unit tests step `4m05s`.
 */
async function expectMockupClocks(page: Page): Promise<void> {
  const reviewer = reviewerLine(page);
  const unitTests = page.locator(".verification .step").filter({ hasText: "Unit tests" });
  await expect(reviewer.locator(".call-clock")).toHaveText("0:12");
  await expect(reviewer.locator(".turn-clock")).toHaveText("3:40");
  await expect(workingLine(page, "agent-3").locator(".turn-clock")).toHaveText("4:05");
  await expect(unitTests.locator(".dur")).toHaveText("4m05s");
}

/**
 * Push agent-4's review live on `plane`, its turn then its Read, the page's paused clock moved on
 * between them so each reads its own time, and stop the clock at the mockups' moment, its timers
 * running. Each push is checked to have reached the page, its clock reading `0:00`, before the
 * clock moves on, and the clocks are checked to read the mockup's times at the end.
 */
async function pushReview(page: Page, plane: ControlPlane): Promise<void> {
  await page.clock.fastForward(CONNECTED_AGO - TURN_AGO);
  plane.push(REVIEW_STARTED);
  await expect(reviewerLine(page).locator(".turn-clock")).toHaveText("0:00");
  await page.clock.fastForward(TURN_AGO - CALL_AGO);
  plane.push(REVIEW_READ);
  await expect(reviewerLine(page).locator(".call-clock")).toHaveText("0:00");
  await page.clock.fastForward(CALL_AGO);
  await page.clock.setFixedTime(MOMENT);
  await expectMockupClocks(page);
}

/**
 * The page on `auth rework`, in `theme`, which the page's `<html>` is checked to show, as
 * `served` (the session scene unless given), connected before the mockups' moment and its clock
 * run on to it while agent-4's review comes live, so the clocks read real times; the control
 * plane serving it.
 */
async function openScene(page: Page, theme: Theme, served = SCENE): Promise<ControlPlane> {
  await chooseTheme(page, theme);
  // Reduced motion stills what the screenshot's own stop leaves moving, so runs save the same image.
  await page.emulateMedia({ reducedMotion: "reduce" });
  const connected = MOMENT.getTime() - CONNECTED_AGO;
  await page.clock.install({ time: connected - 1000 });
  await page.clock.pauseAt(connected);
  const plane = await viewServed(page, served);
  await pushReview(page, plane);
  await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
  return plane;
}

/** The session's spend, as the panel head shows it. */
const SPEND = "1.2M tok · $0.84";

/**
 * Check the session shows the mockup's numbers: the failed test run's line its exit code in the
 * error tone, the edit's line its lines added and removed, and the panel head the spend.
 */
async function expectMockupSession(page: Page): Promise<void> {
  const calls = callsOf(page);
  const failed = calls.filter({ hasText: "Bash" }).first();
  const edit = calls.filter({ hasText: "Edit" });
  await expect(failed.locator(".result.err")).toHaveText("exit 1");
  await expect(edit).toContainText("+14");
  await expect(edit).toContainText("−2");
  await expect(page.locator(".panel-spend")).toContainText(SPEND);
}

/**
 * Open agent-3's calls by a click on their group's head, as the mockup shows them: they've
 * finished, so they start folded.
 */
async function openAgentCalls(page: Page): Promise<void> {
  const head = page.locator(".tools-head").filter({ hasText: "5 tool calls" });
  await head.click();
  await expect(head).toHaveAttribute("aria-expanded", "true");
}

/** Check the inspector's diff numbers the edit as the mockup does: lines 23 removed and added. */
async function expectMockupNumbers(inspector: Locator): Promise<void> {
  const numberOf = (kind: string) => inspector.locator(`.ln.${kind} .n`).first();
  await expect(numberOf("d")).toHaveText("23");
  await expect(numberOf("a")).toHaveText("23");
}

/**
 * Press `key` until `target` is shown with `attribute` set to `value`, at most `MOST_MOVES` times;
 * a target not yet shown, such as a call in a folded group the highlight will open, is moved on
 * towards rather than waited for.
 */
async function moveOnto(
  page: Page,
  key: string,
  target: Locator,
  attribute: string,
  value: string,
): Promise<void> {
  for (let moves = 0; moves < MOST_MOVES; moves += 1) {
    if ((await target.count()) > 0 && (await target.getAttribute(attribute)) === value) {
      return;
    }
    await page.keyboard.press(key);
  }
  await expect(target).toHaveAttribute(attribute, value);
}

/** The counts `batch.html` gives `bug-sweep`'s repositories, by the label of each card. */
const MOCKUP_COUNTS: readonly (readonly [string, string])[] = [
  ["Done", "37 / 100"],
  ["Running", "4"],
  ["Waiting", "55"],
  ["Stuck", "2"],
  ["Failed", "2"],
];

/** Check that each card in `batch`'s count row gives the mockup's count. */
async function expectMockupCounts(batch: Locator): Promise<void> {
  for (const [label, count] of MOCKUP_COUNTS) {
    const card = batch.locator("li.batch-count").filter({ hasText: label });
    await expect(card.locator(".count-value")).toHaveText(count);
  }
}

/** The panel head's tab whose name starts `name`. */
function panelTab(page: Page, name: string): Locator {
  return page
    .getByRole("tablist", { name: "Panel" })
    .getByRole("tab", { name: new RegExp(`^${name}`) });
}

/**
 * Whether the row of the task `id` lies whole inside the task list's view, to within the pixel the
 * list rounds its height to.
 */
async function isRowInView(page: Page, id: string): Promise<boolean> {
  return page.evaluate((task) => {
    const body = document.querySelector(".task-list .card-body");
    const row = body?.querySelector(`li[data-task="${task}"]`);
    if (body === null || body === undefined || row === null || row === undefined) {
      return false;
    }
    const view = body.getBoundingClientRect();
    const box = row.getBoundingClientRect();
    return view.top - 1 < box.top && box.bottom < view.bottom + 1;
  }, id);
}

/**
 * Flow's drawing area, opened on the Flow scene in `theme` by `alt+v` and the key of its tab
 * `tab`, which is checked to show, the task list checked to follow #14 once `FOLLOW_AGAIN` has
 * had it follow again with its rows laid out, so each run scrolls it alike.
 */
async function openFlow(page: Page, theme: Theme, tab: string, key: string): Promise<Locator> {
  const plane = await openScene(page, theme, FLOW_SCENE);
  plane.push(FOLLOW_AGAIN);
  await expect.poll(() => isRowInView(page, "14")).toBe(true);
  const flow = page.getByRole("region", { name: "Flow" });
  await page.keyboard.press("Alt+v");
  await expect(flow).toBeVisible();
  await page.keyboard.press(key);
  await expect(page.getByRole("tab", { name: tab })).toHaveAttribute("aria-selected", "true");
  return flow;
}

/**
 * Flow's 3D scene of the tab `tab`, opened as `openFlow` opens it in the dark theme, with 3D the
 * stored choice and reduced motion asked for, so the camera holds still; checked to have rendered
 * its first frame.
 */
async function openFlow3d(page: Page, tab: string, key: string): Promise<Locator> {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.addInitScript((storageKey) => localStorage.setItem(storageKey, "3d"), FLOW_3D_KEY);
  const flow = await openFlow(page, "dark", tab, key);
  const scene = flow.getByRole("figure", { name: `${tab} in 3D` });
  await expect(scene.locator("canvas")).toBeVisible();
  await expect(scene).toHaveAttribute("data-drawn", "true");
  return scene;
}

/** The boxes on the page of the elements `labels` finds, each its edges in pixels. */
async function measureBoxes(labels: Locator) {
  return labels.evaluateAll((elements) =>
    elements.map((element) => {
      const box = element.getBoundingClientRect();
      return {
        text: element.textContent ?? "",
        left: box.left,
        top: box.top,
        right: box.right,
        bottom: box.bottom,
      };
    }),
  );
}

/**
 * Check that every label `labels` finds in the 3D `scene`, at least `least` of them, lies whole
 * inside its drawing area, the camera having framed the whole scene.
 */
async function expectInside(scene: Locator, labels: Locator, least = 1): Promise<void> {
  const area = await scene.boundingBox();
  const boxes = await measureBoxes(labels);
  expect(area).not.toBeNull();
  expect(boxes.length).toBeGreaterThanOrEqual(least);
  const { x, y, width, height } = area ?? { x: 0, y: 0, width: 0, height: 0 };
  for (const box of boxes) {
    expect(box.left, `${box.text} past the left edge`).toBeGreaterThanOrEqual(x);
    expect(box.top, `${box.text} past the top edge`).toBeGreaterThanOrEqual(y);
    expect(box.right, `${box.text} past the right edge`).toBeLessThanOrEqual(x + width);
    expect(box.bottom, `${box.text} past the bottom edge`).toBeLessThanOrEqual(y + height);
  }
}

/** The least share of the drawing's width or height the 3D scene's task labels span together. */
const LEAST_SPAN = 0.6;

/**
 * Check that the task labels of the 3D `scene`, those `labels` finds, span together at least
 * `LEAST_SPAN` of its drawing area's width or height, the camera having fitted the scene to fill
 * it.
 */
async function expectSpread(scene: Locator, labels: Locator): Promise<void> {
  const area = (await scene.boundingBox()) ?? { x: 0, y: 0, width: 1, height: 1 };
  const boxes = await measureBoxes(labels);
  const width =
    Math.max(...boxes.map((box) => box.right)) - Math.min(...boxes.map((box) => box.left));
  const height =
    Math.max(...boxes.map((box) => box.bottom)) - Math.min(...boxes.map((box) => box.top));
  expect(
    Math.max(width / area.width, height / area.height),
    "the task labels' span of the drawing",
  ).toBeGreaterThanOrEqual(LEAST_SPAN);
}

/**
 * Check that the task labels of the 3D `scene`, those `labels` finds, lie inside its drawing area
 * and span together at least `LEAST_SPAN` of it.
 */
async function expectFilled(scene: Locator, labels = scene.locator("[data-task]")): Promise<void> {
  await expectInside(scene, labels);
  await expectSpread(scene, labels);
}

/**
 * Check the panel head shows its tabs, `Work N`, `Reviews N` and `Checks` with no count, and after
 * them only the spend, whole, and Run.
 */
async function expectPanelHead(page: Page): Promise<void> {
  const head = page.locator(".panel-head");
  const tabs = head.getByRole("tab");
  await expect(tabs).toHaveText([/^Work \d+$/, /^Reviews \d+$/, "Checks"]);
  const after = await head.locator(":scope > :not([role=tablist])").evaluateAll((elements) =>
    elements.map((element) => ({
      text: (element.textContent ?? "").trim(),
      cut: element.scrollWidth > element.clientWidth,
    })),
  );
  expect(after).toEqual([
    { text: SPEND, cut: false },
    { text: "Run", cut: false },
  ]);
}

/**
 * Save the page as the capture `name`, once `shown` is visible, its animations stopped, so each
 * run saves the same image.
 */
async function capture(page: Page, name: string, shown: Locator): Promise<void> {
  await expect(shown).toBeVisible();
  await page.screenshot({ path: `${OUT}/${name}.png`, animations: "disabled" });
}

/**
 * Check that every tool-call group in the conversation lies inside the task card's column,
 * indented from its left edge, at whatever width the centre has.
 */
async function expectToolsInColumn(page: Page): Promise<void> {
  const card = await page.locator(".task-card").boundingBox();
  const groups = page.locator(".timeline > .tools");
  await expect(groups.first()).toBeVisible();
  expect(card).not.toBeNull();
  const column = card ?? { x: 0, width: 0 };
  for (const group of await groups.all()) {
    const box = (await group.boundingBox()) ?? { x: 0, width: Number.POSITIVE_INFINITY };
    expect(box.x, "a tool-call group's left edge").toBeGreaterThan(column.x);
    expect(box.x + box.width, "a tool-call group's right edge").toBeLessThanOrEqual(
      column.x + column.width,
    );
  }
}

test("01 the session in the light theme", async ({ page }) => {
  await openScene(page, "light");
  await openAgentCalls(page);
  await expectMockupSession(page);
  await expectPanelHead(page);
  await expect(page.locator(".task-card")).toBeInViewport();
  await expectToolsInColumn(page);
  await capture(
    page,
    "01-session-light",
    page.getByRole("heading", { name: "Conversation — auth rework" }),
  );
});

test("02 the session in the dark theme", async ({ page }) => {
  await openScene(page, "dark");
  await openAgentCalls(page);
  await expectMockupSession(page);
  await expect(page.locator(".task-card")).toBeInViewport();
  await capture(
    page,
    "02-session-dark",
    page.getByRole("heading", { name: "Conversation — auth rework" }),
  );
});

test("03 the inspector on agent-3's edit, in the dark theme", async ({ page }) => {
  await openScene(page, "dark");
  const edit = page.getByRole("option").filter({ hasText: "Edit src/auth/routes.py" });

  await page.keyboard.press("Enter");
  await moveOnto(page, "k", edit, "aria-selected", "true");
  await page.keyboard.press("Enter");
  const inspector = page.getByRole("region", { name: /^Detail · Edit src\/auth\/routes\.py/ });
  await expectMockupNumbers(inspector);
  await capture(page, "03-inspector-dark", inspector);
});

test("04 the task editor on draft 11, in the light theme", async ({ page }) => {
  await openScene(page, "light");
  const list = page.getByRole("region", { name: /^Task list/ });
  const draft = list.getByRole("listitem").filter({ hasText: "Document the limit" });

  await page.keyboard.press("l");
  await page.keyboard.press("Enter");
  await moveOnto(page, "j", draft, "aria-current", "true");
  await page.keyboard.press("Enter");
  await capture(page, "04-task-editor-light", page.getByRole("dialog", { name: "Edit task" }));
});

test("05 the shortcut sheet, in the dark theme", async ({ page }) => {
  await openScene(page, "dark");

  await page.keyboard.press("?");
  await capture(
    page,
    "05-shortcuts-dark",
    page.getByRole("dialog", { name: "Keyboard shortcuts" }),
  );
});

test("06 the batch bug-sweep, in the light theme", async ({ page }) => {
  const plane = await openScene(page, "light");
  const picker = page.getByRole("dialog", { name: "Workspaces" });
  const row = picker.locator("button.row").filter({ hasText: /^Batch bug-sweep/ });

  await page.keyboard.press("Alt+w");
  await expect(picker).toBeVisible();
  await moveOnto(page, "j", row, "aria-current", "true");
  await page.keyboard.press("Enter");
  const batch = page.getByRole("dialog", { name: "Batch" });
  await expectMockupCounts(batch);
  plane.push(NIGHTLY_FINISHED, { workspace: null, session: null });
  await expect(
    page.getByRole("button", { name: /^Batch nightly-docs finished: 12 done/ }),
  ).toBeVisible();
  await capture(page, "06-batch-light", batch);
});

test("07 the Work tab, in the light theme", async ({ page }) => {
  await openScene(page, "light", WORK_SCENE);
  const list = page.getByRole("region", { name: /^Task list/ });

  await panelTab(page, "Work").click();
  await expect(page.getByRole("region", { name: "Pipeline" })).toBeVisible();
  const strip = list.locator('[data-task="7"] .review-strip');
  await expect(strip).toContainText("3 findings");
  await expect(strip).toContainText("→ fixes #14, #15");
  await expect(list.getByText(/^(Review|Super review)\b/)).toHaveCount(0);
  await capture(page, "07-alt-a-work-list-light", list);
});

test("08 the Reviews tab, in the dark theme", async ({ page }) => {
  await openScene(page, "dark", WORK_SCENE);
  const list = page.getByRole("region", { name: /^Task list/ });

  await panelTab(page, "Reviews").click();
  const reviewOf7 = list.getByRole("group", { name: "Review of #7" });
  const f1 = reviewOf7.locator(".finding").filter({ hasText: "F1" });
  await expect(f1).toContainText("filed as #14");
  await capture(page, "08-alt-a-reviews-tab-dark", list);
});

test("11 Flow's Orbital tab, in the dark theme", async ({ page }) => {
  const flow = await openFlow(page, "dark", "Orbital", "1");

  await expect(flow.locator(".orbital-core-label")).toHaveText("Plan");
  const spoke = flow.locator('.orbital-spoke[data-task="7"] .orbital-label');
  await expect(spoke).toHaveText(/^#7 /);
  await expect(flow.locator(".orbital-spoke .orbital-label")).toContainText(["3 landed earlier"]);
  await capture(page, "11-flow-orbital-dark", flow.getByRole("img", { name: "Orbital" }));
});

test("12 Flow's Metro tab, in the light theme", async ({ page }) => {
  const flow = await openFlow(page, "light", "Metro", "2");
  const line = (id: string) => flow.locator(`.metro-line[data-task="${id}"]`);

  await expect(line("7").locator(".metro-label")).toHaveText(/^#7 /);
  await expect(line("7").locator(".metro-reached.passed")).toHaveCount(1);
  await expect(line("14").locator(".metro-note.branch")).toHaveText("fix F1");
  await expect(line("15").locator(".metro-note.branch")).toHaveText("fix F2");
  await expect(flow.locator(".metro-stub")).toContainText("3 landed earlier");
  await capture(page, "12-flow-metro-light", flow.getByRole("img", { name: "Metro" }));
});

test("14 Flow's Trace tab, in the light theme", async ({ page }) => {
  const flow = await openFlow(page, "light", "Trace", "3");

  await expect(flow.getByRole("region", { name: "Why merges are held" })).toContainText(
    "Merges are held by stress: stress failed. Waiting to merge: #8.",
  );
  await expect(flow.locator('.trace-label[data-task="7"]').first()).toBeVisible();
  await expect(flow.locator('.trace-label[data-task="6"]').first()).toBeVisible();
  await expect(flow.locator(".trace-history-row")).toHaveText("3 landed earlier");
  await capture(page, "14-flow-trace-light", flow.getByRole("img", { name: "Trace" }));
});

test("15 Flow's Trace tab in Session, in the light theme", async ({ page }) => {
  await page.addInitScript(
    (storageKey) => localStorage.setItem(storageKey, "session"),
    FLOW_WINDOW_KEY,
  );
  const flow = await openFlow(page, "light", "Trace", "3");

  await expect(page.getByRole("button", { name: "Session", exact: true })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(flow.locator(".trace-history-row")).toHaveCount(0);
  for (const id of ["1", "2", "3"]) {
    await expect(flow.locator(`.trace-label[data-task="${id}"]`).first()).toBeVisible();
  }
  await capture(page, "15-flow-trace-session-light", flow.getByRole("img", { name: "Trace" }));
});

test("18 Flow's Orbital in 3D, its orrery, in the dark theme", async ({ page }) => {
  const scene = await openFlow3d(page, "Orbital", "1");
  const labels = scene.locator("[data-task]");

  await expect(scene.locator(".l3.core")).toHaveText(/^Plan/);
  await expect(scene.locator('[data-task="7"]')).toHaveText(/^#7/);
  await capture(page, "18-3d-1-orrery", scene);
  await expectInside(scene, labels);
  await expectSpread(scene, labels);
});

test("19 Flow's Metro in 3D, its tunnel, in the dark theme", async ({ page }) => {
  const scene = await openFlow3d(page, "Metro", "2");

  await expect(scene.locator('[data-task="7"]').first()).toHaveText(/^#7/);
  await expectFilled(scene);
  await capture(page, "19-3d-2-tunnel", scene);
});

test("21 Flow's Trace in 3D, its skyline, in the dark theme", async ({ page }) => {
  const scene = await openFlow3d(page, "Trace", "3");

  await expect(scene.locator('[data-task="7"]').first()).toHaveText(/^#7/);
  await expectFilled(scene, scene.locator("[data-task], .l3.row"));
  await expectInside(scene, scene.locator(".l3.tick"), 2);
  await expectInside(scene, scene.locator(".l3.row"));
  await capture(page, "21-3d-4-skyline", scene);
});

test("23 the session with the nav collapsed to its rail, in the dark theme", async ({ page }) => {
  await openScene(page, "dark");

  await page.keyboard.press("Alt+b");
  await expect(page.locator(".app")).toHaveAttribute("data-nav-mode", "rail");
  await expectToolsInColumn(page);
  await capture(
    page,
    "23-nav-rail-dark",
    page.getByRole("heading", { name: "Conversation — auth rework" }),
  );
});
