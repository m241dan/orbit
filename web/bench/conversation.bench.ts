// @vitest-environment node
/**
 * The conversation's work on each live event of the session viewed, and building it.
 *
 * The real path first: `reduce` in `src/state/app.ts` receiving the event, which hands it to
 * `followEvent`, through `applyToConversation`, `markOutput` and `keepEndedGroupsShown`, the event
 * dropping no entry, then `followAnswering` and `followAgents`, and then checks it for a halt and
 * a held request; on an app viewing a session whose conversation is at its cap of 3,000 entries,
 * every tenth a header of one of its 300 tasks, for a tool call finishing inside its group of 4
 * running calls, expanded as it runs. Then what `ConversationWindow` in `src/ui/Conversation.tsx`
 * derives again from those entries on every event, without rendering: `filterTabEntries` with
 * thinking hidden, `nameHeadingsById`, `groupToolCalls` and, for each entry standing alone,
 * `findHeadedTask` among the 300 tasks.
 *
 * Then the conversation alone: `applyToConversation`, then `markOutput` over the entries before and
 * after, on a conversation filled with 5,000 entries and so held at its cap; and building it, from
 * a Snapshot's transcript as long as the cap and five times as long, and with a page of history.
 */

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

/** `object` as the payload of a live event. */
function asPayload(object: object): Payload {
  return object as Payload;
}

/** `conversation` once `payload` came live, and the tabs marked as the app marks them. */
function follow(conversation: Conversation, payload: Payload): Conversation {
  const after = applyToConversation(conversation, payload, 0, NO_LAYOUT);
  markOutput(NO_TAB_VIEW, payload.type, conversation.entries, after.entries);
  return after;
}

/** `conversation` once each of `payloads` came live. */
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

// The user's prompts fill the log without opening turns or calls, so each scenario starts alone.
const filled = followAll(
  NO_CONVERSATION,
  Array.from({ length: ENTRIES }, (_, index) => ({
    type: "message_sent",
    agent: "agent-3",
    text: `prompt ${index}`,
  })),
);
const turning = followAll(filled, [started]);
const opened = followAll(
  turning,
  Array.from({ length: OPEN_CALLS }, (_, index) => called(`open-${index}`)),
);

/** `count` of the user's prompts, in envelopes of the session s1 from the seq `first` on. */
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

/** A Snapshot of the session s1 whose transcript holds `count` of the user's prompts. */
function seeded(count: number): Snapshot {
  return {
    type: "snapshot",
    session: { id: "s1", name: "today" },
    transcript: prompts(PAGE + 1, count),
  } as unknown as Snapshot;
}

/** The task `index` of the session viewed, running. */
function makeTask(index: number): TaskState {
  return { id: `${index}`, status: "running", task: { prompt: `Task ${index}` } } as TaskState;
}

const tasks = Array.from({ length: TASKS }, (_, index) => makeTask(index));

/**
 * The event `index` of a transcript as long as the cap: every tenth a task starting, its header
 * heading one of the tasks in turn, then an agent's message and three of its calls, the rest the
 * user's prompts.
 */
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

/** The envelope of the session s1 on the workspace w1 carrying `payload`, at `seq`. */
function makeEnvelope(seq: number, payload: object): EventEnvelope {
  return { seq, session: "s1", workspace: "w1", payload } as unknown as EventEnvelope;
}

/** The app receiving `payload` from the session it views, at `seq`. */
function receive(seq: number, payload: object): AppEvent {
  return { kind: "received", envelope: makeEnvelope(seq, payload), at: 0 };
}

/** The app viewing session s1 on w1, whose Snapshot fills its conversation to the cap. */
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

/** The app once a turn started, its agent spoke and called `GROUP_CALLS` tools, all running. */
const grouping = [
  started,
  said("reading"),
  ...Array.from({ length: GROUP_CALLS }, (_, index) => called(`group-${index}`)),
].reduce<AppState>(
  (state, payload, index) => reduce(state, receive(LIVE + index, payload)),
  viewing,
);

const groupFinished = receive(LIVE + GROUP_CALLS + 2, output("group-1"));

/** What the conversation window derives from `entries` on an event, as it renders them. */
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

// Vitest runs these only under `vitest bench`, in its own project, one benchmark at a time.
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
