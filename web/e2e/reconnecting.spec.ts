/** Reconnecting when the link drops, and the modal when the token is refused. */

import { expect, test } from "@playwright/test";
import { CONTROL_PLANE_URL } from "./support/controlPlane";
import { viewSession } from "./support/journey";

test("a dropped link reconnects as linked, from the last seq; a refused token stops it", {
  tag: ["@key:enter"],
}, async ({ page }) => {
  await page.clock.install();
  const plane = await viewSession(page);
  const status = page.getByRole("status").filter({ hasText: CONTROL_PLANE_URL });
  await expect(status).toHaveText(`Connected to ${CONTROL_PLANE_URL}`);
  const seen = plane.seq;

  await plane.close(1006);
  await expect(status).toHaveText(`Reconnecting to ${CONTROL_PLANE_URL}…`);
  await page.clock.runFor(1_000);

  const hello = await plane.next("hello", 1);
  expect(plane.urls).toHaveLength(2);
  expect(new URL(plane.urls[1] ?? "").search).toBe("?linked=1");
  expect(new URL(plane.urls[1] ?? "").pathname).toBe("/ws");
  expect(hello.payload.since).toBe(seen);
  await expect(status).toHaveText(`Connected to ${CONTROL_PLANE_URL}`);

  await plane.close(4401, "The control plane turned the token away.");
  const modal = page.getByRole("alertdialog", { name: "Can't connect" });
  await expect(modal).toContainText("Check the token file orbit web reads.");
  await expect(modal.getByRole("button")).toHaveText(["Reconnect"]);
  await page.clock.runFor(60_000);
  expect(plane.urls).toHaveLength(2);
});
