/** What the app's state holds for running and stopping: merge holds, confirmations, refusals. */

import type { MergeHold } from "../protocol";
import { confirmReset } from "../view/confirm";
import { type AppEvent, type AppState, INITIAL_STATE, PICKER_OPENED, reduce } from "./app";
import { findBoundActions, findOfferedActions, listMoreActions, type RunAction } from "./running";
import { openTaskEditor } from "./taskEditor";

const HOLD: MergeHold = { set: "stress", commit: "abc", reason: "Stress failed" };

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

/** The app viewing s1 on w1 with nothing over it. */
const VIEWING: AppState = { ...viewing(), link: { kind: "connected", url: "wss://cp/" } };

const WORKING: AppState = {
  ...VIEWING,
  conversation: { ...VIEWING.conversation, busy: { work: true } },
};

test.each<[string, AppState]>([
  ["before a session is viewed", INITIAL_STATE],
  ["with the workspace picker open", { ...VIEWING, picker: PICKER_OPENED }],
  ["off the live page", { ...VIEWING, page: "disconnected" }],
  ["while asking whether to keep trying", { ...VIEWING, asking: "lost" }],
  ["while a confirmation shows", { ...VIEWING, confirm: confirmReset("planner") }],
  ["while the why modal shows", { ...VIEWING, why: { id: "1", task: { prompt: "go" } } }],
  ["while the task editor is open", { ...VIEWING, editor: openTaskEditor(1, null, null, null) }],
])("no action is bound or offered %s", (_, state) => {
  expect(findBoundActions(state).size).toBe(0);
  expect(findOfferedActions(state).size).toBe(0);
});

test("with the session picker open, no action is offered", () => {
  const picking = after(VIEWING, { kind: "sessionsOpened", workspace: "w1" });

  expect(findOfferedActions(picking).size).toBe(0);
});

test.each<[string, AppState, RunAction[], RunAction[]]>([
  [
    "viewing a session",
    VIEWING,
    ["run", "stopRun", "stopTurn", "reset"],
    ["run", "stopRun", "stopTurn", "reset"],
  ],
  [
    "while merges are held",
    { ...VIEWING, mergeHolds: [HOLD] },
    ["run", "stopRun", "stopTurn", "reset", "release"],
    ["run", "stopRun", "stopTurn", "reset", "release"],
  ],
  [
    "while the task run works",
    WORKING,
    ["run", "stopRun", "stopTurn", "reset"],
    ["stopRun", "stopTurn", "reset"],
  ],
])("%s, the actions bound and offered are those that apply", (_, state, bound, offered) => {
  expect([...findBoundActions(state)]).toEqual(bound);
  expect([...findOfferedActions(state)]).toEqual(offered);
});

test.each<[string, MergeHold[], RunAction[], RunAction[], boolean]>([
  ["no holds, nothing offered", [], [], ["stopTurn", "reset"], false],
  ["no holds, reset offered", [], ["reset"], ["stopTurn", "reset"], true],
  ["no holds, only release offered", [], ["release"], ["stopTurn", "reset"], false],
  ["holds, nothing offered", [HOLD], [], ["stopTurn", "reset", "release"], false],
  ["holds, only run offered", [HOLD], ["run"], ["stopTurn", "reset", "release"], false],
  ["holds, only release offered", [HOLD], ["release"], ["stopTurn", "reset", "release"], true],
])(
  "with %s, the ⋯ menu lists and enables the actions its keys run",
  (_, holds, offered, actions, enabled) => {
    expect(listMoreActions(holds, new Set(offered))).toEqual({
      actions,
      enabled,
    });
  },
);
