import { findMark } from "../view/browsing";
import type { AppEvent, AppState } from "./app";
import { findDetailCall, findHeldTaskRow, INITIAL_STATE, reduce } from "./app";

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

function after(state: AppState, ...events: (AppEvent | AppEvent["kind"])[]): AppState {
  return events.reduce<AppState>(
    (each, event) =>
      reduce(each, typeof event === "string" ? ({ kind: event } as AppEvent) : event),
    state,
  );
}

const notice = { type: "notice", message: "hello" };
const read = {
  type: "tool_call_started",
  agent_id: null,
  turn_id: "u1",
  call_id: "k1",
  name: "Read",
  arguments: { file_path: "a.py" },
};

function onCall(): AppState {
  return after(viewing(read, notice), { kind: "markMoved", by: 1 }, { kind: "markMoved", by: -1 });
}

test("enter on a marked call opens the pane on it, closed, left and saying nothing", () => {
  const state = after(onCall(), "conversationEntered");

  expect(state.detail).toEqual({ kind: "open", note: null });
  expect(findDetailCall(state)?.name).toBe("Read");
});

test("enter on another entry leaves the pane closed", () => {
  expect(
    after(viewing(read, notice), { kind: "markMoved", by: 1 }, "conversationEntered").detail,
  ).toEqual({
    kind: "closed",
  });
});

test("the open pane follows the mark, showing no call on an entry without one", () => {
  const state = after(onCall(), "conversationEntered", { kind: "markMoved", by: 1 });

  expect(state.detail.kind).toBe("open");
  expect(findDetailCall(state)).toBeNull();
});

test("enter again on the open pane's call keeps it as it is", () => {
  const opened = after(onCall(), "conversationEntered");

  expect(after(opened, "conversationEntered")).toBe(opened);
});

test("clicking a call marks it and opens the pane; clicking another entry only marks it", () => {
  const clicked = after(viewing(read, notice), { kind: "entryMarked", id: 1 });

  expect(clicked.detail.kind).toBe("open");
  expect(after(viewing(read, notice), { kind: "entryMarked", id: 2 }).detail.kind).toBe("closed");
});

test("clicking an entry lets go of the held task list and the agent highlighted", () => {
  const state = viewing(read, notice);
  const holding = {
    ...state,
    taskList: { ...state.taskList, following: "picked" as const, highlighted: "7" },
    agentsPane: { ...state.agentsPane, highlighted: "agent-1" },
  };
  const clicked = after(holding, { kind: "entryMarked", id: 2 });

  expect(findMark(clicked.browsing, null)).toBe(2);
  expect(clicked.taskList).toMatchObject({ following: "following", highlighted: "7" });
  expect(clicked.agentsPane.highlighted).toBeNull();
});

test("esc closes the open pane, keeping the mark; again, clears the mark", () => {
  const closed = after(onCall(), "conversationEntered", "conversationEscaped");

  expect(closed.detail.kind).toBe("closed");
  expect(findDetailCall(closed)?.name).toBe("Read");
  const cleared = after(closed, "conversationEscaped");
  expect(findMark(cleared.browsing, null)).toBeNull();
  expect(findDetailCall(cleared)).toBeNull();
});

test("the open pane covers the sidebar, so a held list holds no row the keys act on", () => {
  const held = after(onCall(), { kind: "taskClicked", id: "7" }, { kind: "taskMoved", by: 1 });
  const opened = after(held, "conversationEntered");

  expect(opened.detail.kind).toBe("open");
  expect(findHeldTaskRow(opened)).toBeNull();
});

test("the open pane says a note, and stops; the closed one says nothing", () => {
  const noted = after(onCall(), "conversationEntered", { kind: "detailNoted", note: "Copied" });

  expect(noted.detail).toMatchObject({ note: "Copied" });
  expect(after(noted, { kind: "detailNoted", note: null }).detail).toMatchObject({ note: null });
  expect(after(onCall(), { kind: "detailNoted", note: "Copied" }).detail.kind).toBe("closed");
});

test("the close button closes the pane", () => {
  expect(after(onCall(), "conversationEntered", "detailClosed").detail.kind).toBe("closed");
});

test("switching tabs closes the pane", () => {
  const state = after(onCall(), "conversationEntered", { kind: "tabCycled", by: 1 });

  expect(state.detail).toEqual({ kind: "closed" });
});

test("a new snapshot closes the pane", () => {
  const state = after(onCall(), "conversationEntered", {
    kind: "received",
    envelope: {
      seq: 3,
      workspace: "w1",
      payload: { type: "snapshot", session: { id: "s1", name: "s1" }, transcript: [] as object[] },
    },
    at: 0,
  } as AppEvent);

  expect(state.detail).toEqual({ kind: "closed" });
});
