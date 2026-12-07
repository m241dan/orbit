/** The app's window keys, and the browser's own keys it leaves alone. */

import { expect, test } from "@playwright/test";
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
  const prompt = page.locator("section.prompt");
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
