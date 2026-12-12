/** How live events mark the tabs whose output the user hasn't seen. */

import type { EventEnvelope } from "../protocol";
import type { Entry } from "./conversation";
import { markOutput, NO_TAB_VIEW, type TabView } from "./tabs";

/** An entry under the tab keyed `tab`, under `id`. */
function entry(id: number, tab: string | null): Entry {
  return {
    id,
    seq: null,
    kind: "assistant",
    text: "text",
    parts: null,
    agent: null,
    turn: null,
    scope: "all",
    speaker: null,
    spinner: null,
    action: "toggle",
    call: null,
    tab,
    task: null,
  };
}

/** Coder shown, with review's output not yet seen. */
const VIEW: TabView = { ...NO_TAB_VIEW, active: "coder", unread: ["review"] };

const PLANNED = entry(1, "planner");

const BEFORE = [PLANNED, entry(2, "architect")];

/**
 * The entries after an event: planner's changed, architect's untouched, and new ones under All
 * alone, the tab shown, review and experimenter.
 */
const AFTER = [
  { ...PLANNED, text: "more" },
  BEFORE[1] as Entry,
  entry(3, null),
  entry(4, "coder"),
  entry(5, "review"),
  entry(6, "experimenter"),
];

test.each<[EventEnvelope["payload"]["type"], readonly string[]]>([
  ["message_sent", ["review"]],
  ["agent_started", ["review"]],
  ["agent_exited", ["review"]],
  ["assistant_message", ["review", "planner", "experimenter"]],
  ["turn_finished", ["review", "planner", "experimenter"]],
])("a %s event leaves the tabs %j unread", (type, unread) => {
  expect(markOutput(VIEW, type, BEFORE, AFTER).unread).toEqual(unread);
});

test("an event that changes no entry leaves the view as it was", () => {
  expect(markOutput(VIEW, "assistant_message", BEFORE, BEFORE)).toBe(VIEW);
});

test("an event adding only to tabs already unread leaves the view as it was", () => {
  expect(markOutput(VIEW, "assistant_message", BEFORE, [...BEFORE, entry(3, "review")])).toBe(VIEW);
});

test("entries dropped from the front neither count nor shift those after them", () => {
  const before = [entry(1, "planner"), entry(2, "architect"), entry(3, "coder")];
  const after = [before[1] as Entry, before[2] as Entry, entry(4, "experimenter")];

  expect(markOutput(VIEW, "assistant_message", before, after).unread).toEqual([
    "review",
    "experimenter",
  ]);
});
