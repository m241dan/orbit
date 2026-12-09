/** The app's conversation tabs: the strip, switching between tabs, marks, and hiding thinking. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { fakeDeps } from "../testing/fakes";
import { role, SHIPPED_TRIGGERS, WORKSPACE_ROLES } from "../testing/tabs";
import { App } from "./App";
import { startLink } from "./connect";

type Socket = () => ReturnType<typeof fakeDeps>["sockets"]["last"];

let seq = 0;

/** Have `socket` receive `payload`, an event of `session` on `workspace`. */
function receive(
  socket: Socket,
  payload: object,
  session: string | null = "s1",
  workspace: string | null = "w1",
): void {
  seq += 1;
  act(() => socket().receive({ seq, session, workspace, payload }));
}

/** The Catalog serving w1, with its session s1 and the workspace's `roles`. */
function catalog(roles: readonly object[] = WORKSPACE_ROLES): object {
  return {
    type: "catalog",
    agents: [],
    lanes: [],
    triggers: SHIPPED_TRIGGERS,
    workspaces: [
      {
        id: "w1",
        label: "mine",
        sessions: [{ id: "s1", name: "today", active: true }],
        agents: roles,
      },
    ],
  };
}

/** The app over fake sockets, welcomed, served w1 and shown the Snapshot of s1 with `payloads`. */
function viewing(...payloads: object[]): Socket {
  return viewingWith([], ...payloads);
}

/**
 * The app over fake sockets, welcomed, served w1 and shown, on attaching from no workspace, the
 * Snapshot of s1 with `agents` running and `payloads`.
 */
function viewingWith(agents: readonly object[], ...payloads: object[]): Socket {
  const fakes = fakeDeps();
  const start = () =>
    startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", fakes.deps, () => "h1");
  render(<App startLink={start} clock={fakes.clock} newId={() => "c1"} />);
  const socket = () => fakes.sockets.last;
  act(() => socket().open());
  receive(socket, { type: "welcome", command_id: "h1", server_version: "1.2" }, null, null);
  receive(socket, catalog(), null, null);
  fireEvent.keyDown(document.body, { key: "Enter" });
  fireEvent.keyDown(document.body, { key: "Enter" });
  snapshotWith(socket, agents, ...payloads);
  return socket;
}

/** Have `socket` receive a Snapshot of s1 whose transcript holds `payloads`. */
function snapshot(socket: Socket, ...payloads: object[]): void {
  snapshotWith(socket, [], ...payloads);
}

/** Have `socket` receive a Snapshot of s1 with `agents` running, whose transcript holds `payloads`. */
function snapshotWith(socket: Socket, agents: readonly object[], ...payloads: object[]): void {
  const transcript = payloads.map((payload, index) => ({ seq: index + 1, payload }));
  receive(socket, {
    type: "snapshot",
    session: { id: "s1", name: "today" },
    agents,
    busy: {},
    tasks: [],
    steps: [],
    transcript,
  });
}

const start = (id: string, agentRole: string) => ({
  type: "agent_started",
  agent_id: id,
  role: agentRole,
  task_id: "t1",
});
const lens = (id: string) => ({ ...start(id, "bugs-reviewer"), tab: "review" });
const said = (id: string, text: string, turn = "u1") => ({
  type: "assistant_message",
  agent_id: id,
  turn_id: turn,
  text,
});
const finished = (id: string, turn = "u1") => ({
  type: "turn_finished",
  agent_id: id,
  turn_id: turn,
  reason: "completed",
});
const prompt = { type: "message_sent", agent: "planner", command_id: "c", text: "Plan it" };

/** `tab`'s name, after `live` while it holds the running dot and before `unread` while it's unread. */
function describeMarks(tab: HTMLElement): string {
  const live = tab.querySelector(".live") === null ? [] : ["live"];
  const unread = tab.querySelector(".unread") === null ? [] : ["unread"];
  return [...live, tab.textContent ?? "", ...unread].join(" ");
}

/** The conversation's tab strip, apart from the right panel's tabs. */
function strip(): HTMLElement {
  return screen.getByRole("tablist", { name: "Tabs" });
}

/** The strip's tabs' names, with their dots, in order. */
function tabs(): string[] {
  return within(strip()).getAllByRole("tab").map(describeMarks);
}

/** The name of the tab selected, with its dots. */
function selected(): string {
  return describeMarks(within(strip()).getByRole("tab", { selected: true }));
}

/** The conversation window. */
function conversation(): HTMLElement {
  return screen.getByRole("region", { name: /^Conversation/ });
}

/** The conversation window's title. */
function title(): string {
  return within(conversation()).getByRole("heading", { level: 2 }).textContent ?? "";
}

/** The texts of the entries shown. */
function shown(): string[] {
  return within(within(conversation()).getByRole("list"))
    .queryAllByRole("listitem")
    .map((item) => item.textContent ?? "");
}

/** Press the key `key`, with `init`'s modifiers. */
function press(key: string, init: KeyboardEventInit = {}): void {
  act(() => {
    fireEvent.keyDown(document, { key, ...init });
  });
}

/** Show the tab named `name`. */
function showTabNamed(name: string): void {
  fireEvent.click(screen.getByRole("tab", { name }));
}

/** Whether an entry shown includes `text`; the working row's lines name no agent's words. */
function showing(text: string): boolean {
  return within(conversation())
    .queryAllByRole("listitem")
    .some((item) => item.textContent?.includes(text) === true);
}

const ALT_T = { code: "KeyT", altKey: true };

test("the strip reads All, the built-in roles, the triggers' tabs and the architect", () => {
  viewing();

  expect(tabs()).toEqual([
    "All",
    "planner",
    "experimenter",
    "coder",
    "review",
    "super-review",
    "knowledge-review",
    "overview",
    "architect",
  ]);
  expect(selected()).toBe("All");
  expect(title()).toBe("Conversation — today");
});

test("a coder's message shows under coder and All, not under planner", () => {
  viewing(prompt, start("agent-1", "coder"), said("agent-1", "Coded"));

  fireEvent.click(screen.getByRole("tab", { name: "coder" }));
  expect(shown().some((text) => text.includes("Coded"))).toBe(true);
  expect(shown().some((text) => text.includes("Plan it"))).toBe(false);
  expect(title()).toBe("Conversation · coder — today");

  fireEvent.click(screen.getByRole("tab", { name: "planner" }));
  expect(shown().some((text) => text.includes("Coded"))).toBe(false);
  expect(shown().some((text) => text.includes("Plan it"))).toBe(true);

  fireEvent.click(screen.getByRole("tab", { name: "All" }));
  expect(shown()).toHaveLength(3);
});

test("the working row shows the agents running under the tab shown, as the TUI's does", () => {
  const socket = viewing(start("agent-1", "coder"), lens("agent-2"));
  receive(socket, { type: "turn_started", agent_id: "agent-1", turn_id: "u1" });
  receive(socket, { type: "turn_started", agent_id: "agent-2", turn_id: "u2" });
  const working = () =>
    within(conversation())
      .queryByRole("list", { name: "Working" })
      ?.textContent?.match(/agent-\d/g) ?? [];
  expect(working()).toEqual(["agent-1", "agent-2"]);

  showTabNamed("coder");
  expect(working()).toEqual(["agent-1"]);

  showTabNamed("review");
  expect(working()).toEqual(["agent-2"]);

  showTabNamed("planner");
  expect(within(conversation()).queryByRole("list", { name: "Working" })).toBeNull();
});

test("a running coder marks coder, and its output marks it unread until it's viewed", () => {
  const socket = viewing();

  receive(socket, start("agent-1", "coder"));
  expect(tabs()).toContain("live coder");

  receive(socket, said("agent-1", "Coded"));
  expect(tabs()).toContain("live coder unread");

  fireEvent.click(screen.getByRole("tab", { name: "coder" }));
  expect(selected()).toBe("live coder");

  receive(socket, said("agent-1", "More"));
  expect(selected()).toBe("live coder");
});

test("a prompt sent while All shows leaves planner unmarked", () => {
  const socket = viewing();

  receive(socket, prompt);

  expect(tabs()).toContain("planner");
});

test("a coder starting and exiting leaves coder unmarked", () => {
  const socket = viewing();

  receive(socket, start("agent-1", "coder"));
  receive(socket, { type: "agent_exited", agent_id: "agent-1", reason: "finished" });

  expect(tabs()).toContain("coder");
});

test("a checker opens a tab of its own, which closes when it exits, showing All", () => {
  const socket = viewing();
  receive(socket, start("agent-1", "checker"));
  receive(socket, said("agent-1", "Checking"));
  fireEvent.click(screen.getByRole("tab", { name: "checker" }));
  expect(title()).toBe("Conversation · checker — today");

  receive(socket, { type: "agent_exited", agent_id: "agent-1", reason: "finished" });

  expect(tabs()).not.toContain("checker");
  expect(selected()).toBe("All");
  expect(shown().some((text) => text.includes("Checking"))).toBe(true);
});

test("tab and shift+tab cycle through the tabs, wrapping round", () => {
  viewing();

  press("Tab");
  expect(selected()).toBe("planner");
  press("Tab", { shiftKey: true });
  press("Tab", { shiftKey: true });
  expect(selected()).toBe("architect");
});

test("alt+t from coder goes to planner, then architect, then back to coder", () => {
  viewing();
  fireEvent.click(screen.getByRole("tab", { name: "coder" }));

  press("†", ALT_T);
  expect(selected()).toBe("planner");
  press("†", ALT_T);
  expect(selected()).toBe("architect");
  press("†", ALT_T);
  expect(selected()).toBe("coder");
});

test("t hides agents' dim messages and says so in the title; again shows them", () => {
  const socket = viewing(start("agent-1", "coder"), said("agent-1", "Answer"));
  receive(socket, said("agent-1", "Thinking", "u2"));

  press("t");
  expect(title()).toBe("Conversation · thinking hidden — today");
  expect(shown().some((text) => text.includes("Thinking"))).toBe(false);
  expect(shown().some((text) => text.includes("Answer"))).toBe(false);

  receive(socket, finished("agent-1", "u1"));
  expect(shown().some((text) => text.includes("Answer"))).toBe(true);

  press("t");
  expect(title()).toBe("Conversation — today");
  expect(shown().some((text) => text.includes("Thinking"))).toBe(true);
});

test("the tab keys do nothing while a picker is open", () => {
  viewing();
  press("w", { code: "KeyW", altKey: true });

  press("t");

  expect(title()).toBe("Conversation — today");
});

test("the pinned tabs follow the roles of the workspace the app is on", () => {
  const socket = viewing();

  receive(
    socket,
    catalog([role("planner", true, "planner"), role("designer", true, "d")]),
    null,
    null,
  );

  expect(tabs().at(-1)).toBe("designer");
});

test("a new snapshot clears the unread marks", () => {
  const socket = viewing();
  receive(socket, start("agent-1", "coder"));
  receive(socket, said("agent-1", "Coded"));

  snapshot(socket);

  expect(tabs()).toContain("coder");
});

/** Give `list` the scroll sizes of a list `scrollHeight` tall showing `clientHeight` of it. */
function sized(list: HTMLElement, clientHeight: number, scrollHeight: number): void {
  Object.defineProperty(list, "clientHeight", { configurable: true, value: clientHeight });
  Object.defineProperty(list, "scrollHeight", { configurable: true, value: scrollHeight });
}

test("each tab keeps its own scroll position", () => {
  viewing(prompt, start("agent-1", "coder"), said("agent-1", "Coded"));
  const list = within(conversation()).getByRole("list");
  sized(list, 100, 1000);
  list.scrollTop = 200;
  fireEvent.scroll(list);

  fireEvent.click(screen.getByRole("tab", { name: "coder" }));
  expect(list.scrollTop).toBe(1000);

  fireEvent.click(screen.getByRole("tab", { name: "All" }));
  expect(list.scrollTop).toBe(200);
});

test("a live review lens writes under review, opening no tab of its own", () => {
  const socket = viewing();

  receive(socket, lens("agent-1"));
  receive(socket, said("agent-1", "Reviewed"));

  expect(tabs().some((label) => label.includes("bugs-reviewer"))).toBe(false);
  showTabNamed("review");
  expect(showing("Reviewed")).toBe(true);
});

test("a live architect writes under architect, opening no tab of its own", () => {
  const socket = viewing();

  receive(socket, start("agent-1", "architect"));
  receive(socket, said("agent-1", "Designed"));

  expect(tabs().filter((label) => label.includes("architect"))).toHaveLength(1);
  showTabNamed("architect");
  expect(showing("Designed")).toBe(true);
});

test("a snapshot's running lens sits under review on attaching from no workspace", () => {
  const running = { agent_id: "agent-1", role: "bugs-reviewer", tab: "review", task_id: "t1" };
  viewingWith([running], said("agent-1", "Reviewing"));

  expect(tabs().some((label) => label.includes("bugs-reviewer"))).toBe(false);
  showTabNamed("review");
  expect(showing("Reviewing")).toBe(true);
});

test("a snapshot's architect sits under architect on attaching from no workspace", () => {
  const running = { agent_id: "agent-1", role: "architect", tab: null, task_id: "t1" };
  viewingWith([running], start("agent-1", "architect"), said("agent-1", "Designing"));

  expect(tabs().filter((label) => label.includes("architect"))).toHaveLength(1);
  showTabNamed("architect");
  expect(showing("Designing")).toBe(true);
});
