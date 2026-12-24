import type { CommandEnvelope } from "../protocol";
import { type AppEvent, type AppState, INITIAL_STATE } from "../state/app";
import { type Entry, NO_CONVERSATION } from "../state/conversation";
import { NOWHERE } from "../state/place";
import { markEntry, NO_BROWSING } from "../view/browsing";
import type { ToolCall } from "../view/toolCalls";
import type { Binding } from "./bindings";
import { CLOSE_DETAIL_KEY, ConversationBrowsing } from "./conversation-keys";
import { CommandDesk } from "./desk";

const FIELDS = {
  seq: null,
  parts: null,
  agent: null,
  turn: null,
  scope: "all" as const,
  speaker: null,
  call: null,
  tab: null,
  task: null,
};

function entry(id: number, text: string): Entry {
  return { id, text, kind: "agent", action: "toggle", ...FIELDS };
}

function called(id: number, name: string, kind: ToolCall["kind"]): Entry {
  const call = {
    callId: `k${id}`,
    name,
    summary: "",
    args: {},
    status: "passed",
    output: "ok",
    kind,
  } as const;
  const shown = { ...FIELDS, agent: "agent-3", call };
  return {
    id,
    text: name,
    kind: kind === "tool" ? "tool" : "request",
    action: "inspect",
    ...shown,
  };
}

const VIEWING: AppState = {
  ...INITIAL_STATE,
  place: { ...NOWHERE, workspace: "w1", session: "s1" },
  conversation: { ...NO_CONVERSATION, entries: [entry(1, "one"), entry(2, "two")] },
  paging: { kind: "more", session: "s1", oldest: 101 },
};

function marking(id: number): AppState {
  return { ...VIEWING, browsing: markEntry(NO_BROWSING, null, id) };
}

function browsingOver(state: AppState = VIEWING) {
  const held = { state };
  const sent: CommandEnvelope[] = [];
  const events: AppEvent[] = [];
  const desk = new CommandDesk({
    send: (envelope) => sent.push(envelope),
    newId: () => `c${sent.length + 1}`,
    spot: () => ({ workspace: "w1", session: "s1" }),
    show: () => {},
  });
  const browsing = new ConversationBrowsing({
    desk,
    dispatch: (event) => events.push(event),
    read: () => held.state,
  });
  const refuse = () =>
    desk.answer({ type: "command_refused", command_id: "c1", code: "internal", message: "locked" });
  return { browsing, sent, events, refuse, held };
}

function listKeys(bindings: readonly Binding[]): string[] {
  return bindings.map((binding) => binding.key);
}

function press(bindings: readonly Binding[], key: string): void {
  const binding = bindings.find((each) => each.key === key);
  if (binding === undefined) {
    throw new Error(`Nothing binds ${key}.`);
  }
  binding.run();
}

test("the conversation binds enter, esc, j and k with the arrows, marked or not", () => {
  expect(listKeys(browsingOver().browsing.keys())).toEqual([
    "enter",
    "esc",
    "j",
    "down",
    "k",
    "up",
  ]);
  expect(listKeys(browsingOver(marking(2)).browsing.keys())).toEqual([
    "enter",
    "esc",
    "j",
    "down",
    "k",
    "up",
  ]);
});

test("the key the inspector's close button names is the one the conversation closes it with", () => {
  const { browsing } = browsingOver();

  expect(browsing.keys().map(({ key, description }) => [key, description])).toContainEqual([
    CLOSE_DETAIL_KEY,
    "Close the detail pane, or clear the mark",
  ]);
});

test("k with nothing marked marks the newest entry rather than asking for earlier ones", () => {
  const { browsing, sent, events } = browsingOver();

  press(browsing.keys(), "k");

  expect(events).toEqual([{ kind: "markMoved", by: -1 }]);
  expect(sent).toEqual([]);
});

test("the keys tell the state what the user pressed", () => {
  const { browsing, events } = browsingOver(marking(2));
  const keys = browsing.keys();

  for (const key of ["enter", "esc", "j", "down", "k", "up"]) {
    press(keys, key);
  }

  expect(events).toEqual([
    { kind: "conversationEntered" },
    { kind: "conversationEscaped" },
    { kind: "markMoved", by: 1 },
    { kind: "markMoved", by: 1 },
    { kind: "markMoved", by: -1 },
    { kind: "markMoved", by: -1 },
  ]);
});

test("k on the first entry asks for the page before the oldest event shown", () => {
  const { browsing, sent, events } = browsingOver(marking(1));

  press(browsing.keys(), "k");

  expect(events).toEqual([{ kind: "earlierAsked", role: null }]);
  expect(sent.map((envelope) => envelope.payload)).toEqual([
    { type: "history", session: "s1", before_seq: 101, limit: 200 },
  ]);
});

test("k on a group's first drawn call asks for earlier entries when a request opens the group", () => {
  const entries = [called(1, "report_progress", "request"), called(2, "Read", "tool")];
  const state = {
    ...VIEWING,
    conversation: { ...NO_CONVERSATION, entries },
    browsing: markEntry(NO_BROWSING, null, 2),
  };
  const { browsing, sent, events } = browsingOver(state);

  press(browsing.keys(), "k");

  expect(events).toEqual([{ kind: "earlierAsked", role: null }]);
  expect(sent.map((envelope) => envelope.payload)).toEqual([
    { type: "history", session: "s1", before_seq: 101, limit: 200 },
  ]);
});

test("k in a tab showing no entries asks for its earlier page", () => {
  const { browsing, sent, events } = browsingOver({ ...VIEWING, conversation: NO_CONVERSATION });

  press(browsing.keys(), "k");

  expect(events).toEqual([{ kind: "earlierAsked", role: null }]);
  expect(sent.map((envelope) => envelope.payload)).toEqual([
    { type: "history", session: "s1", before_seq: 101, limit: 200 },
  ]);
});

test("a refused page tells the state why", () => {
  const { browsing, events, refuse } = browsingOver();
  browsing.earlier("key");

  refuse();

  expect(events).toEqual([
    { kind: "earlierAsked", role: null },
    { kind: "earlierRefused", role: null, why: "locked", generation: 0 },
  ]);
});

test("filling asks for a page of each conversational role whose tab shows nothing", () => {
  const { browsing, sent, events } = browsingOver({
    ...VIEWING,
    rolePaging: { planner: { kind: "more", session: "s1", oldest: 101 } },
  });

  browsing.fill();

  expect(events).toEqual([{ kind: "earlierAsked", role: "planner" }]);
  expect(sent.map((envelope) => envelope.payload)).toEqual([
    { type: "history", session: "s1", before_seq: 101, limit: 200, role: "planner" },
  ]);
});

test("filling asks for nothing when no role's paging may ask", () => {
  const { browsing, sent } = browsingOver();

  browsing.fill();

  expect(sent).toEqual([]);
});

test("a role's page asked before a Snapshot isn't superseded by one asked after it", () => {
  const asking: AppState = {
    ...VIEWING,
    rolePaging: { planner: { kind: "more", session: "s1", oldest: 101 } },
  };
  const { browsing, events, refuse, held } = browsingOver(asking);
  browsing.fill();
  held.state = { ...asking, conversation: { ...asking.conversation, generation: 1 } };
  browsing.fill();

  refuse();

  expect(events.at(-1)).toEqual({
    kind: "earlierRefused",
    role: "planner",
    why: "locked",
    generation: 0,
  });
});

test("nothing is asked while a page loads", () => {
  const { browsing, sent, events } = browsingOver({
    ...VIEWING,
    paging: { kind: "loading", session: "s1", oldest: 101 },
  });

  browsing.earlier("key");

  expect(sent).toEqual([]);
  expect(events).toEqual([]);
});

test("clicks mark an entry, collapse one and collapse a group", () => {
  const { browsing, events } = browsingOver();

  browsing.mark(2);
  browsing.toggle(2);
  browsing.toggleGroup(3);

  expect(events).toEqual([
    { kind: "entryMarked", id: 2 },
    { kind: "entryToggled", id: 2 },
    { kind: "groupToggled", id: 3 },
  ]);
});
