// @vitest-environment node

import type { EventEnvelope, Snapshot, TaskState } from "../src/protocol";
import { type AppEvent, type AppState, INITIAL_STATE, reduce } from "../src/state/app";
import {
  applyToConversation,
  buildConversation,
  type Conversation,
  conversationWithEarlier,
  type Entry,
  MAX_ENTRIES,
  NO_CONVERSATION,
} from "../src/state/conversation";
import { markOutput, NO_TAB_VIEW } from "../src/state/tabs";
import { filterTabEntries, NO_LAYOUT } from "../src/view/tabs";
import { findHeadedTask, nameHeadingsById } from "../src/view/timeline";
import { groupToolCalls } from "../src/view/toolGroups";

type Payload = EventEnvelope["payload"];

const ENTRIES = 5000;
const OPEN_CALLS = 5;
const PAGE = 500;
const TASKS = 300;
const GROUP_CALLS = 4;

function asPayload(object: object): Payload {
  return object as Payload;
}

function follow(conversation: Conversation, payload: Payload): Conversation {
  const after = applyToConversation(conversation, payload, 0, NO_LAYOUT);
  markOutput(NO_TAB_VIEW, payload.type, conversation.entries, after.entries);
  return after;
}

function followAll(conversation: Conversation, payloads: readonly object[]): Conversation {
  return payloads.reduce<Conversation>(
    (shown, payload) => applyToConversation(shown, asPayload(payload), 0, NO_LAYOUT),
    conversation,
  );
}

const started = { type: "turn_started", agent_id: "agent-3", turn_id: "t1" };
const said = (text: string) => ({
  type: "assistant_message",
  agent_id: "agent-3",
  turn_id: "t1",
  text,
});
const called = (call: string) => ({
  type: "tool_call_started",
  agent_id: "agent-3",
  turn_id: "t1",
  call_id: call,
  name: "Read",
  arguments: {},
});
const output = (call: string) => ({
  type: "tool_call_finished",
  agent_id: "agent-3",
  turn_id: "t1",
  call_id: call,
  output: "out",
});
const finished = { type: "turn_finished", agent_id: "agent-3", turn_id: "t1", reason: "completed" };

const filledWithPromptsAlone = followAll(
  NO_CONVERSATION,
  Array.from({ length: ENTRIES }, (_, index) => ({
    type: "message_sent",
    agent: "agent-3",
    text: `prompt ${index}`,
  })),
);
const turning = followAll(filledWithPromptsAlone, [started]);
const opened = followAll(
  turning,
  Array.from({ length: OPEN_CALLS }, (_, index) => called(`open-${index}`)),
);

function prompts(first: number, count: number): EventEnvelope[] {
  return Array.from(
    { length: count },
    (_, index) =>
      ({
        seq: first + index,
        session: "s1",
        payload: { type: "message_sent", agent: "agent-3", text: `prompt ${index}` },
      }) as EventEnvelope,
  );
}

function seeded(count: number): Snapshot {
  return {
    type: "snapshot",
    session: { id: "s1", name: "today" },
    transcript: prompts(PAGE + 1, count),
  } as unknown as Snapshot;
}

function makeTask(index: number): TaskState {
  return { id: `${index}`, status: "running", task: { prompt: `Task ${index}` } } as TaskState;
}

const tasks = Array.from({ length: TASKS }, (_, index) => makeTask(index));

function makeLogged(index: number): object {
  const place = index % 10;
  if (place === 0) {
    return { type: "task_started", task_id: `${(index / 10) % TASKS}` };
  }
  if (place === 1) {
    return said(`message ${index}`);
  }
  if (place < 5) {
    return called(`logged-${index}`);
  }
  return { type: "message_sent", agent: "agent-3", text: `prompt ${index}` };
}

function makeEnvelope(seq: number, payload: object): EventEnvelope {
  return { seq, session: "s1", workspace: "w1", payload } as unknown as EventEnvelope;
}

function receive(seq: number, payload: object): AppEvent {
  return { kind: "received", envelope: makeEnvelope(seq, payload), at: 0 };
}

const viewing: AppState = [
  receive(1, {
    type: "catalog",
    agents: [],
    lanes: [],
    triggers: [],
    workspaces: [{ id: "w1", label: "w1", sessions: [{ id: "s1", name: "today", active: true }] }],
  }),
  { kind: "attachSent", attach: { type: "attach", workspace: "w1", session: "s1" } } as AppEvent,
  receive(2, {
    type: "snapshot",
    session: { id: "s1", name: "today" },
    tasks,
    transcript: Array.from({ length: MAX_ENTRIES }, (_, index) =>
      makeEnvelope(index + 3, makeLogged(index)),
    ),
  }),
].reduce(reduce, INITIAL_STATE);

const LIVE = MAX_ENTRIES + 3;

const grouping = [
  started,
  said("reading"),
  ...Array.from({ length: GROUP_CALLS }, (_, index) => called(`group-${index}`)),
].reduce<AppState>(
  (state, payload, index) => reduce(state, receive(LIVE + index, payload)),
  viewing,
);

const groupFinished = receive(LIVE + GROUP_CALLS + 2, output("group-1"));

function deriveTimeline(entries: readonly Entry[]): number {
  const visible = filterTabEntries(entries, null, "hidden");
  const headings = nameHeadingsById(visible);
  const runs = groupToolCalls(visible);
  const headed = runs.filter(
    (run) => run.kind === "entry" && findHeadedTask(run.entry, tasks) !== null,
  );
  return headings.size + headed.length;
}

describe(`a live event on an app viewing a conversation at its cap, headed by ${TASKS} tasks`, () => {
  test(`a tool call finishing inside its expanded group of ${GROUP_CALLS}`, async ({ bench }) => {
    await bench("app tool call end", () => {
      reduce(grouping, groupFinished);
    }).run();
  });

  test("the conversation window's derivations from its entries", async ({ bench }) => {
    const { entries } = reduce(grouping, groupFinished).conversation;
    await bench("timeline derivations", () => {
      deriveTimeline(entries);
    }).run();
  });
});

describe(`a live event on a conversation filled with ${ENTRIES} entries, held at its cap`, () => {
  test("a tool call starting, then finishing", async ({ bench }) => {
    await bench("tool call", () => {
      follow(follow(turning, asPayload(called("k1"))), asPayload(output("k1")));
    }).run();
  });

  test(`a turn ending with ${OPEN_CALLS} calls open`, async ({ bench }) => {
    await bench("turn end", () => {
      follow(opened, asPayload(finished));
    }).run();
  });

  test("a new text entry", async ({ bench }) => {
    await bench("text entry", () => {
      follow(turning, asPayload(said("thinking")));
    }).run();
  });
});

describe("building the conversation", () => {
  test.for([MAX_ENTRIES, MAX_ENTRIES * 5])(
    "from a transcript of %i events",
    async (count, { bench }) => {
      const snapshot = seeded(count);
      await bench(`snapshot of ${count}`, () => {
        buildConversation(snapshot, 0, NO_CONVERSATION, NO_LAYOUT);
      }).run();
    },
  );

  test(`with a page of ${PAGE} earlier events, at the cap`, async ({ bench }) => {
    const shown = buildConversation(seeded(MAX_ENTRIES), 0, NO_CONVERSATION, NO_LAYOUT);
    const page = prompts(1, PAGE);
    await bench("page", () => {
      conversationWithEarlier(shown, page, 0, NO_LAYOUT);
    }).run();
  });
});
