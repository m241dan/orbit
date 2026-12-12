/** Moving through the conversation: its keys, clicks, and asking for earlier entries. */

import type { CommandEnvelope } from "../protocol";
import { type AppEvent, type AppState, INITIAL_STATE } from "../state/app";
import { type Entry, NO_CONVERSATION } from "../state/conversation";
import { NOWHERE } from "../state/place";
import { markEntry, NO_BROWSING } from "../view/browsing";
import type { CallKind } from "../view/toolCalls";
import type { Binding } from "./bindings";
import { ConversationBrowsing } from "./conversation-keys";
import { CommandDesk } from "./desk";

const FIELDS = {
  seq: null,
  parts: null,
  agent: null,
  turn: null,
  scope: "all" as const,
  speaker: null,
  spinner: null,
  call: null,
  tab: null,
  task: null,
};

/** An entry `id` saying `text`. */
function entry(id: number, text: string): Entry {
  return { id, text, kind: "agent", action: "toggle", ...FIELDS };
}

/** An entry `id` showing agent-3's finished call of `name`, a tool's or a request to orbit. */
function called(id: number, name: string, kind: CallKind): Entry {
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

/** `VIEWING`, active, marking the entry `id`. */
function marking(id: number): AppState {
  return { ...VIEWING, browsing: markEntry(NO_BROWSING, null, id) };
}

/**
 * Moving through the conversation over a desk over a fake link, recording what's sent, and what
 * refuses the first command sent.
 */
function browsingOver() {
  const sent: CommandEnvelope[] = [];
  const events: AppEvent[] = [];
  const desk = new CommandDesk({
    send: (envelope) => sent.push(envelope),
    newId: () => `c${sent.length + 1}`,
    spot: () => ({ workspace: "w1", session: "s1" }),
    show: () => {},
  });
  const browsing = new ConversationBrowsing({ desk, dispatch: (event) => events.push(event) });
  const refuse = () =>
    desk.answer({ type: "command_refused", command_id: "c1", code: "internal", message: "locked" });
  return { browsing, sent, events, refuse };
}

/** The keys among `bindings`. */
function listKeys(bindings: readonly Binding[]): string[] {
  return bindings.map((binding) => binding.key);
}

/** Run the binding of `key` among `bindings`. */
function press(bindings: readonly Binding[], key: string): void {
  const binding = bindings.find((each) => each.key === key);
  if (binding === undefined) {
    throw new Error(`Nothing binds ${key}.`);
  }
  binding.run();
}

test("the conversation left binds enter and esc, and active j and k too", () => {
  const { browsing } = browsingOver();

  expect(listKeys(browsing.keys(VIEWING))).toEqual(["enter", "esc"]);
  expect(listKeys(browsing.keys(marking(2)))).toEqual(["enter", "esc", "j", "down", "k", "up"]);
});

test("nothing is bound with another window selected", () => {
  const { browsing } = browsingOver();

  expect(browsing.keys({ ...VIEWING, selected: "tasks" })).toEqual([]);
});

test("the keys tell the state what the user pressed", () => {
  const { browsing, events } = browsingOver();
  const keys = browsing.keys(marking(2));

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
  const { browsing, sent, events } = browsingOver();

  press(browsing.keys(marking(1)), "k");

  expect(events).toEqual([{ kind: "earlierAsked", role: null }]);
  expect(sent.map((envelope) => envelope.payload)).toEqual([
    { type: "history", session: "s1", before_seq: 101, limit: 200 },
  ]);
});

test("k on a group's first drawn call asks for earlier entries when a request opens the group", () => {
  const { browsing, sent, events } = browsingOver();
  const entries = [called(1, "report_progress", "request"), called(2, "Read", "tool")];
  const state = {
    ...VIEWING,
    conversation: { ...NO_CONVERSATION, entries },
    browsing: markEntry(NO_BROWSING, null, 2),
  };

  press(browsing.keys(state), "k");

  expect(events).toEqual([{ kind: "earlierAsked", role: null }]);
  expect(sent.map((envelope) => envelope.payload)).toEqual([
    { type: "history", session: "s1", before_seq: 101, limit: 200 },
  ]);
});

test("k in a tab showing no entries asks for its earlier page", () => {
  const { browsing, sent, events } = browsingOver();
  const state: AppState = {
    ...VIEWING,
    conversation: NO_CONVERSATION,
    browsing: { ...NO_BROWSING, focus: "active" },
  };

  press(browsing.keys(state), "k");

  expect(events).toEqual([{ kind: "earlierAsked", role: null }]);
  expect(sent.map((envelope) => envelope.payload)).toEqual([
    { type: "history", session: "s1", before_seq: 101, limit: 200 },
  ]);
});

test("a refused page tells the state why", () => {
  const { browsing, events, refuse } = browsingOver();
  browsing.earlier(VIEWING, "key");

  refuse();

  expect(events).toEqual([
    { kind: "earlierAsked", role: null },
    { kind: "earlierRefused", role: null, why: "locked", generation: 0 },
  ]);
});

test("filling asks for a page of each conversational role whose tab shows nothing", () => {
  const { browsing, sent, events } = browsingOver();
  const state: AppState = {
    ...VIEWING,
    rolePaging: { planner: { kind: "more", session: "s1", oldest: 101 } },
  };

  browsing.fill(state);

  expect(events).toEqual([{ kind: "earlierAsked", role: "planner" }]);
  expect(sent.map((envelope) => envelope.payload)).toEqual([
    { type: "history", session: "s1", before_seq: 101, limit: 200, role: "planner" },
  ]);
});

test("filling asks for nothing when no role's paging may ask", () => {
  const { browsing, sent } = browsingOver();

  browsing.fill(VIEWING);

  expect(sent).toEqual([]);
});

test("a role's page asked before a Snapshot isn't superseded by one asked after it", () => {
  const { browsing, events, refuse } = browsingOver();
  const asking: AppState = {
    ...VIEWING,
    rolePaging: { planner: { kind: "more", session: "s1", oldest: 101 } },
  };
  browsing.fill(asking);
  browsing.fill({ ...asking, conversation: { ...asking.conversation, generation: 1 } });

  refuse();

  expect(events.at(-1)).toEqual({
    kind: "earlierRefused",
    role: "planner",
    why: "locked",
    generation: 0,
  });
});

test("nothing is asked while a page loads", () => {
  const { browsing, sent, events } = browsingOver();

  browsing.earlier({ ...VIEWING, paging: { kind: "loading", session: "s1", oldest: 101 } }, "key");

  expect(sent).toEqual([]);
  expect(events).toEqual([]);
});

test("clicks select the window, mark an entry, collapse one and collapse a group", () => {
  const { browsing, events } = browsingOver();

  browsing.select();
  browsing.mark(2);
  browsing.toggle(2);
  browsing.toggleGroup(3);

  expect(events).toEqual([
    { kind: "windowSelected", window: "conversation" },
    { kind: "entryMarked", id: 2 },
    { kind: "entryToggled", id: 2 },
    { kind: "groupToggled", id: 3 },
  ]);
});
