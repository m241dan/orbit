/** What the journeys share: the workspaces served, and getting the page onto a session. */

import { expect, type Locator, type Page } from "@playwright/test";
import type { AgentEntry } from "../../src/protocol";
import { ControlPlane, type Payload, type Served } from "./controlPlane";

/** The roles of the workspace `orbit`: the planner conversational, then the coder. */
const ROLES: AgentEntry[] = [
  { name: "planner", label: "Planner", conversational: true, lane: "planner" },
  { name: "coder", label: "Coder", conversational: false, lane: "work" },
];

/**
 * Two workspaces: `orbit`, whose active session `auth rework` holds `transcript`, and `notes`,
 * whose active session is `drafts`.
 */
export function servedWith(...transcript: Payload[]): Served {
  return {
    workspaces: [
      {
        id: "w1",
        label: "orbit",
        path: "/src/orbit",
        agents: ROLES,
        sessions: [{ id: "s1", name: "auth rework", active: true }],
      },
      {
        id: "w2",
        label: "notes",
        path: "/src/notes",
        sessions: [{ id: "s2", name: "drafts", active: true }],
      },
    ],
    transcripts: { s1: transcript },
  };
}

/** The conversation window of the session `name`. */
export function conversationOf(page: Page, name = "auth rework"): Locator {
  return page.getByRole("region", { name: new RegExp(`^Conversation.* — ${name}`) });
}

/**
 * The entries of the conversation window of the session `name`: the items of its timeline, the
 * first of its lists, above the working row's.
 */
export function entriesOf(page: Page, name = "auth rework"): Locator {
  return conversationOf(page, name).getByRole("list").first().getByRole("listitem");
}

/**
 * The lines of the tool calls and requests to orbit in the conversation window of the session
 * `name`, in its groups' expanded lists.
 */
export function callsOf(page: Page, name = "auth rework"): Locator {
  return conversationOf(page, name).getByRole("option");
}

/** The row buttons of the picker `dialog`, leaving out the buttons beside them, such as Remove. */
export function rowsOf(dialog: Locator): Locator {
  return dialog.locator("button.row");
}

/** The page opened on the control plane serving `served`, the workspace picker showing. */
export async function openApp(page: Page, served: Served): Promise<ControlPlane> {
  const plane = await ControlPlane.attach(page, served);
  await page.goto("/");
  await expect(page.getByRole("dialog", { name: "Workspaces" })).toBeVisible();
  return plane;
}

/**
 * The page on the session `auth rework` of `orbit`, served with `transcript`, picked by keys
 * from the workspace picker and the session picker.
 */
export async function viewSession(page: Page, ...transcript: Payload[]): Promise<ControlPlane> {
  return viewServed(page, servedWith(...transcript));
}

/**
 * The page on the session `auth rework` of `orbit`, the control plane serving `served`, picked by
 * keys from the workspace picker and the session picker.
 */
export async function viewServed(page: Page, served: Served): Promise<ControlPlane> {
  const plane = await openApp(page, served);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog", { name: "Sessions" })).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Conversation — auth rework" })).toBeVisible();
  return plane;
}
