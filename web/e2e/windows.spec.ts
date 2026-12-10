/** The app's window keys, and the browser's own keys it leaves alone. */

import { expect, type Page, test } from "@playwright/test";
import { viewSession } from "./support/journey";

/** A key the page saw pressed, and whether the app took it from the browser. */
interface Pressed {
  readonly key: string;
  readonly ctrl: boolean;
  readonly taken: boolean;
}

declare global {
  interface Window {
    /** Each key the page saw pressed since the journey started watching. */
    pressed: Pressed[];
  }
}

test("alt+w and ctrl+p reopen the pickers, and ctrl+w, ctrl+t and ctrl+c are left to the browser", {
  tag: ["@key:enter", "@key:alt+w", "@key:esc", "@key:ctrl+p", "@key:ctrl+c"],
}, async ({ page }) => {
  await viewSession(page);

  await page.keyboard.press("Alt+w");
  const workspaces = page.getByRole("dialog", { name: "Workspaces" });
  await expect(workspaces).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(workspaces).toBeHidden();
  await page.keyboard.press("Control+p");
  const sessions = page.getByRole("dialog", { name: "Sessions" });
  await expect(sessions.getByRole("button").first()).toHaveText(/^● auth rework/);
  await page.keyboard.press("Escape");
  await expect(sessions).toBeHidden();

  await page.evaluate(() => {
    window.pressed = [];
    window.addEventListener("keydown", (event) =>
      window.pressed.push({ key: event.key, ctrl: event.ctrlKey, taken: event.defaultPrevented }),
    );
  });
  const heldWithCtrl = async () =>
    (await page.evaluate(() => window.pressed)).filter(
      (pressed) => pressed.ctrl && pressed.key !== "Control",
    );
  await page.keyboard.press("Control+w");
  await page.keyboard.press("Control+t");
  await page.keyboard.press("Control+c");

  await expect.poll(heldWithCtrl).toEqual([
    { key: "w", ctrl: true, taken: false },
    { key: "t", ctrl: true, taken: false },
    { key: "c", ctrl: true, taken: false },
  ]);
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Conversation — auth rework" })).toBeVisible();
});

test("from the prompt l selects the verification steps, j the agents pane, k goes back, h the prompt", {
  tag: ["@key:enter", "@key:j", "@key:l", "@key:k", "@key:h"],
}, async ({ page }) => {
  await viewSession(page);
  const prompt = page.locator(".composer");
  const steps = page.getByRole("region", { name: "Verification steps" });
  const agents = page.getByRole("region", { name: "Agents" });

  await page.keyboard.press("j");
  await expect(prompt).toHaveClass(/selected/);
  await page.keyboard.press("l");
  await expect(steps).toHaveClass(/selected/);
  await expect(prompt).not.toHaveClass(/selected/);
  await page.keyboard.press("j");
  await expect(agents).toHaveClass(/selected/);
  await expect(steps).not.toHaveClass(/selected/);
  await page.keyboard.press("k");
  await expect(steps).toHaveClass(/selected/);
  await expect(agents).not.toHaveClass(/selected/);
  await page.keyboard.press("h");
  await expect(prompt).toHaveClass(/selected/);
  await expect(steps).not.toHaveClass(/selected/);
});

/** The colour the page's `--accent` resolves to. */
async function readAccent(page: Page): Promise<string> {
  return page.evaluate(() => {
    const probe = document.createElement("span");
    probe.style.color = "var(--accent)";
    document.body.append(probe);
    const color = getComputedStyle(probe).color;
    probe.remove();
    return color;
  });
}

test("a window selected draws no ring round it, and the verification steps' head turns the accent colour", {
  tag: ["@key:enter", "@key:l", "@key:j"],
}, async ({ page }) => {
  await viewSession(page);
  const conversation = page.getByRole("region", { name: "Conversation — auth rework" });
  const tasks = page.getByRole("region", { name: /^Task list/ });
  const steps = page.getByRole("region", { name: "Verification steps" });
  const agents = page.getByRole("region", { name: "Agents" });
  const accent = await readAccent(page);

  await expect(conversation).toHaveClass(/selected/);
  await expect(conversation).toHaveCSS("box-shadow", "none");
  const unselected = await agents.evaluate((element) => getComputedStyle(element).borderColor);
  await page.keyboard.press("l");
  await expect(tasks).toHaveClass(/selected/);
  await expect(tasks).toHaveCSS("border-color", unselected);
  await page.keyboard.press("j");
  await expect(steps).toHaveClass(/selected/);
  await expect(steps.locator(".card-head")).toHaveCSS("color", accent);
});

test("the task list and agents pane turn their head the accent colour while selected, keep it while active, and add no ring", {
  tag: ["@key:enter", "@key:l", "@key:j", "@key:esc"],
}, async ({ page }) => {
  await viewSession(page);
  const tasks = page.getByRole("region", { name: /^Task list/ });
  const agents = page.getByRole("region", { name: "Agents" });
  const accent = await readAccent(page);
  // A card keeps the design system's resting shadow, selected or not; a ring would change it.
  const resting = await agents.evaluate((element) => getComputedStyle(element).boxShadow);

  await expect(tasks.locator(".card-head")).not.toHaveCSS("color", accent);
  await expect(agents.locator(".card-head")).not.toHaveCSS("color", accent);
  await page.keyboard.press("l");
  await expect(tasks).toHaveClass(/selected/);
  await expect(tasks.locator(".card-head")).toHaveCSS("color", accent);
  await expect(agents.locator(".card-head")).not.toHaveCSS("color", accent);
  await page.keyboard.press("Enter");
  await expect(tasks).toHaveClass(/active/);
  await expect(tasks.locator(".card-head")).toHaveCSS("color", accent);
  await expect(tasks).toHaveCSS("box-shadow", resting);
  await page.keyboard.press("Escape");
  await page.keyboard.press("j");
  await page.keyboard.press("j");
  await expect(agents).toHaveClass(/selected/);
  await expect(agents.locator(".card-head")).toHaveCSS("color", accent);
  await expect(tasks.locator(".card-head")).not.toHaveCSS("color", accent);
  await page.keyboard.press("Enter");
  await expect(agents).toHaveClass(/active/);
  await expect(agents.locator(".card-head")).toHaveCSS("color", accent);
  await expect(agents).toHaveCSS("box-shadow", resting);
});

test("Flow selected draws no ring round it", {
  tag: ["@key:alt+v"],
}, async ({ page }) => {
  await viewSession(page);
  const flow = page.locator(".flow-view");

  await page.keyboard.press("Alt+v");
  await expect(flow).toHaveClass(/selected/);
  await expect(flow).toHaveCSS("box-shadow", "none");
});
