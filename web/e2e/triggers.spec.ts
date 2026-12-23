import { expect, type Page, test } from "@playwright/test";
import type { TriggerEntry } from "../src/protocol";
import { servedWith, viewServed } from "./support/journey";

declare global {
  interface Window {
    viewedBefore?: boolean;
    heldKeys: string[];
  }
}

function manual(name: string, label: string): TriggerEntry {
  return { name, label, manual: true, roles: [], tab: null };
}

const TRIGGERS: TriggerEntry[] = [
  manual("super-review", "Super review"),
  manual("knowledge-review", "Knowledge review"),
  manual("knowledge-sweep", "Knowledge sweep"),
  manual("overview", "Update overview"),
  manual("browser-tests", "Browser tests"),
];

async function noteHeldKeys(page: Page): Promise<void> {
  await page.evaluate(() => {
    window.viewedBefore = true;
    window.heldKeys = [];
    window.addEventListener("keydown", (event) => {
      if (event.ctrlKey && event.code.startsWith("Key")) {
        window.heldKeys.push(`${event.code} ${event.defaultPrevented}`);
      }
    });
  });
}

async function focusAndSelection(page: Page): Promise<[string, string]> {
  return page.evaluate(() => [
    document.activeElement?.outerHTML ?? "",
    window.getSelection()?.toString() ?? "",
  ]);
}

test("ctrl+g, ctrl+d, ctrl+u and ctrl+a fire their triggers, the browser doing nothing of its own", {
  tag: ["@key:enter", "@key:ctrl+g", "@key:ctrl+d", "@key:ctrl+u", "@key:ctrl+a"],
}, async ({ page }) => {
  const plane = await viewServed(page, { ...servedWith(), triggers: TRIGGERS });
  await noteHeldKeys(page);
  const before = await focusAndSelection(page);

  const fired = [];
  for (const [index, letter] of ["g", "d", "u", "a"].entries()) {
    await page.keyboard.press(`Control+${letter}`);
    fired.push((await plane.next("fire_trigger", index)).payload);
  }

  expect(fired).toEqual(
    ["super-review", "knowledge-review", "knowledge-sweep", "overview"].map((trigger) => ({
      type: "fire_trigger",
      trigger,
    })),
  );
  expect(await page.evaluate(() => window.heldKeys)).toEqual([
    "KeyG true",
    "KeyD true",
    "KeyU true",
    "KeyA true",
  ]);
  expect(await focusAndSelection(page)).toEqual(before);
  expect(await page.evaluate(() => window.viewedBefore)).toBe(true);
  expect(page.context().pages()).toHaveLength(1);
});

test("the Triggers menu fires a project's trigger by mouse", { tag: ["@key:enter"] }, async ({
  page,
}) => {
  const plane = await viewServed(page, { ...servedWith(), triggers: TRIGGERS });

  await page
    .getByRole("toolbar", { name: "Actions" })
    .getByRole("button", { name: "Triggers" })
    .click();
  const menu = page.getByRole("menu", { name: "Triggers" });
  await menu.getByRole("menuitem", { name: "Browser tests" }).click();

  const fired = await plane.next("fire_trigger");
  expect(fired.payload).toEqual({ type: "fire_trigger", trigger: "browser-tests" });
  await expect(menu).toBeHidden();
});
