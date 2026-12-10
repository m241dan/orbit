/** The page's columns: their widths at 1440×900 in both themes, the drawers below 1100px and 760px, the theme following the system's, the top bar's fit and the nav's spinner track in both themes. */

import { expect, type Locator, type Page, test } from "@playwright/test";
import type { Usage } from "../src/protocol";
import type { Served } from "./support/controlPlane";
import { openApp, servedWith, viewServed, viewSession } from "./support/journey";

/** The box `locator` takes on the page, failing if it takes none. */
async function boxOf(
  locator: Locator,
): Promise<{ x: number; y: number; width: number; height: number }> {
  const box = await locator.boundingBox();
  if (box === null) {
    throw new Error("The element takes no box on the page.");
  }
  return box;
}

/** The nav, the centre and the sidebar of `page`. */
function columnsOf(page: Page): { nav: Locator; main: Locator; sidebar: Locator } {
  return {
    nav: page.getByRole("navigation", { name: "Workspaces and sessions" }),
    main: page.getByRole("main"),
    sidebar: page.getByRole("complementary", { name: "Sidebar" }),
  };
}

/** The theme `page` shows. */
function themeOf(page: Page): Promise<string | null> {
  return page.evaluate(() => document.documentElement.getAttribute("data-theme"));
}

for (const colorScheme of ["light", "dark"] as const) {
  test(`at 1440×900 in the ${colorScheme} theme, the conversation sits between the nav and the sidebar`, {
    tag: ["@key:enter"],
  }, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.emulateMedia({ colorScheme });
    await viewSession(page);
    const { nav, main, sidebar } = columnsOf(page);

    expect(await themeOf(page)).toBe(colorScheme);
    const navBox = await boxOf(nav);
    const mainBox = await boxOf(main);
    const sidebarBox = await boxOf(sidebar);
    expect(navBox.x).toBeCloseTo(0, 0);
    expect(navBox.width).toBeCloseTo(264, 0);
    expect(sidebarBox.width).toBeCloseTo(360, 0);
    expect(sidebarBox.x + sidebarBox.width).toBeCloseTo(1440, 0);
    expect(mainBox.x).toBeCloseTo(navBox.x + navBox.width, 0);
    expect(mainBox.x + mainBox.width).toBeCloseTo(sidebarBox.x, 0);
  });
}

/** The weight `locator`'s text is drawn at, as computed. */
function weightOf(locator: Locator): Promise<number> {
  return locator.evaluate((element) => Number(getComputedStyle(element).fontWeight));
}

/** The faces `locator`'s text may be drawn in that come before `system-ui`, as computed. */
async function facesBeforeSystemUiOf(locator: Locator): Promise<string[]> {
  const families = await locator.evaluate((element) =>
    getComputedStyle(element)
      .fontFamily.split(",")
      .map((family) => family.trim().replace(/^["']|["']$/g, "")),
  );
  const systemUi = families.indexOf("system-ui");
  return systemUi === -1 ? families : families.slice(0, systemUi);
}

test("at 1440×900 the headings and the tab selected are drawn bold, as orbit.css weighs them", {
  tag: ["@key:enter"],
}, async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await viewSession(page);
  const heading = page.locator("header.topbar").getByRole("heading", { level: 1 });
  const brand = page.locator(".nav-brand");

  expect(await weightOf(heading)).toBeGreaterThanOrEqual(600);
  expect(await weightOf(brand)).toBeGreaterThanOrEqual(600);
  // system-ui can be a face with no bold on Linux, so a face with real bold weights comes first.
  expect(await facesBeforeSystemUiOf(heading)).toContain("Liberation Sans");
  expect(await facesBeforeSystemUiOf(brand)).toContain("Liberation Sans");
  const strip = page.getByRole("tablist", { name: "Tabs" });
  expect(await weightOf(strip.getByRole("tab", { selected: true }))).toBeGreaterThanOrEqual(550);
});

test("at 1440×900 the conversation draws no title, and its tab strip sits right under the top bar", {
  tag: ["@key:enter"],
}, async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await viewSession(page);
  const conversation = page.getByRole("region", { name: "Conversation — auth rework" });

  await expect(conversation).toBeVisible();
  const title = conversation.getByRole("heading", { name: "Conversation — auth rework" });
  expect((await boxOf(title)).height).toBeLessThanOrEqual(1);
  const bar = await boxOf(page.locator("header.topbar"));
  const strip = await boxOf(conversation.getByRole("tablist"));
  expect(Math.abs(strip.y - (bar.y + bar.height))).toBeLessThanOrEqual(2);
});

test("at 1000px wide the sidebar is hidden until ctrl+b, then overlays the conversation", {
  tag: ["@key:enter", "@key:ctrl+b"],
}, async ({ page }) => {
  await page.setViewportSize({ width: 1000, height: 800 });
  await viewSession(page);
  const { nav, main, sidebar } = columnsOf(page);
  await expect(sidebar).toBeHidden();
  const mainBox = await boxOf(main);
  expect(mainBox.x).toBeCloseTo((await boxOf(nav)).width, 0);
  expect(mainBox.x + mainBox.width).toBeCloseTo(1000, 0);

  await page.keyboard.press("Control+b");

  await expect(sidebar).toBeVisible();
  const sidebarBox = await boxOf(sidebar);
  expect(sidebarBox.width).toBeCloseTo(360, 0);
  expect(sidebarBox.x + sidebarBox.width).toBeCloseTo(1000, 0);
  const overlaid = await boxOf(main);
  expect(overlaid.x + overlaid.width).toBeCloseTo(1000, 0);
  expect(sidebarBox.x).toBeLessThan(overlaid.x + overlaid.width);
});

test("at 700px wide the nav is hidden until its menu button opens it, and a click beside closes it", {
  tag: ["@key:enter"],
}, async ({ page }) => {
  await page.setViewportSize({ width: 700, height: 800 });
  await viewSession(page);
  const { nav, main } = columnsOf(page);
  await expect(nav).toBeHidden();
  expect((await boxOf(main)).width).toBeCloseTo(700, 0);

  await page.getByRole("button", { name: "Menu" }).click();

  await expect(nav).toBeVisible();
  const navBox = await boxOf(nav);
  expect(navBox.x).toBeCloseTo(0, 0);
  expect(navBox.width).toBeCloseTo(264, 0);
  await page.mouse.click(600, 400);
  await expect(nav).toBeHidden();
});

test("the theme follows the system's until Theme picks one, kept across a reload", {
  tag: ["@key:enter"],
}, async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await viewSession(page);
  await expect.poll(() => themeOf(page)).toBe("dark");

  await page.emulateMedia({ colorScheme: "light" });
  await expect.poll(() => themeOf(page)).toBe("light");
  await page.emulateMedia({ colorScheme: "dark" });
  await expect.poll(() => themeOf(page)).toBe("dark");

  const theme = columnsOf(page).nav.getByRole("button", { name: /^Theme/ });
  await theme.click();
  await expect(theme).toHaveText("ThemeLight");
  expect(await themeOf(page)).toBe("light");

  await page.reload();
  await expect.poll(() => themeOf(page)).toBe("light");
});

/** Whether `locator`'s content is cut: wider than the box it's drawn in. */
function isCut(locator: Locator): Promise<boolean> {
  return locator.evaluate((element) => element.scrollWidth > element.clientWidth);
}

test("at 1440×900 the panel head fits its tabs, Checks with no count, spend and Run, and the merge-hold pill shows in full", {
  tag: ["@key:enter"],
}, async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const served = servedWith();
  const plane = await viewServed(page, {
    ...served,
    snapshots: {
      s1: {
        session: {
          id: "s1",
          name: "auth rework",
          active: true,
          usage: { input_tokens: 1_200_000, cost_usd: 0.84 },
        },
      },
    },
  });
  const tasks = Array.from({ length: 7 }, (_, index) => ({
    id: String(index + 1),
    task: { prompt: `Task ${index + 1}` },
  }));
  plane.push({ type: "tasks_changed", tasks });
  plane.push({
    type: "session_state_changed",
    session: "s1",
    active: true,
    state: "running",
    viewers: 1,
    merge_holds: [{ set: "stress", commit: "1a2b3c4d5e", reason: "Stress tests failed" }],
  });
  const sidebar = columnsOf(page).sidebar;
  const head = sidebar.locator(".panel-head");
  const tabs = head.getByRole("tab");
  const pill = page.locator("header.topbar .pill.warn");

  await expect(tabs.first()).toHaveText("Work 7");
  await expect(tabs).toHaveText([/^Work \d+$/, /^Reviews \d+$/, "Checks"]);
  await expect(tabs.last().locator(".count")).toHaveCount(0);
  await expect(pill).toHaveText("Merges held: stress failed");
  await expect(head.locator(".panel-spend")).toHaveText("1.2M tok · $0.84");
  const sidebarBox = await boxOf(sidebar);
  const boxes = await Promise.all((await tabs.all()).map(boxOf));
  expect(boxes).toHaveLength(3);
  for (const box of boxes) {
    expect(box.y).toBeCloseTo((boxes[0] as { y: number }).y, 0);
    expect(box.x).toBeGreaterThanOrEqual(sidebarBox.x);
    expect(box.x + box.width).toBeLessThanOrEqual(sidebarBox.x + sidebarBox.width);
  }
  expect(await isCut(pill)).toBe(false);
  expect(await isCut(head)).toBe(false);
  const headBox = await boxOf(head);
  for (const part of await head.locator(":scope > *").all()) {
    const box = await boxOf(part);
    expect(box.x).toBeGreaterThanOrEqual(headBox.x);
    expect(box.x + box.width).toBeLessThanOrEqual(headBox.x + headBox.width + 0.5);
  }
  await expect(page.getByText(/session \$0\.84/)).toHaveCount(0);
});

/** Whether `locator`'s content is cut with an ellipsis: wider than its box, clipped there, its end drawn as `…`. */
function isCutWithEllipsis(locator: Locator): Promise<boolean> {
  return locator.evaluate((element) => {
    const style = getComputedStyle(element);
    return (
      element.scrollWidth > element.clientWidth &&
      style.overflowX === "hidden" &&
      style.textOverflow === "ellipsis"
    );
  });
}

/** What the head can show spent at most: tokens, dollars and credits, all of them large. */
const spentMost = { input_tokens: 1_500_000, cost_usd: 123.45, credits: 67.89 };

/** `servedWith()`, its active session `s1` called `name` and having spent `usage`. */
function servedNamed(name: string, usage: Usage): Served {
  const served = servedWith();
  const [orbit, ...others] = served.workspaces;
  if (orbit === undefined) {
    throw new Error("No workspace served.");
  }
  const session = { id: "s1", name, active: true };
  return {
    ...served,
    workspaces: [{ ...orbit, sessions: [session] }, ...others],
    snapshots: { s1: { session: { ...session, usage } } },
  };
}

test("at 1440×900 a long session name and the most spend are cut, the pill, tabs and Run still in full", {
  tag: ["@key:enter"],
}, async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const name = `auth rework ${"and the token refresh path ".repeat(8)}`.trim();
  const spent = "1.5M tok · $123.45 · 67.89 credits";
  const plane = await openApp(page, servedNamed(name, spentMost));
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog", { name: "Sessions" })).toBeVisible();
  await page.keyboard.press("Enter");
  const heading = page.locator("header.topbar h1");
  await expect(heading).toHaveText(name);
  plane.push({
    type: "session_state_changed",
    session: "s1",
    active: true,
    state: "running",
    viewers: 1,
    merge_holds: [{ set: "stress", commit: "1a2b3c4d5e", reason: "Stress tests failed" }],
  });
  const sidebar = columnsOf(page).sidebar;
  const head = sidebar.locator(".panel-head");
  const tabs = head.getByRole("tab");
  const spend = head.locator(".panel-spend");
  const pill = page.locator("header.topbar .pill.warn");

  await expect(pill).toHaveText("Merges held: stress failed");
  await expect(spend).toHaveText(spent);
  expect(await isCut(pill)).toBe(false);
  expect(await isCutWithEllipsis(heading)).toBe(true);
  expect(await isCutWithEllipsis(spend)).toBe(true);
  await expect(spend).toHaveAttribute("title", spent);
  const sidebarBox = await boxOf(sidebar);
  const boxes = await Promise.all((await tabs.all()).map(boxOf));
  expect(boxes).toHaveLength(3);
  for (const box of boxes) {
    expect(box.y).toBeCloseTo((boxes[0] as { y: number }).y, 0);
    expect(box.x).toBeGreaterThanOrEqual(sidebarBox.x);
    expect(box.x + box.width).toBeLessThanOrEqual(sidebarBox.x + sidebarBox.width);
  }
  const headBox = await boxOf(head);
  for (const part of await head.locator(":scope > *").all()) {
    const box = await boxOf(part);
    expect(box.x).toBeGreaterThanOrEqual(headBox.x);
    expect(box.x + box.width).toBeLessThanOrEqual(headBox.x + headBox.width + 0.5);
  }
});

test("at 1440×900 the session name gives way to both pills and the labelled Stop run and Triggers", {
  tag: ["@key:enter"],
}, async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const triggers = [
    { name: "super-review", label: "Super review", manual: true, roles: [], tab: null },
  ];
  const plane = await viewServed(page, { ...servedWith(), triggers });
  plane.push({ type: "agent_started", agent_id: "agent-1", role: "coder", task_id: "7" });
  plane.push({ type: "agent_started", agent_id: "agent-2", role: "reviewer", task_id: "8" });
  plane.push({
    type: "session_state_changed",
    session: "s1",
    active: true,
    state: "running",
    viewers: 1,
    merge_holds: [{ set: "stress", commit: "1a2b3c4d5e", reason: "Stress tests failed" }],
  });
  const bar = page.locator("header.topbar");
  const heading = bar.locator("h1");

  await expect(bar.getByRole("status", { name: "Run in progress · 2 agents" })).toHaveText(
    "2 agents",
  );
  await expect(bar.getByRole("button", { name: "Triggers" })).toHaveText("Triggers");
  await expect(bar.getByRole("button", { name: /^Stop run/ })).toHaveText("Stop run");
  await expect(bar.locator(".pill.warn")).toHaveText("Merges held: stress failed");
  await expectFittedBar(bar);
  await expect(bar.getByRole("button", { name: /^Stop run/ }).locator("kbd")).toHaveCount(0);
  await bar.getByRole("button", { name: "Flow" }).click();
  await expect(page.getByRole("region", { name: "Flow" })).toBeVisible();
  await expectFittedBar(bar);
  await expect(heading).toHaveText("auth rework");
});

/**
 * Checks the top `bar`, 816px wide, shows the view switch's labels and cuts the session's name with
 * an ellipsis, every part of it and every button of its toolbar within it.
 */
async function expectFittedBar(bar: Locator): Promise<void> {
  const heading = bar.locator("h1");
  const toolbar = bar.getByRole("toolbar", { name: "Actions" });
  await expect(bar.getByRole("group", { name: "View" }).getByRole("button")).toHaveText([
    "Conversation",
    "Flow",
  ]);
  await expect(heading).toHaveText("auth rework");
  expect(await isCutWithEllipsis(heading)).toBe(true);
  const barBox = await boxOf(bar);
  expect(barBox.width).toBeCloseTo(816, 0);
  const parts = [
    ...(await bar.locator(":scope > *").all()),
    ...(await toolbar.getByRole("button").all()),
  ];
  for (const part of parts) {
    const box = await boxOf(part);
    expect(box.x).toBeGreaterThanOrEqual(barBox.x);
    expect(box.x + box.width).toBeLessThanOrEqual(barBox.x + barBox.width + 0.5);
  }
}

/** The colour `var(--border-strong)` resolves to within `locator`, through a probe element's border. */
function strongBorderWithin(locator: Locator): Promise<string> {
  return locator.evaluate((element) => {
    const probe = document.createElement("span");
    probe.style.border = "1px solid var(--border-strong)";
    element.append(probe);
    const colour = getComputedStyle(probe).borderLeftColor;
    probe.remove();
    return colour;
  });
}

for (const colorScheme of ["light", "dark"] as const) {
  test(`in the ${colorScheme} theme a workspace's activity spinner draws its track in the strong border, apart from the nav`, {
    tag: ["@key:enter"],
  }, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.emulateMedia({ colorScheme });
    const agents = [
      { agent_id: "a1", role: "coder", session: "s2", task_id: "1", workspace: "w2" },
    ];
    await viewServed(page, { ...servedWith(), agents });
    const nav = columnsOf(page).nav;
    const spinner = nav.getByRole("img", { name: "Agents running" });

    await expect(spinner).toBeVisible();
    const track = await spinner.evaluate((element) => getComputedStyle(element).borderLeftColor);
    const ground = await nav.evaluate((element) => getComputedStyle(element).backgroundColor);
    expect(track).toBe(await strongBorderWithin(nav));
    expect(track).not.toBe(ground);
  });
}
