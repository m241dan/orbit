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

test("at 1440×900 the shortcut sheet fits the viewport, keeps each group in one column and scrolls its body", {
  tag: ["@key:?"],
}, async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await viewSession(page);

  await page.keyboard.press("?");
  const sheet = page.getByRole("dialog", { name: "Keyboard shortcuts" });
  await expect(sheet).toBeVisible();
  const box = await sheet.boundingBox();
  expect(box).not.toBeNull();
  expect((box?.y ?? Infinity) + (box?.height ?? 0)).toBeLessThanOrEqual(900);

  for (const group of await sheet.locator(".shortcut-group").all()) {
    const heading = await group.locator("h3").boundingBox();
    const lefts = await group
      .getByRole("listitem")
      .evaluateAll((items) => items.map((item) => item.getBoundingClientRect().left));
    expect(new Set([heading?.x, ...lefts]).size).toBe(1);
  }

  const lefts = await sheet
    .locator(".shortcut-group h3")
    .evaluateAll((headings) => headings.map((heading) => heading.getBoundingClientRect().left));
  expect(new Set(lefts).size).toBe(3);

  const body = sheet.locator(".shortcuts-body");
  expect(await body.evaluate((element) => element.scrollHeight > element.clientHeight)).toBe(true);
  const last = sheet.getByRole("listitem").last();
  await expect(last).not.toBeInViewport();
  await expect(last).toHaveAccessibleName("Close without saving: esc");
  await body.evaluate((element) => {
    element.scrollTop = element.scrollHeight;
  });
  await expect(last).toBeInViewport();
  await expect(sheet.getByRole("heading", { name: "Keyboard shortcuts" })).toBeInViewport();
});

test("at 1280×700 the shortcut sheet's body scrolls down, with its three columns and no sideways overflow", {
  tag: ["@key:?"],
}, async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 700 });
  await viewSession(page);

  await page.keyboard.press("?");
  const sheet = page.getByRole("dialog", { name: "Keyboard shortcuts" });
  await expect(sheet).toBeVisible();

  const body = sheet.locator(".shortcuts-body");
  const sizes = await body.evaluate((element) => ({
    sideways: element.scrollWidth > element.clientWidth,
    down: element.scrollHeight > element.clientHeight,
  }));
  expect(sizes).toEqual({ sideways: false, down: true });

  const lefts = await sheet
    .locator(".shortcut-group h3")
    .evaluateAll((headings) => headings.map((heading) => heading.getBoundingClientRect().left));
  expect(new Set(lefts).size).toBe(3);

  const last = sheet.getByRole("listitem").last();
  await body.evaluate((element) => {
    element.scrollTop = element.scrollHeight;
  });
  await expect(last).toBeInViewport();
});
