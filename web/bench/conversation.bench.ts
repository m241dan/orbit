// @vitest-environment node
/**
 * The conversation's live-event path, as `followEvent` in `src/state/app.ts` runs it on every event
 * of the session viewed: `applyToConversation`, then `markOutput` over the entries before and after,
 * on a conversation of 5,000 entries.
 */

import type { EventEnvelope } from "../src/protocol";
import { applyToConversation, type Conversation, NO_CONVERSATION } from "../src/state/conversation";
import { markOutput, NO_TAB_VIEW } from "../src/state/tabs";
import { NO_LAYOUT } from "../src/view/tabs";

type Payload = EventEnvelope["payload"];

const ENTRIES = 5000;
const OPEN_CALLS = 5;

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

// Vitest runs these only under `vitest bench`, in its own project, one benchmark at a time.
describe(`a live event on a conversation of ${ENTRIES} entries`, () => {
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
