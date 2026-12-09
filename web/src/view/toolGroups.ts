/**
 * Tool calls gathered into groups, as the conversation's reading column shows them: each run of
 * consecutive calls and requests to orbit by one agent, such as those after one of its messages,
 * is one group, its tool calls summed up in its head and its requests kept beside them, not
 * counted; every other entry stands alone.
 */

import type { ToolCall } from "./toolCalls";
import { countNoun } from "./workspaces";

/** An entry as grouping sees it: its id, the agent it's by, and its call, if it shows one. */
export interface Grouped {
  readonly id: number;
  readonly agent: string | null;
  readonly call: ToolCall | null;
}

/** A group's head: how many calls it holds, `4 tool calls`, and its tools by count, `Read ×3 · Grep`. */
export interface GroupSummary {
  readonly calls: string;
  readonly tools: string;
}

/**
 * A run of calls by one agent: its `id`, its first call's entry's, the `ids` of its `entries`, in
 * order, those of them that are tool `calls` and those that are `requests` to orbit, its
 * `summary` of the tool calls, and whether any call in it is `running`.
 */
export interface ToolGroup<E extends Grouped> {
  readonly kind: "group";
  readonly id: number;
  readonly ids: readonly number[];
  readonly entries: readonly E[];
  readonly calls: readonly E[];
  readonly requests: readonly E[];
  readonly summary: GroupSummary;
  readonly running: boolean;
}

/** An entry that isn't a call, standing alone. */
export interface LoneEntry<E extends Grouped> {
  readonly kind: "entry";
  readonly entry: E;
}

/** What the timeline shows in turn: a group of calls, or an entry alone. */
export type TimelineRun<E extends Grouped> = ToolGroup<E> | LoneEntry<E>;

/** Whether `entry` shows a call: a tool call or a request to orbit. */
function isCall(entry: Grouped): boolean {
  return entry.call !== null;
}

/** Whether `entry` shows a request to orbit. */
function isRequest(entry: Grouped): boolean {
  return entry.call?.kind === "request";
}

/** Whether the call `entry` joins the group of `before`: a call by the same agent. */
function isContinued(before: Grouped | undefined, entry: Grouped): boolean {
  return before !== undefined && isCall(before) && before.agent === entry.agent;
}

/** The tools `calls` called, each by its name, with how many times past once: `Read ×3 · Grep`. */
function countTools(calls: readonly ToolCall[]): string {
  const names = [...new Set(calls.map((call) => call.name))];
  return names
    .map((name) => {
      const count = calls.filter((call) => call.name === name).length;
      return count === 1 ? name : `${name} ×${count}`;
    })
    .join(" · ");
}

/** The run `chunk` makes: a group of its calls if it starts with one, else its entry alone. */
function makeRun<E extends Grouped>(chunk: readonly E[]): TimelineRun<E> {
  const first = chunk[0] as E;
  if (!isCall(first)) {
    return { kind: "entry", entry: first };
  }
  const calls = chunk.filter((entry) => !isRequest(entry));
  const tools = calls.map((entry) => entry.call as ToolCall);
  return {
    kind: "group",
    id: first.id,
    ids: chunk.map((entry) => entry.id),
    entries: chunk,
    calls,
    requests: chunk.filter(isRequest),
    summary: { calls: countNoun(tools.length, "tool call"), tools: countTools(tools) },
    running: chunk.some((entry) => entry.call?.status === "running"),
  };
}

/**
 * The runs `entries` show in, in order: each call joining the group of the calls by the same
 * agent just before it, or starting one; every other entry alone.
 */
export function groupToolCalls<E extends Grouped>(entries: readonly E[]): TimelineRun<E>[] {
  const starts = entries.flatMap((entry, index) =>
    isCall(entry) && isContinued(entries[index - 1], entry) ? [] : [index],
  );
  return starts.map((start, place) => makeRun(entries.slice(start, starts[place + 1])));
}

/** The group of `runs` holding the entry `id`, if one does. */
export function findHoldingGroup<E extends Grouped>(
  runs: readonly TimelineRun<E>[],
  id: number,
): ToolGroup<E> | null {
  const group = runs.find((run) => run.kind === "group" && run.ids.includes(id));
  return group?.kind === "group" ? group : null;
}

/**
 * `entries` in the order the timeline draws them, which the mark moves along: each group's tool
 * calls in its box, then its requests below it; every other entry where it stands.
 */
export function orderAsDrawn<E extends Grouped>(entries: readonly E[]): E[] {
  return groupToolCalls(entries).flatMap((run) =>
    run.kind === "group" ? [...run.calls, ...run.requests] : [run.entry],
  );
}
