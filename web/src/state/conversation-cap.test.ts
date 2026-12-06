/** The conversation's cap: the entries it keeps, and what pointed at those it drops. */

import type { EventEnvelope, Snapshot } from "../protocol";
import { NO_LAYOUT } from "../view/tabs";
import {
  applyToConversation,
  buildConversation,
  type Conversation,
  conversationWithEarlier,
  findOldestSeq,
  isOldestDropped,
  MAX_ENTRIES,
  NO_CONVERSATION,
  showRefusal,
  workingIn,
} from "./conversation";

type Payload = EventEnvelope["payload"];

/** `payloads` in envelopes from the seq `first` on, as a transcript or a page holds them. */
function enveloped(first: number, payloads: readonly object[]): EventEnvelope[] {
  return payloads.map(
    (payload, index) =>
      ({ seq: first + index, session: "s1", workspace: "w1", payload }) as unknown as EventEnvelope,
  );
}

/** The conversation a Snapshot of session s1 whose transcript holds `payloads` shows. */
function viewed(payloads: readonly object[]): Conversation {
  const snapshot = {
    type: "snapshot",
    session: { id: "s1", name: "today" },
    transcript: enveloped(1, payloads),
  } as unknown as Snapshot;
  return buildConversation(snapshot, 0, NO_CONVERSATION, NO_LAYOUT);
}

/** `conversation` once each of `payloads` came live, at the seqs from `first` on. */
function live(
  conversation: Conversation,
  first: number,
  payloads: readonly object[],
): Conversation {
  return payloads.reduce<Conversation>(
    (shown, payload, index) =>
      applyToConversation(shown, payload as Payload, 0, NO_LAYOUT, first + index),
    conversation,
  );
}

/** `count` of the user's prompts, numbered from `first`. */
function prompts(first: number, count: number): object[] {
  return Array.from({ length: count }, (_, index) => ({
    type: "message_sent",
    agent: "planner",
    text: `prompt ${first + index}`,
  }));
}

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
  output: "one\ntwo",
});
const asked = (position: number) => ({
  type: "consultation_asked",
  consultation: 7,
  asker: "planner",
  consultant: "architect",
  title: "Which store?",
  position,
});

/** A conversation holding exactly `MAX_ENTRIES` of the user's prompts, seqs and ids from 1. */
function full(): Conversation {
  return live(NO_CONVERSATION, 1, prompts(1, MAX_ENTRIES));
}

test("appending past the cap drops the oldest entries, keeping the rest's ids and order", () => {
  const shown = live(full(), MAX_ENTRIES + 1, prompts(MAX_ENTRIES + 1, 2));

  expect(shown.entries).toHaveLength(MAX_ENTRIES);
  expect(shown.entries.map((entry) => entry.id)).toEqual(
    Array.from({ length: MAX_ENTRIES }, (_, index) => index + 3),
  );
  expect(shown.entries[0]?.text).toBe("prompt 3");
  expect(shown.entries.at(-1)?.text).toBe(`prompt ${MAX_ENTRIES + 2}`);
  expect(shown.nextId).toBe(MAX_ENTRIES + 3);
});

test("appending up to the cap drops nothing", () => {
  const shown = full();

  expect(shown.entries).toHaveLength(MAX_ENTRIES);
  expect(shown.entries[0]?.id).toBe(1);
});

test("each entry notes the seq of the event that added it, a refusal none", () => {
  const shown = showRefusal(live(NO_CONVERSATION, 41, prompts(1, 2)), "No");

  expect(shown.entries.map((entry) => entry.seq)).toEqual([41, 42, null]);
  expect(findOldestSeq(shown.entries)).toBe(41);
});

test("the oldest seq skips entries no event added, and is none without any", () => {
  const refused = showRefusal(NO_CONVERSATION, "No");

  expect(findOldestSeq(refused.entries)).toBeNull();
  expect(findOldestSeq(live(refused, 9, prompts(1, 1)).entries)).toBe(9);
});

test("dropping the oldest entries is told apart from appending, and from an empty start", () => {
  const before = full();
  const after = live(before, MAX_ENTRIES + 1, prompts(0, 1));

  expect(isOldestDropped(before.entries, after.entries)).toBe(true);
  expect(
    isOldestDropped(NO_CONVERSATION.entries, live(NO_CONVERSATION, 1, prompts(0, 1)).entries),
  ).toBe(false);
  const short = live(NO_CONVERSATION, 1, prompts(0, 1));
  expect(isOldestDropped(short.entries, live(short, 2, prompts(1, 1)).entries)).toBe(false);
});

test("a call whose entry was dropped no longer runs there, and finishing shows its output alone", () => {
  const opened = live(NO_CONVERSATION, 1, [
    { type: "turn_started", agent_id: "agent-3", turn_id: "t1" },
    called("k1"),
  ]);
  const dropped = live(opened, 3, prompts(1, MAX_ENTRIES));

  expect(dropped.entries.some((entry) => entry.id === 1)).toBe(false);
  expect(dropped.calls).toEqual({});
  expect(workingIn(dropped)[0]?.calls).toEqual([]);

  const shown = live(dropped, MAX_ENTRIES + 3, [output("k1")]);

  expect(shown.entries).toHaveLength(MAX_ENTRIES);
  expect(shown.entries.some((entry) => entry.id === 1)).toBe(false);
  expect(shown.entries.at(-1)?.kind).toBe("tool");
  expect(shown.entries.at(-1)?.call).toBeNull();
});

test("a call whose entry is kept still runs, and its entry turns in place", () => {
  const opened = live(NO_CONVERSATION, 1, [...prompts(1, MAX_ENTRIES - 1), called("k1")]);
  const pushed = live(opened, MAX_ENTRIES + 1, prompts(0, 1));

  const shown = live(pushed, MAX_ENTRIES + 2, [output("k1")]);

  expect(shown.entries.at(-2)?.text).toBe("agent-3: → Read ✓ 2 lines");
  expect(shown.entries.at(-2)?.id).toBe(MAX_ENTRIES);
});

test("a consultation whose entry was dropped is shown afresh when its place in line changes", () => {
  const shown = live(NO_CONVERSATION, 1, [asked(2)]);
  const dropped = live(shown, 2, prompts(1, MAX_ENTRIES));

  expect(dropped.asked).toEqual({});

  const moved = live(dropped, MAX_ENTRIES + 2, [asked(1)]);

  expect(moved.entries.at(-1)?.text).toBe("→ Asked architect: Which store?");
  expect(moved.asked).toEqual({ 7: moved.entries.at(-1)?.id });
});

test("a turn's end brightens the kept messages of its answer after older ones were dropped", () => {
  const said = (text: string) => ({
    type: "assistant_message",
    agent_id: "agent-3",
    turn_id: "t1",
    text,
  });
  const turning = live(NO_CONVERSATION, 1, [
    { type: "turn_started", agent_id: "agent-3", turn_id: "t1" },
    ...Array.from({ length: MAX_ENTRIES }, (_, index) => said(`thought ${index}`)),
  ]);

  const shown = live(turning, MAX_ENTRIES + 2, [
    { type: "turn_finished", agent_id: "agent-3", turn_id: "t1", reason: "completed" },
  ]);

  expect(shown.entries).toHaveLength(MAX_ENTRIES);
  expect(shown.entries.slice(0, -1).every((entry) => entry.turn === null)).toBe(true);
  expect(shown.entries.at(-1)?.kind).toBe("rule");
});

test("a snapshot whose transcript passes the cap keeps its newest entries", () => {
  const shown = viewed(prompts(1, MAX_ENTRIES + 5));

  expect(shown.entries).toHaveLength(MAX_ENTRIES);
  expect(shown.entries[0]?.id).toBe(6);
  expect(shown.entries[0]?.seq).toBe(6);
  expect(shown.entries.at(-1)?.id).toBe(MAX_ENTRIES + 5);
});

test("a snapshot builds the same entries as the same events coming live", () => {
  const payloads = [
    { type: "turn_started", agent_id: "agent-3", turn_id: "t1" },
    called("k1"),
    output("k1"),
    asked(2),
    asked(1),
    ...prompts(1, 3),
  ];

  const shown = viewed(payloads);

  expect(shown.entries).toEqual(live(NO_CONVERSATION, 1, payloads).entries);
});

test("paging back after a drop prepends the earlier events above the kept entries", () => {
  const dropped = live(full(), MAX_ENTRIES + 1, prompts(MAX_ENTRIES + 1, 10));
  const oldest = findOldestSeq(dropped.entries);
  expect(oldest).toBe(11);

  const paged = conversationWithEarlier(dropped, enveloped(1, prompts(1, 10)), 0, NO_LAYOUT);

  expect(paged.entries).toHaveLength(MAX_ENTRIES);
  expect(paged.entries.slice(0, 11).map((entry) => entry.text)).toEqual([
    ...Array.from({ length: 10 }, (_, index) => `prompt ${index + 1}`),
    "prompt 11",
  ]);
  expect(paged.entries.slice(0, 10).map((entry) => entry.seq)).toEqual(
    Array.from({ length: 10 }, (_, index) => index + 1),
  );
  expect(paged.entries.at(-1)?.text).toBe(`prompt ${MAX_ENTRIES}`);
  expect(paged.nextId).toBe(MAX_ENTRIES + 21);
});

test("a page prepended past the cap drops the newest entries, and the calls they showed", () => {
  const opened = live(NO_CONVERSATION, 100, [
    ...prompts(1, MAX_ENTRIES - 2),
    { type: "turn_started", agent_id: "agent-3", turn_id: "t1" },
    called("k1"),
  ]);

  const paged = conversationWithEarlier(opened, enveloped(1, prompts(0, 3)), 0, NO_LAYOUT);

  expect(paged.entries).toHaveLength(MAX_ENTRIES);
  expect(paged.entries.at(-1)?.text).toBe(`prompt ${MAX_ENTRIES - 3}`);
  expect(paged.calls).toEqual({});
});

test("a turn's end brightens nothing of an answer whose one message was dropped", () => {
  const turning = live(NO_CONVERSATION, 1, [
    { type: "turn_started", agent_id: "agent-3", turn_id: "t1" },
    { type: "assistant_message", agent_id: "agent-3", turn_id: "t1", text: "thought" },
    ...prompts(1, MAX_ENTRIES),
  ]);

  const shown = live(turning, MAX_ENTRIES + 3, [
    { type: "turn_finished", agent_id: "agent-3", turn_id: "t1", reason: "completed" },
  ]);

  expect(shown.entries.some((entry) => entry.text === "thought")).toBe(false);
  expect(shown.entries.at(-1)?.kind).toBe("rule");
});

test("an agent killed after the rule its turn drew was dropped leaves the entries be", () => {
  const ruled = live(NO_CONVERSATION, 1, [
    { type: "turn_finished", agent_id: "agent-3", turn_id: "t1", reason: "completed" },
    ...prompts(1, MAX_ENTRIES),
  ]);

  const shown = live(ruled, MAX_ENTRIES + 2, [
    { type: "agent_exited", agent_id: "agent-3", reason: "killed" },
  ]);

  expect(shown.entries).toEqual(ruled.entries);
});
