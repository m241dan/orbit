import type { BatchSummary, MergeHold } from "../protocol";
import { type AppEvent, type AppState, INITIAL_STATE } from "../state/app";
import { NOWHERE } from "../state/place";
import { listMoreActions } from "../state/running";
import { NO_TAB_VIEW } from "../state/tabs";
import { press, type Sent } from "../testing/control";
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
import { findActionKey, RunControl } from "./run-keys";

function control(state: AppState = VIEWING): { run: RunControl; events: AppEvent[]; sent: Sent[] } {
  const events: AppEvent[] = [];
  const sent: Sent[] = [];
  const desk = { send: (command: Command, sending?: Sending) => sent.push([command, sending]) > 0 };
  const run = new RunControl({ desk, dispatch: (event) => events.push(event), read: () => state });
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
  workspaces: [
    {
      id: "w1",
      label: "w1",
      path: null,
      readOnly: false,
      managed: false,
      sessions: [],
      agents: [...WORKSPACE_ROLES],
      mappedSkills: [],
    },
  ],
  place: { ...NOWHERE, workspace: "w1", session: "s1" },
};

function showing(key: string): AppState {
  return { ...VIEWING, tabs: { ...NO_TAB_VIEW, active: key } };
}

function commands(sent: readonly Sent[]): Command[] {
  return sent.map(([command]) => command);
}

test("the keys are listed, ctrl+f only while merges are held, ctrl+x not while typing", () => {
  const shown = (state: AppState) =>
    control(state)
      .run.keys()
      .map(({ key, description, whileTyping }) => [key, description, whileTyping]);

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

test("ctrl+r runs the tasks, leaving a refusal to the desk", () => {
  const { run, sent } = control(VIEWING);

  press(run.keys(), "ctrl+r");

  expect(sent).toEqual([[{ type: "run_tasks" }, undefined]]);
});

test("ctrl+r does nothing while the task run works", () => {
  const working = { ...VIEWING, conversation: { ...VIEWING.conversation, busy: { work: true } } };
  const { run, sent } = control(working);

  press(run.keys(), "ctrl+r");

  expect(sent).toEqual([]);
});

test("ctrl+s stops the work lane on any tab", () => {
  const { run, sent } = control(showing("architect"));

  press(run.keys(), "ctrl+s");

  expect(commands(sent)).toEqual([{ type: "cancel_turn", lane: "work" }]);
});

test.each([
  ["architect", "architect"],
  ["coder", "planner"],
])("ctrl+x on the %s's tab stops the %s's lane", (tab, lane) => {
  const { run, sent } = control(showing(tab));

  press(run.keys(), "ctrl+x");

  expect(commands(sent)).toEqual([{ type: "cancel_turn", lane }]);
});

test("alt+n asks before resetting the shown tab's role", () => {
  const { run, events, sent } = control(showing("architect"));

  press(run.keys(), "alt+n");

  expect(events).toEqual([{ kind: "confirmOpened", confirm: confirmReset("architect") }]);
  expect(sent).toEqual([]);
});

test("ctrl+f asks before releasing the holds", () => {
  const { run, events } = control({ ...VIEWING, mergeHolds: HOLDS });

  press(run.keys(), "ctrl+f");

  expect(events).toEqual([{ kind: "confirmOpened", confirm: confirmRelease(HOLDS) }]);
});

test("releasing while no merges are held asks nothing", () => {
  const { run, events } = control();

  run.act("release");

  expect(events).toEqual([]);
});

test("y closes the confirmation and sends its command", () => {
  const { run, events, sent } = control({ ...VIEWING, confirm: confirmReset("planner") });

  run
    .confirmKeys()
    .find(({ key }) => key === "y")
    ?.run();

  expect(events).toEqual([{ kind: "confirmClosed" }]);
  expect(commands(sent)).toEqual([{ type: "reset_conversation", agent: "planner" }]);
});

test.each(["n", "esc"])("%s closes the confirmation and sends nothing", (key) => {
  const { run, events, sent } = control({ ...VIEWING, confirm: confirmReset("planner") });

  run
    .confirmKeys()
    .find((binding) => binding.key === key)
    ?.run();

  expect(events).toEqual([{ kind: "confirmClosed" }]);
  expect(sent).toEqual([]);
});

function answerYes(confirm: Confirm): { events: AppEvent[]; sent: Sent[] } {
  const { run, events, sent } = control({ ...VIEWING, confirm });
  run.answer(true);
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

test("a confirmed report delete drops the report once accepted, leaving a refusal to the desk", () => {
  const { events, sent } = answerYes(confirmDeleteReport(REPORT));
  const sending = sent[0]?.[1];
  sending?.accepted?.({ type: "command_accepted", command_id: "c1" });

  expect(sent).toEqual([[{ type: "delete_report", id: 7 }, { accepted: expect.any(Function) }]]);
  expect(events).toEqual([{ kind: "confirmClosed" }, { kind: "reportDeleted", id: 7 }]);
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

  run.answer(true);

  expect(sent).toEqual([]);
});

test("nothing is bound or offered before a session is viewed", () => {
  const { run } = control(INITIAL_STATE);

  expect(run.keys()).toEqual([]);
  expect(run.offers().size).toBe(0);
});

test("the ⋯ menu's items come as Stop turn, Reset, Release hold, each with its key", () => {
  expect(
    listMoreActions(HOLDS, new Set())
      .actions.map((action) => findActionKey(action))
      .map(({ label, key }) => `${label} ${key}`),
  ).toEqual(["Stop turn ctrl+x", "Reset alt+n", "Release hold ctrl+f"]);
  expect(findActionKey("run").key).toBe("ctrl+r");
  expect(findActionKey("stopRun").key).toBe("ctrl+s");
});
