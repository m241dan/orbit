/** Pages of one conversational role's events: confined to its tab, and replaced by unfiltered ones. */

import type { EventEnvelope } from "../protocol";
import { filterTabEntries, NO_LAYOUT } from "../view/tabs";
import {
  applyToConversation,
  type Conversation,
  conversationWithEarlier,
  type Entry,
  findOldestSeq,
  MAX_ENTRIES,
  NO_CONVERSATION,
  prependRoleEarlier,
} from "./conversation";

type Payload = EventEnvelope["payload"];

/** `payloads` in envelopes at the seqs `seqs`, as a page holds them. */
function enveloped(seqs: readonly number[], payloads: readonly object[]): EventEnvelope[] {
  return payloads.map(
    (payload, index) =>
      ({ seq: seqs[index], session: "s1", workspace: "w1", payload }) as unknown as EventEnvelope,
  );
}

/** A message `text` sent to `agent`, whose tab it goes under. */
function sent(text: string, agent = "planner"): object {
  return { type: "message_sent", agent, text };
}

/** `conversation` once each of `payloads` came live, at the seqs `seqs`. */
function live(
  conversation: Conversation,
  seqs: readonly number[],
  payloads: readonly object[],
): Conversation {
  return payloads.reduce<Conversation>(
    (shown, payload, index) =>
      applyToConversation(shown, payload as Payload, 0, NO_LAYOUT, seqs[index]),
    conversation,
  );
}

/** The conversation `role`'s page of `payloads`, at the seqs `seqs`, makes of `conversation`. */
function pageRole(
  conversation: Conversation,
  seqs: readonly number[],
  payloads: readonly object[],
  role = "planner",
): Conversation {
  return prependRoleEarlier(conversation, role, enveloped(seqs, payloads), 0, NO_LAYOUT);
}

/** Each of `entries`' seq, text and scope. */
function described(entries: readonly Entry[]): string[] {
  return entries.map((entry) => `${entry.seq} ${entry.text} ${entry.scope}`);
}

/** The conversation showing the coder's message at seq 100 and the planner's at 110. */
const SHOWN = live(NO_CONVERSATION, [100, 110], [sent("coding", "coder"), sent("later")]);

test("a role's page shows under its tab alone, above every entry All shows", () => {
  const paged = pageRole(SHOWN, [50, 80], [sent("first"), sent("second")]);

  expect(described(filterTabEntries(paged.entries, "planner", "shown"))).toEqual([
    "50 first tab",
    "80 second tab",
    "110 later all",
  ]);
  expect(described(filterTabEntries(paged.entries, null, "shown"))).toEqual([
    "100 coding all",
    "110 later all",
  ]);
});

test("a role's page sits among the other entries confined to their tab in the order of seqs", () => {
  const architect = pageRole(SHOWN, [60], [sent("asked", "architect")], "architect");

  const paged = pageRole(architect, [50, 70], [sent("first"), sent("second")]);

  expect(described(paged.entries.slice(0, 3))).toEqual([
    "50 first tab",
    "60 asked tab",
    "70 second tab",
  ]);
});

test("a role's page's entries its tab rule puts under another tab show nowhere", () => {
  const paged = pageRole(SHOWN, [50, 60], [sent("other", "coder"), sent("own")]);

  expect(described(paged.entries)).toEqual(["60 own tab", "100 coding all", "110 later all"]);
});

test("an unfiltered page replaces the confined entries from its oldest event on", () => {
  const shown = live(NO_CONVERSATION, [100], [sent("latest")]);
  const confined = pageRole(shown, [50, 80], [sent("early"), sent("again")]);

  const paged = conversationWithEarlier(
    confined,
    enveloped([60, 80, 99], [sent("coding", "coder"), sent("again"), sent("more", "coder")]),
    0,
    NO_LAYOUT,
  );

  expect(described(paged.entries)).toEqual([
    "50 early tab",
    "60 coding all",
    "80 again all",
    "99 more all",
    "100 latest all",
  ]);
  expect(filterTabEntries(paged.entries, "planner", "shown").map((entry) => entry.seq)).toEqual([
    50, 80, 100,
  ]);
});

test("an empty unfiltered page keeps the confined entries", () => {
  const confined = pageRole(SHOWN, [50], [sent("early")]);

  const paged = conversationWithEarlier(confined, [], 0, NO_LAYOUT);

  expect(described(paged.entries)).toEqual(described(confined.entries));
});

test("the oldest seq All shows skips confined entries, and a tab's counts them", () => {
  const confined = pageRole(SHOWN, [50], [sent("early")]);

  expect(findOldestSeq(confined.entries)).toBe(100);
  expect(findOldestSeq(confined.entries, "planner")).toBe(50);
  expect(findOldestSeq(confined.entries, "coder")).toBe(100);
  expect(findOldestSeq(confined.entries, "architect")).toBeNull();
});

test("confined entries count against the cap, a role's page dropping the newest past it", () => {
  const seqs = Array.from({ length: MAX_ENTRIES }, (_, index) => index + 1000);
  const full = live(
    NO_CONVERSATION,
    seqs,
    seqs.map((seq) => sent(`prompt ${seq}`)),
  );

  const paged = pageRole(full, [10, 20], [sent("early"), sent("again")]);

  expect(paged.entries).toHaveLength(MAX_ENTRIES);
  expect(paged.entries[0]?.text).toBe("early");
  expect(paged.entries.at(-1)?.seq).toBe(MAX_ENTRIES + 997);
});

test("an unfiltered page goes below a conversation of confined entries alone", () => {
  const confined = pageRole(NO_CONVERSATION, [50], [sent("early")]);

  const paged = conversationWithEarlier(confined, enveloped([60], [sent("next")]), 0, NO_LAYOUT);

  expect(described(paged.entries)).toEqual(["50 early tab", "60 next all"]);
});

test("a confined entry no event added stays above unfiltered pages, and before a role's page", () => {
  const unnoted: Entry = { ...(SHOWN.entries[1] as Entry), id: 99, seq: null, scope: "tab" };
  const confined = { ...SHOWN, entries: [unnoted, ...SHOWN.entries] };

  const unfiltered = conversationWithEarlier(confined, enveloped([60], [sent("a")]), 0, NO_LAYOUT);
  const role = pageRole(confined, [50], [sent("b")]);

  expect(described(unfiltered.entries.slice(0, 2))).toEqual(["null later tab", "60 a all"]);
  expect(described(role.entries.slice(0, 2))).toEqual(["null later tab", "50 b tab"]);
});

test("a role's page drops the events an unfiltered page already shows under its tab", () => {
  const shown = live(NO_CONVERSATION, [1000], [sent("latest")]);
  const unfiltered = conversationWithEarlier(
    shown,
    enveloped([800, 850, 900], [sent("coding", "coder"), sent("shared"), sent("more", "coder")]),
    0,
    NO_LAYOUT,
  );

  const paged = pageRole(unfiltered, [700, 850], [sent("early"), sent("shared")]);

  expect(described(filterTabEntries(paged.entries, "planner", "shown"))).toEqual([
    "700 early tab",
    "850 shared all",
    "1000 latest all",
  ]);
});

test("a role's page drops the events its tab already shows confined", () => {
  const confined = pageRole(SHOWN, [50, 80], [sent("first"), sent("second")]);

  const paged = pageRole(confined, [40, 50], [sent("older"), sent("first")]);

  expect(described(filterTabEntries(paged.entries, "planner", "shown"))).toEqual([
    "40 older tab",
    "50 first tab",
    "80 second tab",
    "110 later all",
  ]);
});
