/** The sheet of keyboard shortcuts: `?` opens it, its filter box narrows it, and `esc` closes it. */

import { expect, test } from "@playwright/test";
import { viewSession } from "./support/journey";

test("? opens the shortcut sheet, its filter narrows it to Run tasks, and esc closes it", {
  tag: ["@key:?", "@key:esc"],
}, async ({ page }) => {
  await viewSession(page);
  await expect(page.locator(".composer-note")).toContainText("Press ? for shortcuts");

  await page.keyboard.press("?");
  const sheet = page.getByRole("dialog", { name: "Keyboard shortcuts" });
  await expect(sheet).toBeVisible();
  await expect(sheet.getByRole("region", { name: "Running" })).toBeVisible();
  const filter = sheet.getByRole("textbox", { name: "Filter…" });
  await expect(filter).toBeFocused();
  await page.keyboard.type("ctrl+r");
  await expect(sheet.getByRole("listitem")).toHaveCount(1);
  await expect(sheet.getByRole("listitem")).toHaveAccessibleName("Run tasks: ctrl+r");

  await page.keyboard.press("Escape");
  await expect(sheet).toBeHidden();
  await expect(page.getByRole("heading", { name: /^Conversation/ })).toBeVisible();
});
