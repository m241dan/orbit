/** The workspace's reports: opened by ctrl+k, one shown and copied, another deleted. */

import { expect, test } from "@playwright/test";
import type { ReportShown } from "../src/protocol";
import { servedWith, viewServed } from "./support/journey";

const TIMINGS: ReportShown = {
  type: "report_shown",
  id: 1,
  title: "Timings",
  author: "experimenter",
  time: "2026-10-25T12:00:00Z",
  body: "It took **3s**.",
};

const MEMORY: ReportShown = {
  type: "report_shown",
  id: 2,
  title: "Memory",
  author: "planner",
  time: "2026-10-26T09:00:00Z",
  body: "It peaked at 2 GB.",
};

test("ctrl+k lists the reports, enter shows one, y copies it, and x deletes another", {
  tag: ["@key:enter", "@key:ctrl+k", "@key:j", "@key:y", "@key:esc", "@key:k", "@key:x"],
}, async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const plane = await viewServed(page, { ...servedWith(), reports: [MEMORY, TIMINGS] });
  // The page takes ctrl+k from the browser, whose own search would open otherwise.
  await page.evaluate(() => {
    window.addEventListener("keydown", (event) => {
      if (event.key === "k" && event.ctrlKey) {
        document.body.dataset.ctrlK = String(event.defaultPrevented);
      }
    });
  });

  const sidebar = page.getByRole("complementary", { name: "Sidebar" });
  await expect(sidebar).toBeVisible();
  await page.keyboard.press("Control+k");
  const list = page.getByRole("dialog", { name: "Reports" });
  await expect(sidebar).toBeHidden();
  await expect(list.getByRole("listitem")).toHaveText([
    "Memory · planner · 2026-10-26",
    "Timings · experimenter · 2026-10-25",
  ]);
  await expect(page.locator("body")).toHaveAttribute("data-ctrl-k", "true");
  await plane.next("list_reports");

  await page.keyboard.press("j");
  await page.keyboard.press("Enter");
  const report = page.getByRole("dialog", { name: "Report 1 · experimenter · 2026-10-25" });
  await expect(report.getByRole("heading", { name: "Timings" })).toBeVisible();
  await expect(report.locator("strong")).toHaveText("3s");

  await page.keyboard.press("y");
  await expect(report.getByRole("status")).toHaveText("Copied 3 lines");
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
    "# Timings\n\nIt took **3s**.",
  );

  await page.keyboard.press("Escape");
  await expect(report).toBeHidden();
  await page.keyboard.press("k");
  await page.keyboard.press("x");
  const confirm = page.getByRole("alertdialog", { name: "Delete report" });
  await expect(confirm).toContainText("Delete the report 'Memory'? This can't be undone.");
  await page.keyboard.press("y");
  await expect(list.getByRole("listitem")).toHaveText(["Timings · experimenter · 2026-10-25"]);
  expect((await plane.next("delete_report")).payload.id).toBe(2);

  await page.keyboard.press("Escape");
  await expect(list).toBeHidden();
  await expect(sidebar).toBeVisible();
});

test("a sidebar ctrl+b hid stays hidden after the reports close", {
  tag: ["@key:ctrl+b", "@key:ctrl+k", "@key:esc"],
}, async ({ page }) => {
  await viewServed(page, { ...servedWith(), reports: [TIMINGS] });
  const sidebar = page.getByRole("complementary", { name: "Sidebar" });
  await page.keyboard.press("Control+b");
  await expect(sidebar).toBeHidden();

  await page.keyboard.press("Control+k");
  const list = page.getByRole("dialog", { name: "Reports" });
  await expect(list.getByRole("listitem")).toHaveText(["Timings · experimenter · 2026-10-25"]);
  await page.keyboard.press("Escape");

  await expect(list).toBeHidden();
  await expect(sidebar).toBeHidden();
});
