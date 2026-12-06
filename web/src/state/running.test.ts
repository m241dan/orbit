/** What the app's state holds for running and stopping: merge holds, confirmations, refusals. */

import { confirmReset } from "../view/confirm";
import { type AppEvent, type AppState, INITIAL_STATE, reduce } from "./app";

const HOLD = { set: "stress", commit: "abc", reason: "Stress failed" };

/** The event of `payload` coming, of s1 on w1. */
function received(payload: object, session: string | null = "s1"): AppEvent {
  const envelope = { seq: 1, workspace: "w1", session, payload };
  return { kind: "received", envelope, at: 0 } as AppEvent;
}

/** `state` once each of `events` happened. */
function after(state: AppState, ...events: AppEvent[]): AppState {
  return events.reduce<AppState>(reduce, state);
}

/** The app viewing s1 on w1, whose Snapshot holds merges as `holds` says. */
function viewing(holds: object[] = []): AppState {
  return after(
    INITIAL_STATE,
    { kind: "attachSent", attach: { type: "attach", workspace: "w1", session: "s1" } },
    received({ type: "snapshot", session: { id: "s1", name: "s1" }, merge_holds: holds }),
  );
}

/** A change of session `session`'s state, holding merges as `holds` says. */
function changed(session: string, holds?: object[]): AppEvent {
  const state = { type: "session_state_changed", session, active: true, state: "idle", viewers: 1 };
  return received(holds === undefined ? state : { ...state, merge_holds: holds }, session);
}

test("the snapshot gives the holds on merges, and the session's changes follow them", () => {
  const held = viewing([HOLD]);

  expect(held.mergeHolds).toEqual([HOLD]);
  expect(after(held, changed("s1")).mergeHolds).toEqual([]);
  expect(after(viewing(), changed("s1", [HOLD])).mergeHolds).toEqual([HOLD]);
});

test("another session's changes leave the holds as they are", () => {
  expect(after(viewing([HOLD]), changed("s2", [])).mergeHolds).toEqual([HOLD]);
});

test("a confirmation opens and closes", () => {
  const confirm = confirmReset("planner");
  const asked = after(viewing(), { kind: "confirmOpened", confirm });

  expect(asked.confirm).toBe(confirm);
  expect(after(asked, { kind: "confirmClosed" }).confirm).toBeNull();
});

test("a refusal shows in the conversation as an error that's no agent's", () => {
  const shown = after(viewing(), { kind: "refusalShown", message: "Nothing to run" });

  expect(shown.conversation.entries.map(({ text, kind, agent }) => [text, kind, agent])).toEqual([
    ["Nothing to run", "error", null],
  ]);
});
