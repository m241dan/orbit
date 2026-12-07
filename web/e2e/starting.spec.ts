/** Starting a batch from a batch file and its repository list chosen in the browser. */

import { expect, test } from "@playwright/test";
import { openApp, rowsOf, servedWith } from "./support/journey";

const BATCH = `name = "bug-sweep"
repos = "repos.txt"

[[stages]]
title = "Find bugs"
goal = "Find them."
done = "Every bug found is fixed."
`;

/** The file `name`, holding `text`, as a journey chooses it. */
function fileOf(name: string, text: string) {
  return { name, mimeType: "text/plain", buffer: Buffer.from(text) };
}

test("a batch file and its list chosen start the batch, and a relative entry is refused", {
  tag: ["@key:enter"],
}, async ({ page }) => {
  const plane = await openApp(page, servedWith());
  const workspaces = page.getByRole("dialog", { name: "Workspaces" });
  await expect(rowsOf(workspaces)).toHaveText([
    /^orbit/,
    /^notes/,
    "Start a batch from a file…",
    "Add a path or URL…",
  ]);

  await workspaces.getByRole("button", { name: "Start a batch from a file…" }).click();
  const dialog = page.getByRole("dialog", { name: "Start a batch" });
  const chooser = dialog.getByLabel("Batch file and repository list");
  await chooser.setInputFiles([
    fileOf("sweep.toml", BATCH),
    fileOf("repos.txt", "/srv/app\nhttps://github.com/x/y\n"),
  ]);
  await expect(dialog.getByRole("status")).toHaveText("Batch bug-sweep: 2 repositories, 1 stage.");
  await page.keyboard.press("Enter");

  const start = await plane.next("start_batch");
  expect(start.payload.spec).toEqual({
    name: "bug-sweep",
    repos: ["/srv/app", "https://github.com/x/y"],
    parallel: 4,
    hub: null,
    stages: [
      { title: "Find bugs", goal: "Find them.", done: "Every bug found is fixed.", handoff: null },
    ],
  });
  await expect(dialog).toBeHidden();
  await expect(rowsOf(workspaces)).toHaveText([
    /^orbit/,
    /^notes/,
    "Batch bug-sweep · running · 0/2 done",
    "Start a batch from a file…",
    "Add a path or URL…",
  ]);

  await expect(workspaces.locator("[aria-current='true']")).toHaveText(
    "Start a batch from a file…",
  );
  await page.keyboard.press("Enter");
  await chooser.setInputFiles([fileOf("sweep.toml", BATCH), fileOf("repos.txt", "../app\n")]);
  await expect(dialog.getByRole("status")).toHaveText(
    "error: ../app: give an absolute path on the server's host or a URL",
  );
  await expect(dialog.getByRole("button", { name: "Start" })).toBeDisabled();
  await page.keyboard.press("Enter");
  expect(plane.sent("start_batch")).toHaveLength(1);
});
