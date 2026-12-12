/** Moving through the app's conversation by key: marks, collapsing, holding, and paging back. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import type { AgentEntry } from "../protocol";
import { type FakeClock, type FakeSocket, fakeDeps } from "../testing/fakes";
import { role, WORKSPACE_ROLES } from "../testing/tabs";
import { App } from "./App";
import { startLink } from "./connect";

type Socket = () => FakeSocket;

let seq = 1000;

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

/** `payloads` in envelopes of s1, their seqs counting from `first`. */
function envelopes(first: number, payloads: readonly object[]): object[] {
  return payloads.map((payload, index) => ({ seq: first + index, session: "s1", payload }));
}

/**
 * The app over fake sockets, welcomed, served w1 with its roles, and shown the Snapshot of s1
 * whose transcript holds `payloads`, from seq 101.
 */
function viewing(...payloads: object[]): Socket {
  return viewingWith(WORKSPACE_ROLES, envelopes(101, payloads));
}

/** The Snapshot of s1 whose transcript holds `transcript`. */
function buildSnapshot(transcript: readonly object[]): object {
  return {
    type: "snapshot",
    session: { id: "s1", name: "today" },
    agents: [],
    busy: {},
    tasks: [],
    steps: [],
    transcript,
  };
}

/**
 * The app over fake sockets, welcomed, served w1 with the roles `agents`, and shown the Snapshot
 * of s1 whose transcript holds `transcript`.
 */
function viewingWith(agents: readonly AgentEntry[], transcript: readonly object[]): Socket {
  return openViewing(agents, transcript).socket;
}

/** `viewingWith`'s app, its sockets and the clock they reconnect by. */
function openViewing(
  agents: readonly AgentEntry[],
  transcript: readonly object[],
): { socket: Socket; clock: FakeClock } {
  const fakes = fakeDeps();
  const start = () =>
    startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", fakes.deps, () => "h1");
  let count = 0;
  const newId = () => {
    count += 1;
    return `c${count}`;
  };
  render(<App startLink={start} clock={fakes.clock} newId={newId} />);
  const socket = () => fakes.sockets.last;
  act(() => socket().open());
  receive(socket, { type: "welcome", command_id: "h1", server_version: "1.2" }, null, null);
  receive(
    socket,
    {
      type: "catalog",
      agents: [],
      lanes: [],
      triggers: [],
      workspaces: [
        {
          id: "w1",
          label: "mine",
          sessions: [{ id: "s1", name: "today", active: true }],
          agents,
        },
      ],
    },
    null,
    null,
  );
  fireEvent.keyDown(document.body, { key: "Enter" });
  fireEvent.keyDown(document.body, { key: "Enter" });
  receive(socket, buildSnapshot(transcript));
  return { socket, clock: fakes.clock };
}

const notice = (message: string) => ({ type: "notice", message });
const said = (text: string, turn: string | null = null) => ({
  type: "assistant_message",
  agent_id: "agent-3",
  turn_id: turn ?? "u1",
  text,
});
const started = { type: "agent_started", agent_id: "agent-3", role: "coder", task_id: "t1" };
const finished = { type: "turn_finished", agent_id: "agent-3", turn_id: "u1", reason: "completed" };

/** Press the key `key`, with `init`'s modifiers. */
function press(key: string, init: KeyboardEventInit = {}): void {
  act(() => {
    fireEvent.keyDown(document, { key, ...init });
  });
}

/** The conversation window. */
function conversation(): HTMLElement {
  return screen.getByRole("region", { name: /^Conversation/ });
}

/** The entries shown. */
function items(): HTMLElement[] {
  return within(within(conversation()).getByRole("list")).queryAllByRole("listitem");
}

/** The text of the entry marked, if any. */
function findMarked(): string | null {
  const item = items().find((each) => each.getAttribute("aria-current") === "true");
  return item?.textContent ?? null;
}

/**
 * The History commands of the unfiltered paging sent on `socket`, with their command ids, leaving
 * out those asking for a role's events, as each Snapshot does for an empty role's tab.
 */
function histories(socket: Socket): object[] {
  return socket()
    .commands()
    .filter((envelope) => envelope.payload.type === "history" && !("role" in envelope.payload))
    .map((envelope) => ({ id: envelope.command_id, ...envelope.payload }));
}

/** The note at the top of the conversation, if any. */
function note(): string | null {
  return within(conversation()).queryByRole("status")?.textContent ?? null;
}

test("enter marks the last entry, and k moves the mark up", () => {
  viewing(notice("one"), notice("two"), notice("three"));
  expect(findMarked()).toBeNull();

  press("Enter");
  expect(findMarked()).toBe("three");

  press("k");
  expect(findMarked()).toBe("two");
  press("j");
  expect(findMarked()).toBe("three");
});

test("enter on a message of five lines collapses it to its first line, and expands it again", () => {
  viewing(started, said("first\nsecond\nthird\nfourth\nfifth"), finished);
  press("Enter");
  press("k");

  press("Enter");
  const message = items()[1] as HTMLElement;
  expect(within(message).getByRole("button", { expanded: false }).textContent).toBe(
    "first (+4 lines)",
  );
  expect(message.textContent).not.toContain("fifth");

  press("Enter");
  expect(
    within(items()[1] as HTMLElement)
      .getByRole("button", { expanded: true })
      .getAttribute("aria-label"),
  ).toBe("Collapse");
  expect(items()[1]?.textContent).toContain("fifth");
});

test("a one-line entry has no collapse marker, and enter on it changes nothing", () => {
  viewing(notice("alone"));
  press("Enter");

  press("Enter");

  expect(within(items()[0] as HTMLElement).queryByRole("button")).toBeNull();
  expect(findMarked()).toBe("alone");
});

test("enter on a tool call does nothing until the detail pane lands", () => {
  viewing(started, {
    type: "tool_call_started",
    agent_id: "agent-3",
    turn_id: "u1",
    call_id: "k1",
    name: "Bash",
    arguments: { command: "ls" },
  });
  press("Enter");
  const call = () => within(conversation()).getByRole("option");
  const before = call().textContent;

  press("Enter");

  expect(call().textContent).toBe(before);
  expect(within(call()).queryByRole("button")).toBeNull();
});

/** Give the conversation's list the scroll sizes of a list `scrollHeight` tall. */
function sized(scrollHeight: number): HTMLElement {
  const list = within(conversation()).getByRole("list");
  Object.defineProperty(list, "clientHeight", { configurable: true, value: 100 });
  Object.defineProperty(list, "scrollHeight", { configurable: true, value: scrollHeight });
  return list;
}

test("esc holds the mark: new output moves neither the view nor the mark, and enter resumes there", () => {
  const socket = viewing(notice("one"), notice("two"));
  const list = sized(1000);
  press("Enter");
  press("k");
  list.scrollTop = 300;

  press("Escape");
  receive(socket, notice("three"));

  expect(list.scrollTop).toBe(300);
  expect(findMarked()).toBe("one");
  press("Enter");
  press("j");
  expect(findMarked()).toBe("two");
});

test("esc again lets go of the mark, and the view follows new output", () => {
  const socket = viewing(notice("one"), notice("two"));
  const list = sized(1000);
  press("Enter");
  press("Escape");

  press("Escape");
  expect(findMarked()).toBeNull();
  sized(1200);
  receive(socket, notice("three"));

  expect(list.scrollTop).toBe(1200);
});

test("j and k do nothing while the conversation isn't active", () => {
  viewing(notice("one"), notice("two"));
  press("Enter");
  press("Escape");

  press("k");

  expect(findMarked()).toBe("two");
});

test("each tab keeps its own mark across switches", () => {
  viewing(started, said("coding"), finished, notice("all"));
  press("Enter");
  expect(findMarked()).toBe("all");

  fireEvent.click(screen.getByRole("tab", { name: "coder" }));
  press("Enter");
  press("k");
  expect(findMarked()).toBe("agent-3codercoding");
  press("Escape");

  fireEvent.click(screen.getByRole("tab", { name: "All" }));
  expect(findMarked()).toBe("all");
  fireEvent.click(screen.getByRole("tab", { name: "coder" }));
  expect(findMarked()).toBe("agent-3codercoding");
});

test("switching tabs leaves the conversation, so j and k wait for enter", () => {
  viewing(notice("one"), notice("two"));
  press("Enter");

  press("t", { code: "KeyT", altKey: true });
  fireEvent.click(screen.getByRole("tab", { name: "All" }));
  press("k");

  expect(findMarked()).toBe("two");
});

test("tab shows no other tab while the conversation is active, as the TUI's", () => {
  viewing(notice("one"), notice("two"));
  press("Enter");

  press("Tab");
  press("k");

  const strip = screen.getByRole("tablist", { name: "Tabs" });
  expect(within(strip).getByRole("tab", { selected: true }).textContent).toBe("All");
  expect(findMarked()).toBe("one");
});

test("clicking an entry marks it, and clicking its marker collapses it", () => {
  viewing(notice("one"), started, said("first\nsecond"), finished);

  fireEvent.click(within(items()[0] as HTMLElement).getByText("one"));
  expect(findMarked()).toBe("one");
  press("j");
  expect(findMarked()).toBe("agent-3 (coder) started");

  fireEvent.click(within(items()[2] as HTMLElement).getByRole("button", { expanded: true }));
  expect(within(items()[2] as HTMLElement).getByRole("button").textContent).toBe("first (+1 line)");
});

test("the conversation is outlined as the window selected", () => {
  viewing();

  fireEvent.click(conversation());

  expect(conversation().className).toBe("conversation selected");
});

test("k on the first entry asks for the history before it, and shows that it loads", () => {
  const socket = viewing(notice("one"), notice("two"));
  press("Enter");
  press("k");

  press("k");

  expect(histories(socket)).toEqual([
    { id: "c6", type: "history", session: "s1", before_seq: 101, limit: 200 },
  ]);
  expect(note()).toBe("Loading earlier messages…");
  press("k");
  expect(histories(socket)).toHaveLength(1);
});

test("the page shows above the entries as the feed made them, the mark staying on its entry", () => {
  const socket = viewing(notice("one"));
  press("Enter");
  press("k");

  receive(socket, {
    type: "history_page",
    session: "s1",
    more: true,
    events: envelopes(51, [notice("earlier"), started, said("hello\nthere")]),
  });

  expect(note()).toBeNull();
  expect(items().map((item) => item.textContent)).toEqual([
    "earlier",
    "agent-3 (coder) started",
    "agent-3hello\nthere",
    "one",
  ]);
  expect(findMarked()).toBe("one");
  press("k");
  expect(findMarked()).toBe("agent-3hello\nthere");
});

test("the next page asks from the oldest event shown, and the last asks no more", () => {
  const socket = viewing(notice("one"));
  press("Enter");
  press("k");
  receive(socket, {
    type: "history_page",
    session: "s1",
    more: true,
    events: envelopes(51, [notice("earlier")]),
  });
  press("k");
  press("k");
  receive(socket, {
    type: "history_page",
    session: "s1",
    more: false,
    events: envelopes(11, [notice("first")]),
  });

  press("k");
  press("k");

  expect(histories(socket).map((sent) => (sent as { before_seq: number }).before_seq)).toEqual([
    101, 51,
  ]);
  expect(findMarked()).toBe("first");
});

test("a last page saying earlier events were trimmed says so, until a new snapshot", () => {
  const socket = viewing(notice("one"));
  press("Enter");
  press("k");
  receive(socket, {
    type: "history_page",
    session: "s1",
    more: false,
    trimmed: true,
    events: envelopes(51, [notice("earlier")]),
  });

  expect(note()).toBe("Older events were removed (session_log_mb)");
  press("k");
  press("k");
  expect(histories(socket)).toHaveLength(1);

  receive(socket, {
    type: "snapshot",
    session: { id: "s1", name: "today" },
    agents: [],
    busy: {},
    tasks: [],
    steps: [],
    transcript: envelopes(101, [notice("one")]),
  });
  expect(note()).toBeNull();
});

test("a page not asked for is ignored", () => {
  const socket = viewing(notice("one"));

  receive(socket, {
    type: "history_page",
    session: "s1",
    more: false,
    events: envelopes(51, [notice("earlier")]),
  });

  expect(items()).toHaveLength(1);
});

test("a refused History shows its reason, and k asks again", () => {
  const socket = viewing(notice("one"));
  press("Enter");
  press("k");

  refuseHistory(socket, findLatestHistoryId(socket));

  expect(note()).toBe("database locked");
  press("k");
  expect(histories(socket)).toHaveLength(2);
  expect(note()).toBe("Loading earlier messages…");
});

test("scrolling to the top with the mouse asks for the history once per page", () => {
  const socket = viewing(notice("one"));
  const list = sized(1000);
  list.scrollTop = 500;
  fireEvent.scroll(list);

  list.scrollTop = 0;
  fireEvent.scroll(list);
  list.scrollTop = 10;
  fireEvent.scroll(list);
  list.scrollTop = 0;
  fireEvent.scroll(list);

  expect(histories(socket)).toHaveLength(1);
});

test("hiding thinking with the mark on a dim message moves it to the entry before", () => {
  viewing(notice("before"), started, said("pondering"));
  press("Enter");
  expect(findMarked()).toContain("pondering");

  press("t");

  expect(findMarked()).toBe("agent-3 (coder) started");
});

test("a new snapshot lets go of the marks", () => {
  const socket = viewing(notice("one"));
  press("Enter");

  receive(socket, {
    type: "snapshot",
    session: { id: "s1", name: "today" },
    agents: [],
    busy: {},
    tasks: [],
    steps: [],
    transcript: envelopes(101, [notice("one")]),
  });

  expect(findMarked()).toBeNull();
});

const asked = (text: string) => ({ type: "message_sent", agent: "planner", text });

/** The History commands sent on `socket`, without their command ids. */
function listAsked(socket: Socket): object[] {
  return socket()
    .commands()
    .map((envelope) => envelope.payload)
    .filter((payload) => payload.type === "history");
}

/** The History commands sent on `socket` asking for `role`'s events, or unfiltered for `null`. */
function filterAsked(socket: Socket, role: string | null): object[] {
  return listAsked(socket).filter((payload) => ("role" in payload ? payload.role : null) === role);
}

/** The command id of the first History sent on `socket` asking for `role`'s events. */
function findHistoryId(socket: Socket, role: string): string {
  const asked = socket()
    .commands()
    .find((envelope) => envelope.payload.type === "history" && envelope.payload.role === role);
  if (asked === undefined) {
    throw new Error(`No History of ${role} was sent.`);
  }
  return asked.command_id;
}

/** Show the tab named `name`, and enter the conversation there. */
function enterTab(name: string): void {
  fireEvent.click(screen.getByRole("tab", { name }));
  press("Enter");
}

/** The texts of the entries shown. */
function texts(): (string | null)[] {
  return items().map((item) => item.textContent);
}

/** Have `socket` receive the planner's page of `payloads`, from seq `first`, with `fields`. */
function receivePlannerPage(
  socket: Socket,
  first: number,
  payloads: readonly object[],
  fields: object = {},
): void {
  receive(socket, {
    type: "history_page",
    session: "s1",
    role: "planner",
    more: true,
    events: envelopes(first, payloads),
    ...fields,
  });
}

test("a Snapshot asks for each empty conversational role's page before the oldest event held", () => {
  const socket = viewing(notice("one"), notice("two"));
  enterTab("planner");

  press("k");

  expect(listAsked(socket)).toEqual([
    { type: "history", session: "s1", before_seq: 101, limit: 200, role: "planner" },
    { type: "history", session: "s1", before_seq: 101, limit: 200, role: "architect" },
  ]);
  expect(note()).toBe("Loading earlier messages…");
  fireEvent.click(screen.getByRole("tab", { name: "All" }));
  expect(note()).toBeNull();
});

test("k in the planner's empty tab asks again once its page was refused", () => {
  const socket = viewing(notice("one"));
  refuseHistory(socket, findHistoryId(socket, "planner"));
  enterTab("planner");
  expect(note()).toBe("database locked");

  press("k");

  expect(filterAsked(socket, "planner")).toEqual([
    { type: "history", session: "s1", before_seq: 101, limit: 200, role: "planner" },
    { type: "history", session: "s1", before_seq: 101, limit: 200, role: "planner" },
  ]);
  expect(note()).toBe("Loading earlier messages…");
});

test("the planner's page shows under its tab alone, and k on its first asks from it", () => {
  const socket = viewing(notice("one"));
  enterTab("planner");
  press("k");

  receivePlannerPage(socket, 51, [asked("a"), asked("b"), asked("c")]);

  expect(texts()).toHaveLength(3);
  expect(note()).toBeNull();
  fireEvent.click(within(items()[0] as HTMLElement).getByText("a"));
  press("k");
  expect(listAsked(socket).at(-1)).toEqual({
    type: "history",
    session: "s1",
    before_seq: 51,
    limit: 200,
    role: "planner",
  });
  fireEvent.click(screen.getByRole("tab", { name: "All" }));
  expect(texts()).toEqual(["one"]);
});

test("k on the planner's first entry asks from it, not from an earlier event All shows", () => {
  const socket = viewing(notice("one"), asked("two"));
  enterTab("planner");

  press("k");

  expect(filterAsked(socket, "planner")).toEqual([
    { type: "history", session: "s1", before_seq: 102, limit: 200, role: "planner" },
  ]);
});

test("a planner page with no planner entries moves the next k back past it", () => {
  const socket = viewing(notice("one"));
  enterTab("planner");
  press("k");

  receivePlannerPage(socket, 50, [notice("unfiltered")]);
  press("k");

  expect(listAsked(socket).at(-1)).toEqual({
    type: "history",
    session: "s1",
    before_seq: 50,
    limit: 200,
    role: "planner",
  });
});

test("the planner's last page says it has no earlier messages, and k asks no more", () => {
  const socket = viewing(notice("one"));
  enterTab("planner");
  press("k");

  receivePlannerPage(socket, 51, [], { more: false });

  expect(note()).toBe("No earlier planner messages");
  press("k");
  expect(filterAsked(socket, "planner")).toHaveLength(1);
});

test("the planner's last page saying earlier events were trimmed says so", () => {
  const socket = viewing(notice("one"));
  enterTab("planner");
  press("k");

  receivePlannerPage(socket, 51, [asked("a")], { more: false, trimmed: true });

  expect(note()).toBe("Older events were removed (session_log_mb)");
});

test("k on the first entry of the coder's tab asks for the unfiltered page", () => {
  const socket = viewing(started, said("coding"), finished);
  enterTab("coder");
  press("k");
  press("k");

  press("k");

  expect(filterAsked(socket, null)).toEqual([
    { type: "history", session: "s1", before_seq: 101, limit: 200 },
  ]);
});

test("a page for a role not loading is ignored, and a refusal shows in its own tab alone", () => {
  const socket = viewing(notice("one"), asked("two"));
  receivePlannerPage(socket, 51, [asked("a")]);
  expect(texts()).toEqual(["one", "two"]);

  enterTab("planner");
  press("k");
  refuseHistory(socket, findHistoryId(socket, "planner"));

  expect(note()).toBe("database locked");
  fireEvent.click(screen.getByRole("tab", { name: "All" }));
  expect(note()).toBeNull();
});

test("a new snapshot starts the planner's paging afresh, dropping its page's entries", () => {
  const socket = viewing(notice("one"));
  enterTab("planner");
  press("k");
  receivePlannerPage(socket, 51, [asked("a")], { more: false });

  receive(socket, {
    type: "snapshot",
    session: { id: "s1", name: "today" },
    agents: [],
    busy: {},
    tasks: [],
    steps: [],
    transcript: envelopes(101, [notice("one")]),
  });

  expect(texts()).toEqual([]);
  expect(note()).toBe("Loading earlier messages…");
  expect(filterAsked(socket, "planner")).toHaveLength(2);
});

/** Have `socket` receive the refusal of the command `id`, saying "database locked". */
function refuseHistory(socket: Socket, id: string): void {
  const message = "database locked";
  receive(
    socket,
    { type: "command_refused", command_id: id, code: "internal", message },
    null,
    null,
  );
}

/** The command id of the latest History sent on `socket`. */
function findLatestHistoryId(socket: Socket): string {
  const latest = histories(socket).at(-1) as { id: string } | undefined;
  if (latest === undefined) {
    throw new Error("No History was sent.");
  }
  return latest.id;
}

test("a refused unfiltered page shows under All though a planner page was asked after it", () => {
  const socket = viewing(notice("one"));
  press("Enter");
  press("k");
  const unfiltered = findLatestHistoryId(socket);
  enterTab("planner");
  press("k");

  refuseHistory(socket, unfiltered);
  receivePlannerPage(socket, 51, [asked("a")]);

  expect(texts()).toEqual(["a"]);
  fireEvent.click(screen.getByRole("tab", { name: "All" }));
  expect(note()).toBe("database locked");
  press("Enter");
  press("k");
  expect(listAsked(socket).at(-1)).toEqual({
    type: "history",
    session: "s1",
    before_seq: 101,
    limit: 200,
  });
});

test("a refused planner page shows under its tab though an unfiltered page was asked after it", () => {
  const socket = viewing(notice("one"));
  enterTab("planner");
  const planner = findHistoryId(socket, "planner");
  fireEvent.click(screen.getByRole("tab", { name: "All" }));
  press("Enter");
  press("k");

  refuseHistory(socket, planner);

  expect(note()).toBe("Loading earlier messages…");
  fireEvent.click(screen.getByRole("tab", { name: "planner" }));
  expect(note()).toBe("database locked");
});

/** A workspace's roles: the planner and the experimenter conversational, then the coder. */
const FILLED_ROLES: readonly AgentEntry[] = [
  role("planner", true, "planner"),
  role("experimenter", true),
  role("coder"),
];

const CODING = [started, said("coding"), finished];

/** A role's page of s1 asked for after a Snapshot. */
function buildFill(role: string): object {
  return { type: "history", session: "s1", before_seq: 700, limit: 200, role };
}

test("a Snapshot of coder events alone asks for each conversational role's page, once", () => {
  const socket = viewingWith(FILLED_ROLES, envelopes(700, CODING));

  receive(socket, notice("later"));

  expect(listAsked(socket)).toEqual([buildFill("planner"), buildFill("experimenter")]);
});

test("a Snapshot holding a planner message asks for the experimenter's page alone", () => {
  const socket = viewingWith(FILLED_ROLES, envelopes(700, [...CODING, asked("plan")]));

  expect(listAsked(socket)).toEqual([buildFill("experimenter")]);
});

test("a Snapshot of an empty transcript asks for no role's page", () => {
  const socket = viewingWith(FILLED_ROLES, []);

  expect(listAsked(socket)).toEqual([]);
});

test("the planner's page shows in its tab without a key pressed", () => {
  const socket = viewingWith(FILLED_ROLES, envelopes(700, CODING));

  receivePlannerPage(socket, 51, [asked("earlier plan")], { more: false });

  fireEvent.click(screen.getByRole("tab", { name: "planner" }));
  expect(texts()).toEqual(["earlier plan"]);
});

test("the planner's empty last page says it has no earlier messages", () => {
  const socket = viewingWith(FILLED_ROLES, envelopes(700, CODING));

  receivePlannerPage(socket, 51, [], { more: false });

  fireEvent.click(screen.getByRole("tab", { name: "planner" }));
  expect(texts()).toEqual([]);
  expect(note()).toBe("No earlier planner messages");
});

test("a second Snapshot while the planner's page loads ignores that page and asks again", () => {
  const socket = viewingWith(FILLED_ROLES, envelopes(700, CODING));

  receive(socket, buildSnapshot(envelopes(800, CODING)));
  receivePlannerPage(socket, 51, [asked("late")], { more: false });

  fireEvent.click(screen.getByRole("tab", { name: "planner" }));
  expect(texts()).toEqual([]);
  expect(note()).toBe("Loading earlier messages…");
  expect(filterAsked(socket, "planner")).toEqual([
    buildFill("planner"),
    { ...buildFill("planner"), before_seq: 800 },
  ]);
  receivePlannerPage(socket, 61, [asked("current")], { more: false });
  expect(texts()).toEqual(["current"]);
});

test("a refusal of the planner's page asked before a second Snapshot leaves the new one loading", () => {
  const socket = viewingWith(FILLED_ROLES, envelopes(700, CODING));
  const first = findHistoryId(socket, "planner");

  receive(socket, buildSnapshot(envelopes(800, CODING)));
  refuseHistory(socket, first);

  fireEvent.click(screen.getByRole("tab", { name: "planner" }));
  expect(note()).toBe("Loading earlier messages…");
  receivePlannerPage(socket, 61, [asked("current")], { more: false });
  expect(texts()).toEqual(["current"]);
});

test("a planner page asked before the link dropped leaves the page asked after the re-Attach shown", () => {
  const { socket, clock } = openViewing(FILLED_ROLES, envelopes(700, CODING));

  act(() => socket().closeWith(1006));
  act(() => clock.runNext());
  act(() => socket().open());
  receive(socket, { type: "welcome", command_id: "h1", server_version: "1.2" }, null, null);
  receive(socket, buildSnapshot(envelopes(700, CODING)));
  receivePlannerPage(socket, 51, [asked("earlier plan")], { more: false });

  fireEvent.click(screen.getByRole("tab", { name: "planner" }));
  expect(filterAsked(socket, "planner")).toEqual([buildFill("planner")]);
  expect(texts()).toEqual(["earlier plan"]);
  expect(note()).not.toBe("Loading earlier messages…");
});
