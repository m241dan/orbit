import { expect, type Locator, type Page } from "@playwright/test";
import type { AgentEntry } from "../../src/protocol";
import { ControlPlane, type Payload, type Served } from "./controlPlane";

declare global {
  interface Window {
    viewedBefore?: boolean;
    heldKeys: string[];
  }
}

export interface Box {
  readonly x: number;
  readonly y: number;
  readonly width: number;
  readonly height: number;
}

const ROLES: AgentEntry[] = [
  { name: "planner", label: "Planner", conversational: true, lane: "planner" },
  { name: "coder", label: "Coder", conversational: false, lane: "work" },
];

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

export function conversationOf(page: Page, name = "auth rework"): Locator {
  return page.getByRole("region", { name: new RegExp(`^Conversation.* — ${name}`) });
}

/** The timeline is the window's first list, above the working row's. */
export function entriesOf(page: Page, name = "auth rework"): Locator {
  return conversationOf(page, name).getByRole("list").first().getByRole("listitem");
}

export function callsOf(page: Page, name = "auth rework"): Locator {
  return conversationOf(page, name).getByRole("option");
}

export function rowsOf(dialog: Locator): Locator {
  return dialog.locator("button.row");
}

export async function openApp(page: Page, served: Served): Promise<ControlPlane> {
  const plane = await ControlPlane.attach(page, served);
  await page.goto("/");
  await expect(page.getByRole("dialog", { name: "Workspaces" })).toBeVisible();
  return plane;
}

export async function viewSession(page: Page, ...transcript: Payload[]): Promise<ControlPlane> {
  return viewServed(page, servedWith(...transcript));
}

export async function viewServed(page: Page, served: Served): Promise<ControlPlane> {
  const plane = await openApp(page, served);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog", { name: "Sessions" })).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Conversation — auth rework" })).toBeVisible();
  return plane;
}

export async function noteHeldKeys(page: Page): Promise<void> {
  await page.evaluate(() => {
    window.viewedBefore = true;
    window.heldKeys = [];
    window.addEventListener("keydown", (event) => {
      if ((event.ctrlKey || event.altKey) && event.code.startsWith("Key")) {
        window.heldKeys.push(`${event.code} ${event.defaultPrevented}`);
      }
    });
  });
}
