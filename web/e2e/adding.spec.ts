/** Adding workspaces from the explorer: browsing, adding by path, and a clone's row by URL. */

import { expect, test } from "@playwright/test";
import type { DirectoryListing } from "../src/protocol";
import { rowsOf, servedWith, viewServed } from "./support/journey";

const SRV: DirectoryListing = {
  type: "directory_listing",
  path: "/srv",
  parent: "/",
  entries: [{ name: "projects", is_repository: false, hidden: false }],
  total: 1,
};

const PROJECTS: DirectoryListing = {
  type: "directory_listing",
  path: "/srv/projects",
  parent: "/srv",
  entries: [
    { name: "app", is_repository: true, hidden: false },
    { name: ".scratch", is_repository: false, hidden: true },
  ],
  total: 2,
};

const URL = "https://github.com/x/y";

test("the explorer browses into a directory and back, shows hidden ones, adds it, and a URL's clone row turns into its workspace", {
  tag: ["@key:enter", "@key:alt+w", "@key:j", "@key:a", "@key:esc", "@key:/", "@key:.", "@key:h"],
}, async ({ page }) => {
  const plane = await viewServed(page, {
    ...servedWith(),
    directories: { "/srv": SRV, "/srv/projects": PROJECTS },
    startDirectory: "/srv",
  });

  await page.keyboard.press("Alt+w");
  const workspaces = page.getByRole("dialog", { name: "Workspaces" });
  await expect(rowsOf(workspaces).last()).toHaveText("Add a path or URL…");
  await page.keyboard.press("j");
  await page.keyboard.press("j");
  await page.keyboard.press("j");
  await page.keyboard.press("Enter");
  const explorer = page.getByRole("dialog", { name: "Explorer" });
  await expect(explorer.getByRole("heading", { name: "/srv" })).toBeVisible();
  expect((await plane.next("list_directory")).payload).toEqual({
    type: "list_directory",
    path: null,
  });

  await page.keyboard.press("Enter");
  await expect(explorer.getByRole("heading", { name: "/srv/projects" })).toBeVisible();
  expect((await plane.next("list_directory", 1)).payload.path).toBe("/srv/projects");
  await expect(explorer.getByRole("listitem")).toHaveCount(1);
  await expect(explorer.getByRole("listitem").first()).toContainText("⎇ app");
  await page.keyboard.press(".");
  await expect(explorer.getByRole("listitem")).toHaveCount(2);
  await expect(explorer.getByRole("listitem").last()).toContainText(".scratch");
  await page.keyboard.press(".");
  await expect(explorer.getByRole("listitem")).toHaveCount(1);

  await page.keyboard.press("h");
  await expect(explorer.getByRole("heading", { name: "/srv", exact: true })).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(explorer.getByRole("heading", { name: "/srv/projects" })).toBeVisible();
  await expect(explorer.getByRole("listitem").first()).toContainText("⎇ app");
  await page.keyboard.press("a");

  expect((await plane.next("add_workspace")).payload).toEqual({
    type: "add_workspace",
    path: "/srv/projects/app",
    url: null,
  });
  await expect(explorer).toBeHidden();
  const sessions = page.getByRole("dialog", { name: "Sessions" });
  await expect(sessions.getByRole("button")).toHaveText(["New session"]);
  await page.keyboard.press("Escape");
  await page.keyboard.press("Alt+w");
  await expect(rowsOf(workspaces)).toHaveText([
    /^orbit/,
    /^notes/,
    "app · /srv/projects/app",
    "Start a batch from a file…",
    "Add a path or URL…",
  ]);

  await workspaces.getByRole("button", { name: "Add a path or URL…" }).click();
  await expect(explorer.getByRole("heading", { name: "/srv" })).toBeVisible();
  await page.keyboard.press("/");
  await expect(explorer.getByRole("textbox", { name: "Path or URL" })).toBeFocused();
  await page.keyboard.type(URL);
  await page.keyboard.press("Enter");
  expect((await plane.next("add_workspace", 1)).payload).toEqual({
    type: "add_workspace",
    url: URL,
    path: null,
  });
  await expect(explorer).toBeHidden();

  plane.reportClone(URL, "y", "Receiving objects", 42);
  await expect(workspaces.getByRole("button", { name: "Cloning y… 42%" })).toBeVisible();
  plane.reportClone(URL, "y", "Resolving deltas", null);
  await expect(
    workspaces.getByRole("button", { name: "Cloning y… Resolving deltas" }),
  ).toBeVisible();
  plane.serveClone(URL, { id: "w7", label: "y", path: "/var/orbit/clones/y", sessions: [] });
  await expect(rowsOf(workspaces)).toHaveText([
    /^orbit/,
    /^notes/,
    "app · /srv/projects/app",
    "y · /var/orbit/clones/y",
    "Start a batch from a file…",
    "Add a path or URL…",
  ]);
});

test("tab in the explorer's field completes the path typed from the listing of its directory, focus staying in the field", {
  tag: ["@key:alt+w", "@key:j", "@key:enter", "@key:/", "@key:tab"],
}, async ({ page }) => {
  const plane = await viewServed(page, {
    ...servedWith(),
    directories: { "/srv": SRV, "/srv/projects": PROJECTS },
    startDirectory: "/srv",
  });

  await page.keyboard.press("Alt+w");
  const workspaces = page.getByRole("dialog", { name: "Workspaces" });
  await expect(rowsOf(workspaces).last()).toHaveText("Add a path or URL…");
  await page.keyboard.press("j");
  await page.keyboard.press("j");
  await page.keyboard.press("j");
  await page.keyboard.press("Enter");
  const explorer = page.getByRole("dialog", { name: "Explorer" });
  await expect(explorer.getByRole("heading", { name: "/srv" })).toBeVisible();
  await plane.next("list_directory");

  await page.keyboard.press("/");
  const field = explorer.getByRole("textbox", { name: "Path or URL" });
  await expect(field).toBeFocused();
  await page.keyboard.type("/srv/projects/a");
  await page.keyboard.press("Tab");

  expect((await plane.next("list_directory", 1)).payload.path).toBe("/srv/projects");
  await expect(field).toHaveValue("/srv/projects/app/");
  await expect(field).toBeFocused();
  await expect(explorer.getByRole("heading", { name: "/srv", exact: true })).toBeVisible();

  await page.keyboard.press("Control+a");
  await page.keyboard.type("/srv/pro");
  await page.keyboard.press("Tab");
  await expect(field).toHaveValue("/srv/projects/");
  await expect(field).toBeFocused();
});
