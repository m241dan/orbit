/** Picking a session and a workspace from the nav's lists, by clicks. */

import { expect, test } from "@playwright/test";
import { servedWith, viewServed } from "./support/journey";

/** `servedWith`'s workspaces, `orbit` holding `old` too. */
function servedWithOld() {
  const served = servedWith();
  const [orbit, ...rest] = served.workspaces;
  if (orbit === undefined) {
    throw new Error("servedWith serves no workspace.");
  }
  const sessions = [...orbit.sessions, { id: "s3", name: "old" }];
  return { ...served, workspaces: [{ ...orbit, sessions }, ...rest] };
}

test("a click on a session in the nav views it, and one on a workspace opens its sessions", async ({
  page,
}) => {
  const plane = await viewServed(page, servedWithOld());
  const nav = page.getByRole("navigation", { name: "Workspaces and sessions" });
  const sessions = nav.getByRole("group", { name: "Sessions" });
  await expect(sessions.getByRole("button", { name: "auth rework", exact: true })).toHaveAttribute(
    "aria-current",
    "page",
  );

  await sessions.getByRole("button", { name: "old", exact: true }).click();

  const attach = await plane.next("attach", 1);
  expect(attach.payload).toEqual({ type: "attach", workspace: "w1", session: "s3" });
  await expect(page.getByRole("heading", { name: /^Conversation — old/ })).toBeVisible();

  await nav
    .getByRole("group", { name: "Workspaces" })
    .getByRole("button", { name: "notes", exact: true })
    .click();

  const picker = page.getByRole("dialog", { name: "Sessions" });
  await expect(picker.getByRole("button").first()).toHaveText(/^Resume drafts/);
});
