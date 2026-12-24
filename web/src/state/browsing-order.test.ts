import { findMark } from "../view/browsing";
import type { AppEvent, AppState } from "./app";
import { INITIAL_STATE, reduce } from "./app";

function viewing(...payloads: object[]): AppState {
  const transcript = payloads.map((payload, index) => ({ seq: index + 1, session: "s1", payload }));
  const events = [
    {
      kind: "received",
      envelope: {
        seq: 1,
        payload: {
          type: "catalog",
          agents: [],
          lanes: [],
          triggers: [],
          workspaces: [
            { id: "w1", label: "w1", sessions: [{ id: "s1", name: "s1", active: true }] },
          ],
        },
      },
      at: 0,
    },
    { kind: "attachSent", attach: { type: "attach", workspace: "w1", session: "s1" } },
    {
      kind: "received",
      envelope: {
        seq: 2,
        workspace: "w1",
        payload: { type: "snapshot", session: { id: "s1", name: "s1" }, transcript },
      },
      at: 0,
    },
  ] as AppEvent[];
  return events.reduce(reduce, INITIAL_STATE);
}

function after(state: AppState, ...events: AppEvent[]): AppState {
  return events.reduce(reduce, state);
}

function called(callId: string, name: string): object[] {
  const ids = { agent_id: "agent-3", turn_id: "u1", call_id: callId };
  return [
    { type: "tool_call_started", ...ids, name, arguments: {} },
    { type: "tool_call_finished", ...ids, output: "ok" },
  ];
}

function asked(tool: string): object[] {
  const ids = { agent_id: "agent-3", request_id: "r1" };
  return [
    { type: "agent_request", ...ids, tool, arguments: {} },
    { type: "agent_reply", ...ids, text: "ok" },
  ];
}

const notice = (message: string) => ({ type: "notice", message });

function markFirst(): AppState {
  const state = viewing(
    notice("before"),
    ...called("k1", "Read"),
    ...asked("report_progress"),
    ...called("k2", "Grep"),
    notice("after"),
  );
  return reduce(state, { kind: "entryMarked", id: state.conversation.entries[0]?.id as number });
}

function findMarked(state: AppState): string {
  const mark = findMark(state.browsing, null);
  const entry = state.conversation.entries.find((each) => each.id === mark);
  const text = entry === undefined ? "" : (entry.call?.name ?? entry.text);
  const words = ["before", "after", "Read", "Grep", "report_progress"];
  return words.find((word) => text.includes(word)) ?? text;
}

function walk(state: AppState, by: 1 | -1, steps: number): string[] {
  return Array.from({ length: steps }).reduce<[AppState, string[]]>(
    ([each, texts]) => {
      const moved = reduce(each, { kind: "markMoved", by });
      return [moved, [...texts, findMarked(moved)]];
    },
    [state, []],
  )[1];
}

test("j steps through a group's calls, then its requests, then past it, and k walks back", () => {
  const end = after(
    markFirst(),
    ...Array.from({ length: 4 }, () => ({ kind: "markMoved", by: 1 }) as const),
  );

  expect(findMarked(markFirst())).toBe("before");
  expect(walk(markFirst(), 1, 4)).toEqual(["Read", "Grep", "report_progress", "after"]);
  expect(walk(end, -1, 4)).toEqual(["report_progress", "Grep", "Read", "before"]);
});

test("the mark landing on a collapsed group's call expands it, on its request leaves it", () => {
  const onRead = reduce(markFirst(), { kind: "markMoved", by: 1 });
  const onGrep = reduce(onRead, { kind: "markMoved", by: 1 });
  const group = findMark(onRead.browsing, null) as number;
  const onRequest = after(
    onGrep,
    { kind: "groupToggled", id: group },
    { kind: "markMoved", by: 1 },
  );

  expect(markFirst().browsing.collapses.size).toBe(0);
  expect([...onRead.browsing.collapses.values()]).toEqual(["expanded"]);
  expect(findMarked(onRequest)).toBe("report_progress");
  expect([...onRequest.browsing.collapses.values()]).toEqual(["collapsed"]);
});
