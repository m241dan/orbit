import type { BatchSummary, MergeHold } from "../protocol";
import {
  type AppEvent,
  type AppState,
  INITIAL_STATE,
  PICKER_OPENED,
  toWorkspace,
} from "../state/app";
import { NOWHERE } from "../state/place";
import { findOfferedActions, MORE_ACTIONS } from "../state/running";
import { NO_TAB_VIEW } from "../state/tabs";
import { openTaskEditor } from "../state/taskEditor";
import { WORKSPACE_ROLES } from "../testing/tabs";
import {
  type Confirm,
  confirmDeleteBatch,
  confirmDeleteReport,
  confirmDeleteSession,
  confirmRelease,
  confirmReset,
  confirmStopNow,
} from "../view/confirm";
import type { Command, Sending } from "./desk";
import { ACTION_KEYS, findActionKey, RunControl } from "./run-keys";

type Sent = [Command, Sending | undefined];

function control(): { run: RunControl; events: AppEvent[]; sent: Sent[] } {
  const events: AppEvent[] = [];
  const sent: Sent[] = [];
  const desk = { send: (command: Command, sending?: Sending) => sent.push([command, sending]) > 0 };
  const run = new RunControl({ desk, dispatch: (event) => events.push(event) });
  return { run, events, sent };
}

const SWEEP: BatchSummary = {
  name: "bug-sweep",
  state: "running",
  repos: [],
  spec: { name: "bug-sweep" },
};

const HOLDS: readonly MergeHold[] = [{ set: "stress", commit: "abc", reason: "Stress failed" }];

const VIEWING: AppState = {
  ...INITIAL_STATE,
  workspaces: [toWorkspace({ id: "w1", label: "w1", agents: [...WORKSPACE_ROLES], sessions: [] })],
  place: { ...NOWHERE, workspace: "w1", session: "s1" },
};

function showing(key: string): AppState {
  return { ...VIEWING, tabs: { ...NO_TAB_VIEW, active: key } };
}

function press(run: RunControl, state: AppState, key: string): void {
  const binding = run.keys(state).find((each) => each.key === key);
  if (binding === undefined) {
    throw new Error(`Nothing binds ${key}.`);
  }
  binding.run();
}

function commands(sent: readonly Sent[]): Command[] {
  return sent.map(([command]) => command);
}

test("the keys are listed, ctrl+f only while merges are held, ctrl+x not while typing", () => {
  const { run } = control();
  const shown = (state: AppState) =>
    run.keys(state).map(({ key, description, whileTyping }) => [key, description, whileTyping]);

  expect(shown(VIEWING)).toEqual([
    ["ctrl+r", "Run tasks", true],
    ["ctrl+s", "Stop run", true],
    ["ctrl+x", "Stop turn", false],
    ["alt+n", "Reset conversation", true],
  ]);
  expect(shown({ ...VIEWING, mergeHolds: HOLDS }).map(([key]) => key)).toEqual([
    "ctrl+r",
    "ctrl+f",
    "ctrl+s",
    "ctrl+x",
    "alt+n",
  ]);
});

test("ctrl+r runs the tasks, a refusal showing in the conversation", () => {
  const { run, events, sent } = control();

  press(run, VIEWING, "ctrl+r");
  sent[0]?.[1]?.why?.("Nothing to run");

  expect(commands(sent)).toEqual([{ type: "run_tasks" }]);
  expect(events).toEqual([{ kind: "refusalShown", message: "Nothing to run" }]);
});

test("ctrl+r does nothing while the task run works", () => {
  const { run, sent } = control();
  const working = { ...VIEWING, conversation: { ...VIEWING.conversation, busy: { work: true } } };

  press(run, working, "ctrl+r");

  expect(sent).toEqual([]);
});

test("ctrl+s stops the work lane on any tab", () => {
  const { run, sent } = control();

  press(run, showing("architect"), "ctrl+s");

  expect(commands(sent)).toEqual([{ type: "cancel_turn", lane: "work" }]);
});

test.each([
  ["architect", "architect"],
  ["coder", "planner"],
])("ctrl+x on the %s's tab stops the %s's lane", (tab, lane) => {
  const { run, sent } = control();

  press(run, showing(tab), "ctrl+x");

  expect(commands(sent)).toEqual([{ type: "cancel_turn", lane }]);
});

test("alt+n asks before resetting the shown tab's role", () => {
  const { run, events, sent } = control();

  press(run, showing("architect"), "alt+n");

  expect(events).toEqual([{ kind: "confirmOpened", confirm: confirmReset("architect") }]);
  expect(sent).toEqual([]);
});

test("ctrl+f asks before releasing the holds", () => {
  const { run, events } = control();

  press(run, { ...VIEWING, mergeHolds: HOLDS }, "ctrl+f");

  expect(events).toEqual([{ kind: "confirmOpened", confirm: confirmRelease(HOLDS) }]);
});

test("releasing while no merges are held asks nothing", () => {
  const { run, events } = control();

  run.act(VIEWING, "release");

  expect(events).toEqual([]);
});

test("y closes the confirmation and sends its command", () => {
  const { run, events, sent } = control();
  const confirming = { ...VIEWING, confirm: confirmReset("planner") };

  run
    .confirmKeys(confirming)
    .find(({ key }) => key === "y")
    ?.run();

  expect(events).toEqual([{ kind: "confirmClosed" }]);
  expect(commands(sent)).toEqual([{ type: "reset_conversation", agent: "planner" }]);
});

test.each(["n", "esc"])("%s closes the confirmation and sends nothing", (key) => {
  const { run, events, sent } = control();
  const confirming = { ...VIEWING, confirm: confirmReset("planner") };

  run
    .confirmKeys(confirming)
    .find((binding) => binding.key === key)
    ?.run();

  expect(events).toEqual([{ kind: "confirmClosed" }]);
  expect(sent).toEqual([]);
});

function answerYes(confirm: Confirm): { events: AppEvent[]; sent: Sent[] } {
  const { run, events, sent } = control();
  run.answer({ ...VIEWING, confirm }, true);
  return { events, sent };
}

const REPORT = { id: 7, title: "Timings", author: "experimenter", time: "2026-01-01T00:00:00Z" };

test.each([
  ["delete", confirmDeleteBatch("bug-sweep"), { type: "delete_batch", name: "bug-sweep" }],
  ["stop now", confirmStopNow(SWEEP), { type: "stop_batch", name: "bug-sweep", mode: "now" }],
])(
  "a confirmed batch %s clears the batch note and shows its refusal there",
  (_act, confirm, command) => {
    const { events, sent } = answerYes(confirm);
    sent[0]?.[1]?.why?.("Still running");

    expect(commands(sent)).toEqual([command]);
    expect(events).toEqual([
      { kind: "confirmClosed" },
      { kind: "batchNoted", note: null },
      { kind: "batchNoted", note: "Still running" },
    ]);
  },
);

test("a confirmed report delete drops the report once accepted, and shows a refusal", () => {
  const { events, sent } = answerYes(confirmDeleteReport(REPORT));
  const sending = sent[0]?.[1];
  sending?.accepted?.({ type: "command_accepted", command_id: "c1" });
  sending?.why?.("No such report");

  expect(commands(sent)).toEqual([{ type: "delete_report", id: 7 }]);
  expect(events).toEqual([
    { kind: "confirmClosed" },
    { kind: "reportDeleted", id: 7 },
    { kind: "refusalShown", message: "No such report" },
  ]);
});

test("a confirmed session delete is sent from the sessions list's place, refused under it", () => {
  const from = { workspace: "w2", session: "s9" };
  const { events, sent } = answerYes(confirmDeleteSession("old", "s2", from));
  sent[0]?.[1]?.why?.("Busy");

  expect(sent).toEqual([
    [
      { type: "delete_session", session_id: "s2" },
      { why: expect.any(Function), spot: from },
    ],
  ]);
  expect(events).toEqual([
    { kind: "confirmClosed" },
    { kind: "changeRefused", workspace: "w2", why: "Busy" },
  ]);
});

test("answering with no confirmation open sends nothing", () => {
  const { run, sent } = control();

  run.answer(VIEWING, true);

  expect(sent).toEqual([]);
});

test("the top bar, its ⋯ menu and the panel header offer every action whose key would act", () => {
  const { run } = control();
  const working = { ...VIEWING, conversation: { ...VIEWING.conversation, busy: { work: true } } };

  expect([...run.offers({ ...VIEWING, mergeHolds: HOLDS })].sort()).toEqual(
    ["release", "reset", "run", "stopRun", "stopTurn"].sort(),
  );
  expect([...run.offers(working)].sort()).toEqual(["reset", "stopRun", "stopTurn"]);
});

test.each<[string, AppState]>([
  ["before a session is viewed", INITIAL_STATE],
  ["with the workspace picker open", { ...VIEWING, picker: PICKER_OPENED }],
  [
    "while asking whether the link is lost",
    { ...VIEWING, link: { kind: "reconnecting", url: "wss://cp/", since: 0 }, asking: "lost" },
  ],
  ["off the live page", { ...VIEWING, page: "disconnected" }],
  ["while the why modal shows", { ...VIEWING, why: { id: "1", task: { prompt: "go" } } }],
  ["while the task editor is open", { ...VIEWING, editor: openTaskEditor(1, null, null, null) }],
  ["while a confirmation shows", { ...VIEWING, confirm: confirmReset("planner") }],
])("nothing is bound or offered %s", (_, state) => {
  const { run } = control();

  expect(run.keys(state)).toEqual([]);
  expect(run.offers(state).size).toBe(0);
});

test("the ⋯ menu's items come as Stop turn, Reset, Release hold, each with its key", () => {
  expect(
    MORE_ACTIONS.map((action) => findActionKey(action)).map(({ label, key }) => `${label} ${key}`),
  ).toEqual(["Stop turn ctrl+x", "Reset alt+n", "Release hold ctrl+f"]);
  expect(findActionKey("run").key).toBe("ctrl+r");
  expect(findActionKey("stopRun").key).toBe("ctrl+s");
});

test.each<[string, AppState]>([
  ["viewing a session", VIEWING],
  ["while merges are held", { ...VIEWING, mergeHolds: HOLDS }],
  [
    "while the task run works",
    { ...VIEWING, conversation: { ...VIEWING.conversation, busy: { work: true } } },
  ],
  ["while a confirmation shows", { ...VIEWING, confirm: confirmReset("planner") }],
  ["before a session is viewed", INITIAL_STATE],
])("the buttons offer what the domain offers, and a key binds for each %s", (_, state) => {
  const { run } = control();
  const offered = findOfferedActions(state);
  const bound = new Set(
    run.keys(state).map(({ key }) => ACTION_KEYS.find((each) => each.key === key)?.action),
  );

  expect(run.offers(state)).toEqual(offered);
  expect([...offered].every((action) => bound.has(action))).toBe(true);
});
