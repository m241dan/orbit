/** Tool calls gathered into one group per run of calls by one agent. */

import type { ToolCall } from "./toolCalls";
import { findHoldingGroup, type Grouped, groupToolCalls } from "./toolGroups";

/** The next id an entry made here takes. */
let nextId = 0;

/** A message by `agent`. */
function makeMessage(agent: string | null = "agent-3"): Grouped {
  nextId += 1;
  return { id: nextId, agent, call: null };
}

/** A call to `name` by `agent`, as `status` says. */
function called(
  name: string,
  agent: string | null = "agent-3",
  status: ToolCall["status"] = "passed",
): Grouped {
  nextId += 1;
  const call: ToolCall = {
    callId: `k${nextId}`,
    name,
    summary: name,
    args: {},
    status,
    output: "",
    kind: "tool",
  };
  return { id: nextId, agent, call };
}

/** What each run of `entries` shows: a group's head, or `entry` for an entry alone. */
function sumUp(entries: readonly Grouped[]): string[] {
  return groupToolCalls(entries).map((run) =>
    run.kind === "group" ? `${run.summary.calls}: ${run.summary.tools}` : "entry",
  );
}

test.each<[string, () => Grouped[], string[]]>([
  [
    "a message then Read, Read, Read, Grep make one group",
    () => [makeMessage(), called("Read"), called("Read"), called("Read"), called("Grep")],
    ["entry", "4 tool calls: Read ×3 · Grep"],
  ],
  [
    "a message, two calls, a message, one call make two groups",
    () => [makeMessage(), called("Read"), called("Edit"), makeMessage(), called("Bash")],
    ["entry", "2 tool calls: Read · Edit", "entry", "1 tool call: Bash"],
  ],
  [
    "calls by two agents interleaved split by agent",
    () => [called("Read"), called("Read"), called("Grep", "agent-4"), called("Edit")],
    ["2 tool calls: Read ×2", "1 tool call: Grep", "1 tool call: Edit"],
  ],
  [
    "a lone call with no message before it forms its own group",
    () => [called("Bash", null)],
    ["1 tool call: Bash"],
  ],
  ["an empty list gives none", () => [], []],
])("%s", (_, make, runs) => {
  expect(sumUp(make())).toEqual(runs);
});

test("a group carries its entries' ids, its first call's as its own", () => {
  const entries = [makeMessage(), called("Read"), called("Grep")];

  const [, group] = groupToolCalls(entries);

  expect(group).toMatchObject({
    kind: "group",
    id: entries[1]?.id,
    ids: [2, 3].map((n) => entries[n - 1]?.id),
  });
});

test.each<[ToolCall["status"], boolean]>([
  ["running", true],
  ["passed", false],
  ["no_result", false],
])("a group with a call %s runs: %s", (status, running) => {
  const [group] = groupToolCalls([called("Read"), called("Bash", "agent-3", status)]);

  expect(group).toMatchObject({ running });
});

test("the group holding a call is found by the call's id, and none for an entry alone", () => {
  const entries = [makeMessage(), called("Read"), called("Grep")];
  const runs = groupToolCalls(entries);

  expect(findHoldingGroup(runs, entries[2]?.id as number)?.id).toBe(entries[1]?.id);
  expect(findHoldingGroup(runs, entries[0]?.id as number)).toBeNull();
});
