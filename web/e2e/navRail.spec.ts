/** The nav collapsed to its rail of icons by alt+b: its width at 1440×900, kept across a reload, and nothing below 760px. */

import { expect, type Locator, type Page, test } from "@playwright/test";
import { viewSession } from "./support/journey";

/** The box `locator` takes on the page, failing if it takes none. */
async function boxOf(locator: Locator): Promise<{ x: number; width: number }> {
  const box = await locator.boundingBox();
  if (box === null) {
    throw new Error("The element takes no box on the page.");
  }
  return box;
}

/** The nav and the centre of `page`. */
function columnsOf(page: Page): { nav: Locator; main: Locator } {
  return {
    nav: page.getByRole("navigation", { name: "Workspaces and sessions" }),
    main: page.getByRole("main"),
  };
}

test("at 1440×900 alt+b collapses the nav to a 56px rail, the centre taking the width, kept across a reload", {
  tag: ["@key:alt+b"],
}, async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await viewSession(page);
  const { nav, main } = columnsOf(page);
  const fullNav = await boxOf(nav);
  const fullMain = await boxOf(main);
  expect(fullNav.width).toBeCloseTo(264, 0);

  await page.keyboard.press("Alt+b");

  await expect(nav.getByRole("button", { name: "Expand nav" })).toBeVisible();
  const railNav = await boxOf(nav);
  const railMain = await boxOf(main);
  expect(railNav.width).toBeCloseTo(56, 0);
  expect(railMain.width).toBeCloseTo(fullMain.width + 264 - 56, 0);
  expect(railMain.x).toBeCloseTo(56, 0);
  await expect(nav.getByRole("button", { name: "Sessions" })).toHaveAttribute(
    "title",
    "Sessions (ctrl+p)",
  );

  await page.reload();

  await expect(nav.getByRole("button", { name: "Expand nav" })).toBeVisible();
  expect((await boxOf(nav)).width).toBeCloseTo(56, 0);
});

test("at 700px wide, where the nav is a drawer, alt+b changes nothing", {
  tag: ["@key:alt+b"],
}, async ({ page }) => {
  await page.setViewportSize({ width: 700, height: 800 });
  await viewSession(page);
  const { nav, main } = columnsOf(page);
  await expect(nav).toBeHidden();

  await page.keyboard.press("Alt+b");

  await expect(nav).toBeHidden();
  expect((await boxOf(main)).width).toBeCloseTo(700, 0);
  await page.getByRole("button", { name: "Menu" }).click();
  await expect(nav).toBeVisible();
  expect((await boxOf(nav)).width).toBeCloseTo(264, 0);
  await expect(nav.getByRole("group", { name: "Sessions" })).toBeVisible();
});
