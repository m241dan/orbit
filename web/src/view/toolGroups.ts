import type { ToolCall } from "./toolCalls";
import { countNoun } from "./wording";

export interface Grouped {
  readonly id: number;
  readonly agent: string | null;
  readonly call: ToolCall | null;
}

export interface GroupSummary {
  readonly calls: string;
  readonly tools: string;
}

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

export interface LoneEntry<E extends Grouped> {
  readonly kind: "entry";
  readonly entry: E;
}

export type TimelineRun<E extends Grouped> = ToolGroup<E> | LoneEntry<E>;

function isCall(entry: Grouped): boolean {
  return entry.call !== null;
}

function isRequest(entry: Grouped): boolean {
  return entry.call?.kind === "request";
}

function isContinued(before: Grouped | undefined, entry: Grouped): boolean {
  return before !== undefined && isCall(before) && before.agent === entry.agent;
}

function countTools(calls: readonly ToolCall[]): string {
  const names = [...new Set(calls.map((call) => call.name))];
  return names
    .map((name) => {
      const count = calls.filter((call) => call.name === name).length;
      return count === 1 ? name : `${name} ×${count}`;
    })
    .join(" · ");
}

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

export function groupToolCalls<E extends Grouped>(entries: readonly E[]): TimelineRun<E>[] {
  const starts = entries.flatMap((entry, index) =>
    isCall(entry) && isContinued(entries[index - 1], entry) ? [] : [index],
  );
  return starts.map((start, place) => makeRun(entries.slice(start, starts[place + 1])));
}

export function findHoldingGroup<E extends Grouped>(
  runs: readonly TimelineRun<E>[],
  id: number,
): ToolGroup<E> | null {
  const group = runs.find((run) => run.kind === "group" && run.ids.includes(id));
  return group?.kind === "group" ? group : null;
}

export function orderAsDrawn<E extends Grouped>(entries: readonly E[]): E[] {
  return groupToolCalls(entries).flatMap((run) =>
    run.kind === "group" ? [...run.calls, ...run.requests] : [run.entry],
  );
}
