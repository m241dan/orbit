// @vitest-environment node
/**
 * The conversation's live-event path, as `followEvent` in `src/state/app.ts` runs it on every event
 * of the session viewed: `applyToConversation`, then `markOutput` over the entries before and after,
 * on a conversation filled with 5,000 entries and so held at its cap; and building it, from a
 * Snapshot's transcript as long as the cap and five times as long, and with a page of history.
 */

import type { EventEnvelope, Snapshot } from "../src/protocol";
import {
  applyToConversation,
  buildConversation,
  type Conversation,
  conversationWithEarlier,
  MAX_ENTRIES,
  NO_CONVERSATION,
} from "../src/state/conversation";
import { markOutput, NO_TAB_VIEW } from "../src/state/tabs";
import { NO_LAYOUT } from "../src/view/tabs";

type Payload = EventEnvelope["payload"];

const ENTRIES = 5000;
const OPEN_CALLS = 5;
const PAGE = 500;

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
