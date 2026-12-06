/** The app through the real stack: a session started, a prompt answered, and a reload. */

import { expect, type Page, test } from "@playwright/test";
import { conversationOf, entriesOf } from "../e2e/support/journey";
import { outputOf, PLANNER_REPLY, PROJECT, runningStack } from "./support/stack";

// Playwright reads a hook's fixtures from its first parameter's pattern; this one needs none, so
// it runs even when the browser fails to launch.
// biome-ignore lint/correctness/noEmptyPattern: as above
test.afterEach(async ({}, testInfo) => {
  if (testInfo.status === testInfo.expectedStatus) {
    return;
  }
  for (const server of runningStack().servers) {
    await testInfo.attach(server.name, { body: outputOf(server), contentType: "text/plain" });
  }
});

/** Pick the throwaway repository's workspace from the workspace picker. */
async function pickWorkspace(page: Page): Promise<void> {
  await page
    .getByRole("dialog", { name: "Workspaces" })
    .getByRole("button", { name: new RegExp(`^${PROJECT}`) })
    .click();
}

/** The conversation of the session `e2e` holds the prompt `hi` and the planner's reply. */
async function expectConversation(page: Page): Promise<void> {
  await expect(entriesOf(page, "e2e").filter({ hasText: "❯" })).toHaveText(/^❯\s*hi$/);
  await expect(conversationOf(page, "e2e").getByText(PLANNER_REPLY)).toBeVisible();
}

test("a prompt through orbit web and orbit serve is answered, and a reload brings it back", async ({
  page,
}) => {
  await page.goto(runningStack().url);
  await pickWorkspace(page);
  const sessions = page.getByRole("dialog", { name: "Sessions" });
  await sessions.getByRole("button", { name: /^New session/ }).click();
  await sessions.getByLabel("Session name").fill("e2e");
  await sessions.getByRole("button", { name: "Start" }).click();
  await expect(page.getByRole("heading", { name: "Conversation — e2e" })).toBeVisible();

  await page.keyboard.press("i");
  await page.keyboard.type("hi");
  await page.keyboard.press("Enter");
  await expectConversation(page);

  await page.reload();
  await pickWorkspace(page);
  await sessions.getByRole("button", { name: /^Resume e2e/ }).click();
  await expectConversation(page);
});
