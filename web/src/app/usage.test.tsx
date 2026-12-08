/** Usage in the app: the usage panel, the spend in the conversation's corner, `u`, and pauses. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { type FakeClock, type FakeSocket, fakeDeps } from "../testing/fakes";
import { WORKSPACE_ROLES } from "../testing/tabs";
import { NO_SPENDING, OPEN_SPENDING_LABEL, SPENDING_TITLE } from "../view/spend";
import { App } from "./App";
import { startLink } from "./connect";

type Socket = () => FakeSocket;

/** 9:00am on Fri Oct 16 2026, local time. */
const MORNING = new Date(2026, 9, 16, 9, 0).getTime();

/** `hour`:`minute` on `day` Oct 2026, local time, as the protocol sends a time. */
function local(day: number, hour: number, minute: number): string {
  return new Date(2026, 9, day, hour, minute).toISOString();
}

let seq = 0;

/** Have `socket` receive `payload`, an event of `session` on w1, or of none for `null`. */
function receive(socket: Socket, payload: object, session: string | null = "s1"): void {
  seq += 1;
  act(() => socket().receive({ seq, session, workspace: session && "w1", payload }));
}

/**
 * The app over fake sockets and a fake clock reading Friday morning, viewing s1 on w1, its
 * summary with `summary` and its Snapshot with `extra`.
 */
function viewing(extra: object = {}, summary: object = {}): { socket: Socket; clock: FakeClock } {
  const fakes = fakeDeps();
  fakes.clock.time = MORNING;
  const start = () =>
    startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", fakes.deps, () => "h1");
  render(<App startLink={start} clock={fakes.clock} newId={() => "c1"} />);
  const socket = () => fakes.sockets.last;
  act(() => socket().open());
  receive(socket, { type: "welcome", command_id: "h1", server_version: "1.2" }, null);
  const session = { id: "s1", name: "today", active: true, ...summary };
  const workspaces = [{ id: "w1", label: "mine", sessions: [session], agents: WORKSPACE_ROLES }];
  receive(socket, { type: "catalog", agents: [], lanes: [], triggers: [], workspaces }, null);
  fireEvent.keyDown(document.body, { key: "Enter" });
  fireEvent.keyDown(document.body, { key: "Enter" });
  receive(socket, { type: "snapshot", session: { id: "s1", name: "today" }, ...extra });
  return { socket, clock: fakes.clock };
}

/** The usage panel. */
function usagePanel(): HTMLElement {
  return screen.getByRole("region", { name: "Usage" });
}

/** The meters' labels and the status lines the usage panel shows. */
function listUsageLines(): string[] {
  return [...usagePanel().querySelectorAll(".meter-label, .usage-status")].map(
    (line) =>
      [...line.children].map((part) => part.textContent).join("  ") || line.textContent || "",
  );
}

/** The class of each meter's fill. */
function listFills(): string[] {
  return [...usagePanel().querySelectorAll(".meter-fill")].map((fill) => fill.className);
}

/** The usage panel's button opening the breakdown by role, if it shows. */
function findSpendingButton(): HTMLElement | null {
  return within(usagePanel()).queryByRole("button", { name: OPEN_SPENDING_LABEL });
}

/** Show the tab labelled `label`. */
function showTab(label: string): void {
  fireEvent.click(screen.getByRole("tab", { name: label }));
}

/** Press `key` on the page. */
function press(key: string): void {
  fireEvent.keyDown(document.body, { key });
}

/** The conversation's corner, saying what the tab shown spent; empty while it says nothing. */
function corner(): string {
  return document.querySelector(".corner")?.textContent ?? "";
}

const LIMITS = {
  type: "usage_changed",
  limits: [
    { label: "Session", percent: 50, resets_at: local(16, 15, 40) },
    { label: "Week", percent: 80, resets_at: local(19, 9, 0) },
  ],
};

const SPENT = {
  session: { id: "s1", name: "today", usage: { cost_usd: 2, credits: 0.5 } },
  role_spent: { planner: { cost_usd: 0.42 }, experimenter: { cost_usd: 1.1 } },
  caused_spent: { planner: { experimenter: { cost_usd: 1.1 } } },
};

test("before any usage is reported, there's no usage panel, as the TUI's stays hidden", () => {
  viewing();

  expect(screen.queryByRole("region", { name: "Usage" })).toBeNull();
});

test("a UsageChanged shows the Session and Week limits, its runtime unnamed", () => {
  const { socket } = viewing();

  receive(socket, LIMITS, null);

  expect(within(usagePanel()).queryByText("claude")).toBeNull();
  expect(listUsageLines()).toEqual(["Session 50%  resets 3:40pm", "Week 80%  resets Mon 9:00am"]);
  const fills = [...usagePanel().querySelectorAll<HTMLElement>(".meter-fill")];
  expect(fills.map((fill) => fill.style.width)).toEqual(["50%", "80%"]);
});

test("a meter is green below 75%, amber from 75% and red from 90%", () => {
  const { socket } = viewing();

  receive(
    socket,
    {
      type: "usage_changed",
      limits: [
        { label: "Session", percent: 50 },
        { label: "Week", percent: 80 },
        { label: "Opus", percent: 95 },
      ],
    },
    null,
  );

  expect(listFills()).toEqual(["meter-fill", "meter-fill warn", "meter-fill error"]);
});

test("a later UsageChanged replaces the limits shown, whatever runtime reported it", () => {
  const { socket } = viewing();
  receive(socket, LIMITS, null);

  receive(socket, { type: "usage_changed", runtime: "kiro", limits: [] }, null);

  expect(listUsageLines()).toEqual(["no usage limits reported"]);
});

test("stale limits are dimmed and say why", () => {
  const { socket } = viewing();

  receive(socket, { ...LIMITS, status: "unavailable", detail: "offline" }, null);

  expect(listUsageLines().at(-1)).toBe("usage unavailable: offline");
  const meters = [...usagePanel().querySelectorAll(".meter")];
  expect(meters.map((meter) => meter.className)).toEqual(["meter stale", "meter stale"]);
});

test("the reset times read again each minute, as the day changes", () => {
  const { socket, clock } = viewing();
  receive(socket, LIMITS, null);

  act(() => clock.advance(24 * 60 * 60_000));

  expect(listUsageLines()[0]).toBe("Session 50%  resets Fri 3:40pm");
});

test("the corner shows the session's total on All, and a role's spend on its tab", () => {
  viewing(SPENT);

  expect(corner()).toBe("session $2.00 · 0.50 credits");
  showTab("planner");
  expect(corner()).toBe("planner $0.42 · via experimenter $1.10 · $1.52");
  showTab("experimenter");
  expect(corner()).toBe("$1.10");
});

test("u on the planner tab opens the breakdown by role, and esc closes it", () => {
  viewing(SPENT);
  showTab("planner");

  press("u");

  const dialog = screen.getByRole("dialog", { name: SPENDING_TITLE });
  const text = dialog.querySelector(".why-text") as HTMLElement;
  expect(text.textContent).toBe(
    "planner: $0.42 itself\n  caused experimenter: $1.10\nexperimenter: $1.10 itself",
  );
  text.style.lineHeight = "20px";
  press("j");
  expect(text.scrollTop).toBe(20);
  press("k");
  expect(text.scrollTop).toBe(0);
  press("esc");
  expect(screen.queryByRole("dialog", { name: SPENDING_TITLE })).toBeNull();
});

test("u on the All tab does nothing", () => {
  viewing(SPENT);

  press("u");

  expect(screen.queryByRole("dialog", { name: SPENDING_TITLE })).toBeNull();
});

test("the usage panel's button shows only where u works, opens the breakdown, and Close closes it", () => {
  const { socket } = viewing();
  receive(socket, { type: "usage_changed", limits: [{ label: "Week", percent: 5 }] }, null);
  expect(findSpendingButton()).toBeNull();
  showTab("planner");
  expect(findSpendingButton()?.title).toBe("Usage by role (u)");
  expect(findSpendingButton()?.querySelector("kbd")?.textContent).toBe("u");

  fireEvent.click(findSpendingButton() as HTMLElement);

  const dialog = screen.getByRole("dialog", { name: SPENDING_TITLE });
  expect(within(dialog).getByText(NO_SPENDING)).toBeTruthy();
  fireEvent.click(within(dialog).getByRole("button", { name: "Close" }));
  expect(screen.queryByRole("dialog", { name: SPENDING_TITLE })).toBeNull();
});

test("a paused session shows in a banner over the composer why its run is paused and when it starts again", () => {
  const { socket } = viewing();
  expect(document.querySelector(".banner.paused")).toBeNull();

  receive(
    socket,
    {
      type: "session_state_changed",
      session: "s1",
      active: true,
      state: "running",
      viewers: 1,
      paused_until: local(16, 18, 1),
      paused_for: "usage_limit",
    },
    null,
  );

  expect(screen.getByText("run paused: usage limit on claude; starts again at 18:01")).toBeTruthy();
});
