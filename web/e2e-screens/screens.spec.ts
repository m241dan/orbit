/**
 * The redesigned screens, captured beside the mockups for review: each test serves the mockups'
 * moment, sets the theme by the stored choice, opens its screen by the keys a user presses and
 * saves it under its target's name, for the planner to compare by eye. It fails only when a scene
 * can't be reached or its data drifts from the mockup's, never on looks.
 */

import { fileURLToPath } from "node:url";
import { expect, type Locator, type Page, test } from "@playwright/test";
import { viewServed } from "../e2e/support/journey";
import { THEME_KEY, type Theme } from "../src/view/theme";
import { SCENE } from "./support/scene";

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

/** The page on `auth rework`, in `theme`, which the page's `<html>` is checked to show. */
async function openScene(page: Page, theme: Theme): Promise<void> {
  await chooseTheme(page, theme);
  await viewServed(page, SCENE);
  await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
}

/** Press `key` until `target` has `attribute` set to `value`, at most `MOST_MOVES` times. */
async function moveOnto(
  page: Page,
  key: string,
  target: Locator,
  attribute: string,
  value: string,
): Promise<void> {
  for (let moves = 0; moves < MOST_MOVES; moves += 1) {
    if ((await target.getAttribute(attribute)) === value) {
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

/** Save the page as the capture `name`, once `shown` is visible. */
async function capture(page: Page, name: string, shown: Locator): Promise<void> {
  await expect(shown).toBeVisible();
  await page.screenshot({ path: `${OUT}/${name}.png` });
}

test("01 the session in the light theme", async ({ page }) => {
  await openScene(page, "light");
  await capture(
    page,
    "01-session-light",
    page.getByRole("heading", { name: "Conversation — auth rework" }),
  );
});

test("02 the session in the dark theme", async ({ page }) => {
  await openScene(page, "dark");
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
  await capture(
    page,
    "03-inspector-dark",
    page.getByRole("region", { name: /^Detail · Edit src\/auth\/routes\.py/ }),
  );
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
  await openScene(page, "light");
  const picker = page.getByRole("dialog", { name: "Workspaces" });
  const row = picker.locator("button.row").filter({ hasText: /^Batch bug-sweep/ });

  await page.keyboard.press("Alt+w");
  await expect(picker).toBeVisible();
  await moveOnto(page, "j", row, "aria-current", "true");
  await page.keyboard.press("Enter");
  const batch = page.getByRole("dialog", { name: "Batch" });
  await expectMockupCounts(batch);
  await capture(page, "06-batch-light", batch);
});
