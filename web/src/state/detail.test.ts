/** The conversation's detail pane, as the app's state opens, moves and closes it. */

import type { AppEvent, AppState } from "./app";
import { findDetailCall, INITIAL_STATE, reduce } from "./app";

/** The app viewing session s1 on w1, whose transcript holds `payloads`. */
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

/** `state` once each of `kinds` happened, events without fields. */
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

/** The app viewing a Read call then a notice, the conversation active on the call. */
function onCall(): AppState {
  return after(viewing(read, notice), "conversationEntered", { kind: "markMoved", by: -1 });
}

test("enter on a marked call opens the pane on it, closed, left and saying nothing", () => {
  const state = after(onCall(), "conversationEntered");

  expect(state.detail).toEqual({ kind: "open", focus: "left", note: null });
  expect(findDetailCall(state)?.name).toBe("Read");
});

test("enter on another entry leaves the pane closed", () => {
  expect(after(viewing(read, notice), "conversationEntered", "conversationEntered").detail).toEqual(
    {
      kind: "closed",
    },
  );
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

test("esc on the active conversation closes the open pane, staying active", () => {
  const state = after(onCall(), "conversationEntered", "conversationEscaped");

  expect(state.detail.kind).toBe("closed");
  expect(state.browsing.focus).toBe("active");
});

test("esc on the conversation left lets go of its mark and closes the pane", () => {
  const state = after(
    onCall(),
    "conversationEntered",
    "detailActivated",
    { kind: "windowSelected", window: "conversation" },
    "conversationEscaped",
  );

  expect(state.detail.kind).toBe("closed");
  expect(findDetailCall(state)).toBeNull();
});

test("tab activates the pane, leaving the conversation holding its mark", () => {
  const state = after(onCall(), "conversationEntered", "detailActivated");

  expect(state.selected).toBe("detail");
  expect(state.detail).toMatchObject({ focus: "active" });
  expect(state.browsing.focus).toBe("left");
  expect(findDetailCall(state)?.name).toBe("Read");
});

test("esc on the active pane leaves it open; again, closes it, the conversation selected", () => {
  const left = after(onCall(), "conversationEntered", "detailActivated", "detailEscaped");

  expect(left.detail).toMatchObject({ kind: "open", focus: "left" });
  expect(left.selected).toBe("detail");
  expect(after(left, "detailEscaped")).toMatchObject({
    detail: { kind: "closed" },
    selected: "conversation",
  });
});

test("selecting the conversation leaves the pane, open", () => {
  const state = after(onCall(), "conversationEntered", "detailActivated", {
    kind: "windowSelected",
    window: "conversation",
  });

  expect(state.selected).toBe("conversation");
  expect(state.detail).toMatchObject({ kind: "open", focus: "left" });
});

test("the open pane covers the sidebar, whose windows can't be selected", () => {
  const state = after(onCall(), "conversationEntered", "detailActivated");

  for (const window of ["tasks", "steps", "agents"] as const) {
    expect(after(state, { kind: "windowSelected", window })).toBe(state);
  }
});

test("the closed pane can't be selected or activated", () => {
  const state = onCall();

  expect(after(state, { kind: "windowSelected", window: "detail" })).toBe(state);
  expect(after(state, "detailActivated")).toMatchObject({
    selected: "conversation",
    detail: { kind: "closed" },
  });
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

test("switching tabs closes the pane, the conversation selected", () => {
  const state = after(onCall(), "conversationEntered", "detailActivated", {
    kind: "tabCycled",
    by: 1,
  });

  expect(state).toMatchObject({ detail: { kind: "closed" }, selected: "conversation" });
});

test("a new snapshot closes the pane, the conversation selected", () => {
  const state = after(onCall(), "conversationEntered", "detailActivated", {
    kind: "received",
    envelope: {
      seq: 3,
      workspace: "w1",
      payload: { type: "snapshot", session: { id: "s1", name: "s1" }, transcript: [] as object[] },
    },
    at: 0,
  } as AppEvent);

  expect(state.detail).toEqual({ kind: "closed" });
  expect(state.selected).toBe("conversation");
});
