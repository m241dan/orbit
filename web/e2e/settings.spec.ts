/** The settings chips in the composer, and the pickers their keys and clicks open. */

import { expect, type Page, test } from "@playwright/test";
import { ControlPlane } from "./support/controlPlane";
import { servedWith } from "./support/journey";

/** The settings chips in the composer. */
function findSettingsChips(page: Page) {
  return page.locator(".chip-anchor > .chip");
}

/** The page on `auth rework`, its planner on `fable` reading, the model choices offered. */
async function viewSettings(page: Page): Promise<ControlPlane> {
  const plane = await ControlPlane.attach(page, {
    ...servedWith(),
    snapshots: {
      s1: {
        settings: { model: "fable", workspace_level: "read", web: true },
        model_choices: ["fable", "sonnet"],
        model_ids: { fable: "claude-fable-5-1", sonnet: "claude-sonnet-5-5" },
        planner_depth: null,
        planner_depth_in_effect: "behaviour",
        planner_depth_default: "behaviour",
      },
    },
  });
  await page.goto("/");
  await expect(page.getByRole("dialog", { name: "Workspaces" })).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog", { name: "Sessions" })).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Conversation — auth rework" })).toBeVisible();
  return plane;
}

test("the user picks a model, tools, effort and depth by key, and the chips follow", {
  tag: [
    "@key:enter",
    "@key:ctrl+o",
    "@key:j",
    "@key:ctrl+l",
    "@key:down",
    "@key:ctrl+y",
    "@key:ctrl+e",
  ],
}, async ({ page }) => {
  const plane = await viewSettings(page);
  const line = findSettingsChips(page);
  await expect(line).toHaveText(["model fable", "depth behaviour", "new tasks read + web"]);

  await page.keyboard.press("Control+o");
  const models = page.getByRole("dialog", { name: "Model" });
  await expect(models.getByRole("button")).toHaveText([
    "default",
    "fable  claude-fable-5-1",
    "sonnet  claude-sonnet-5-5",
  ]);
  await page.keyboard.press("j");
  await page.keyboard.press("Enter");
  const model = await plane.next("update_settings");
  expect(model.payload).toEqual({
    type: "update_settings",
    role: "planner",
    settings: { model: "sonnet", workspace_level: "read", web: true, effort: null },
  });
  await expect(models).toBeHidden();
  await expect(line).toHaveText(["model sonnet", "depth behaviour", "new tasks read + web"]);

  await page.keyboard.press("Control+l");
  await page.getByRole("dialog", { name: "Tool access" }).waitFor();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await plane.next("update_settings", 1);
  await expect(line).toHaveText(["model sonnet", "depth behaviour", "new tasks write + web"]);

  await page.keyboard.press("Control+y");
  await page.getByRole("dialog", { name: "Effort" }).waitFor();
  for (const _ of [1, 2, 3]) {
    await page.keyboard.press("j");
  }
  await page.keyboard.press("Enter");
  await plane.next("update_settings", 2);
  await expect(line).toHaveText([
    "model sonnet",
    "effort high",
    "depth behaviour",
    "new tasks write + web",
  ]);

  await page.keyboard.press("Control+e");
  const depths = page.getByRole("dialog", { name: "Depth" });
  await expect(depths.getByRole("button")).toHaveText([
    "default (behaviour)",
    "technical",
    "behaviour",
    "product",
    "auto",
  ]);
  await page.keyboard.press("j");
  await page.keyboard.press("Enter");
  const depth = await plane.next("set_planner_depth");
  expect(depth.payload).toEqual({ type: "set_planner_depth", depth: "technical" });
  await expect(line).toHaveText([
    "model sonnet",
    "effort high",
    "depth technical",
    "new tasks write + web",
  ]);
});

test("a click on a settings chip opens its picker, and esc closes it", {
  tag: ["@key:enter", "@key:esc"],
}, async ({ page }) => {
  const plane = await viewSettings(page);

  await findSettingsChips(page).filter({ hasText: "depth behaviour" }).click();
  const depths = page.getByRole("dialog", { name: "Depth" });
  await expect(depths).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(depths).toBeHidden();

  await page.getByRole("button", { name: "model fable" }).click();
  await page
    .getByRole("dialog", { name: "Model" })
    .getByRole("button", { name: /^default/ })
    .click();
  await expect(findSettingsChips(page).first()).toHaveText("model default");
  expect(plane.sent("set_planner_depth")).toEqual([]);
});

test("ctrl+l and ctrl+o are the app's, even while typing, not the browser's", {
  tag: ["@key:enter", "@key:i", "@key:ctrl+l", "@key:esc", "@key:ctrl+o"],
}, async ({ page }) => {
  await viewSettings(page);
  await page.evaluate(() => {
    const prevented: [string, boolean][] = [];
    Object.assign(window, { prevented });
    window.addEventListener("keydown", (event) => {
      if (event.ctrlKey && event.key !== "Control") {
        prevented.push([event.key, event.defaultPrevented]);
      }
    });
  });
  const prevented = () =>
    page.evaluate(() => (window as unknown as { prevented: unknown }).prevented);

  await page.keyboard.press("i");
  await page.keyboard.press("Control+l");
  await expect(page.getByRole("dialog", { name: "Tool access" })).toBeVisible();
  await page.keyboard.press("Escape");
  await page.keyboard.press("Control+o");
  await expect(page.getByRole("dialog", { name: "Model" })).toBeVisible();
  await page.keyboard.press("Escape");

  expect(await prevented()).toEqual([
    ["l", true],
    ["o", true],
  ]);
  expect(await page.evaluate(() => document.hasFocus())).toBe(true);
});
