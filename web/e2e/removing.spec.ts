/** Removing workspaces from the workspace picker: keeping their sessions, and a purge refused. */

import { expect, test } from "@playwright/test";
import { openApp, rowsOf, servedWith } from "./support/journey";

const UNPUSHED =
  "Can't purge /var/orbit/clones/y: deleting its clone would lose 1 commit on main not on its remote.";

test("x removes a workspace keeping its sessions, and a purge refused for unpushed work says what would be lost", {
  tag: ["@key:j", "@key:x", "@key:enter"],
}, async ({ page }) => {
  const served = servedWith();
  const clone = { id: "w7", label: "y", path: "/var/orbit/clones/y", managed: true, sessions: [] };
  const plane = await openApp(page, { ...served, workspaces: [...served.workspaces, clone] });
  const workspaces = page.getByRole("dialog", { name: "Workspaces" });

  await page.keyboard.press("j");
  await page.keyboard.press("x");
  const asking = page.getByRole("alertdialog", { name: "Stop serving notes" });
  await expect(asking.getByRole("button", { name: "Keep its sessions" })).toBeFocused();
  await page.keyboard.press("Enter");
  expect((await plane.next("remove_workspace")).payload).toEqual({
    type: "remove_workspace",
    workspace: "w2",
    purge: false,
  });
  await expect(asking).toBeHidden();
  await expect(rowsOf(workspaces)).toHaveText([
    /^orbit/,
    "y · /var/orbit/clones/y",
    "Start a batch from a file…",
    "Add a path or URL…",
  ]);

  plane.hold("remove_workspace");
  await workspaces
    .getByRole("listitem")
    .filter({ hasText: "y · /var/orbit/clones/y" })
    .getByRole("button", { name: "Remove" })
    .click();
  await page
    .getByRole("alertdialog", { name: "Stop serving y" })
    .getByRole("button", {
      name: "Delete its sessions too, and its clone directory /var/orbit/clones/y",
    })
    .click();
  const purge = await plane.next("remove_workspace", 1);
  expect(purge.payload).toEqual({ type: "remove_workspace", workspace: "w7", purge: true });
  plane.refuse(purge.command_id, UNPUSHED);

  await expect(workspaces.getByRole("alert")).toHaveText(UNPUSHED);
  await expect(rowsOf(workspaces)).toHaveText([
    /^orbit/,
    /^y/,
    "Start a batch from a file…",
    "Add a path or URL…",
  ]);
});
