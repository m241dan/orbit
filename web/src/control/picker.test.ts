/**
 * Picking and removing workspaces, binding the picker's keys, and watching the control-plane
 * stream.
 */

import type { BatchSummary, CommandEnvelope } from "../protocol";
import {
  type AppEvent,
  type AppState,
  INITIAL_STATE,
  listPickerRows,
  PICKER_OPENED,
  type Workspace,
} from "../state/app";
import { NOWHERE } from "../state/place";
import type { Binding } from "./bindings";
import { CommandDesk } from "./desk";
import { WorkspacePicking } from "./picker";

function workspace(id: string): Workspace {
  return {
    id,
    label: id,
    path: null,
    readOnly: false,
    managed: false,
    sessions: [],
    agents: [],
    mappedSkills: [],
  };
}

const OPEN: AppState = {
  ...INITIAL_STATE,
  workspaces: [workspace("w1"), workspace("w2")],
  picker: { ...PICKER_OPENED, highlighted: 1 },
};

const VIEWING: AppState = {
  ...OPEN,
  picker: { kind: "closed" },
  place: { ...NOWHERE, workspace: "w1", session: "s1" },
};

/** A picker over a desk over a fake link, recording what's sent and dispatched. */
function pickerOver() {
  const sent: CommandEnvelope[] = [];
  const events: AppEvent[] = [];
  const desk = new CommandDesk({
    send: (envelope) => sent.push(envelope),
    newId: () => `c${sent.length + 1}`,
    spot: () => NOWHERE,
    show: () => {},
  });
  const picking = new WorkspacePicking({ desk, dispatch: (event) => events.push(event) });
  return { picking, sent, events, desk };
}

/** The open picker of `OPEN` asking whether to stop serving `entry`. */
function askRemoving(entry: Workspace): AppState {
  return { ...OPEN, picker: { ...PICKER_OPENED, removing: { kind: "asking", workspace: entry } } };
}

/** Run the binding of `key` among `bindings`. */
function press(bindings: readonly Binding[], key: string): void {
  const binding = bindings.find((each) => each.key === key);
  if (binding === undefined) {
    throw new Error(`Nothing binds ${key}.`);
  }
  binding.run();
}

test("picking a listed workspace opens its session picker", () => {
  const { picking, events } = pickerOver();

  picking.pick(OPEN, 1);

  expect(events).toEqual([{ kind: "sessionsOpened", workspace: "w2" }]);
});

test("picking a row past the list does nothing", () => {
  const { picking, events, sent } = pickerOver();

  picking.pick(OPEN, 4);

  expect(events).toEqual([]);
  expect(sent).toEqual([]);
});

/** An open picker listing the workspace `w1`, then a clone of `y`, then its fixed rows. */
const WITH_CLONE: AppState = {
  ...INITIAL_STATE,
  workspaces: [workspace("w1")],
  cloning: [
    {
      type: "workspace_cloning",
      url: "https://h/y.git",
      name: "y",
      phase: "Receiving objects",
      percent: 42,
    },
  ],
  picker: PICKER_OPENED,
};

test("the picker with a clone lists the workspace, the clone, then its fixed rows", () => {
  expect(listPickerRows(WITH_CLONE).map((row) => row.kind)).toEqual([
    "workspace",
    "cloning",
    "start",
    "add",
  ]);
});

test("picking a clone's row does nothing", () => {
  const { picking, events, sent } = pickerOver();

  picking.pick(WITH_CLONE, 1);

  expect(events).toEqual([]);
  expect(sent).toEqual([]);
});

test("a clicked clone's row takes the highlight and nothing else", () => {
  const { picking, events, sent } = pickerOver();

  picking.click(WITH_CLONE, 1);

  expect(events).toEqual([{ kind: "pickerHighlighted", index: 1 }]);
  expect(sent).toEqual([]);
});

test("picking Add a path or URL… opens the explorer", () => {
  const { picking, events } = pickerOver();

  picking.pick(WITH_CLONE, 3);

  expect(events[0]).toEqual({ kind: "explorerOpened" });
});

test("a focused row takes the highlight and nothing else", () => {
  const { picking, events, sent } = pickerOver();

  picking.highlight(1);

  expect(events).toEqual([{ kind: "pickerHighlighted", index: 1 }]);
  expect(sent).toEqual([]);
});

test("a clicked row takes the highlight and is picked", () => {
  const { picking, events } = pickerOver();

  picking.click(OPEN, 0);

  expect(events).toEqual([
    { kind: "pickerHighlighted", index: 0 },
    { kind: "sessionsOpened", workspace: "w1" },
  ]);
});

test.each([
  ["j", 1],
  ["down", 1],
  ["k", -1],
  ["up", -1],
])("%s moves the picker's highlight by %i", (key, by) => {
  const { picking, events } = pickerOver();

  press(picking.keys(OPEN), key);

  expect(events).toEqual([{ kind: "pickerMoved", by }]);
});

test("enter picks the highlighted workspace", () => {
  const { picking, events } = pickerOver();

  press(picking.keys(OPEN), "enter");

  expect(events).toEqual([{ kind: "sessionsOpened", workspace: "w2" }]);
});

test("esc closes the picker", () => {
  const { picking, events } = pickerOver();

  press(picking.keys(OPEN), "esc");

  expect(events).toEqual([{ kind: "pickerClosed" }]);
});

test("the closed picker binds no keys", () => {
  expect(pickerOver().picking.keys(VIEWING)).toEqual([]);
});

test("watching sends Watch of the control-plane stream, and stopping a Watch of none", () => {
  const { picking, sent } = pickerOver();

  const stop = picking.watch();
  expect(sent.map((envelope) => envelope.payload)).toEqual([
    { type: "watch", streams: ["control_plane"] },
  ]);
  stop();

  expect(sent.map((envelope) => envelope.payload)).toEqual([
    { type: "watch", streams: ["control_plane"] },
    { type: "watch", streams: [] },
  ]);
});

test("x asks whether to stop serving the highlighted workspace", () => {
  const { picking, events } = pickerOver();

  press(picking.keys(OPEN), "x");

  expect(events).toEqual([{ kind: "removeAsked", workspace: workspace("w2") }]);
});

test("removing Add a path or URL… or a row past the list asks nothing", () => {
  const { picking, events } = pickerOver();

  picking.remove(OPEN, 2);
  picking.remove(OPEN, 5);

  expect(events).toEqual([]);
});

test("removing a clone's row asks nothing", () => {
  const { picking, events } = pickerOver();
  const cloning: AppState = {
    ...OPEN,
    cloning: [
      {
        type: "workspace_cloning",
        url: "https://h/y.git",
        name: "y",
        phase: "Receiving objects",
        percent: 42,
      },
    ],
  };
  expect(listPickerRows(cloning)[2]?.kind).toBe("cloning");

  picking.remove(cloning, 2);

  expect(events).toEqual([]);
});

test("a remove button highlights its row and asks whether to stop serving its workspace", () => {
  const { picking, events } = pickerOver();

  picking.clickRemove(OPEN, 0);

  expect(events).toEqual([
    { kind: "pickerHighlighted", index: 0 },
    { kind: "removeAsked", workspace: workspace("w1") },
  ]);
});

test.each([
  ["Keep its sessions", false],
  ["Delete its sessions too", true],
])("choosing %s sends RemoveWorkspace, purge %s, clearing the note", (choice, purge) => {
  const { picking, events, sent } = pickerOver();

  picking.answer(askRemoving(workspace("w2")), choice);

  expect(events).toEqual([{ kind: "removeAnswered" }, { kind: "pickerNoted", note: null }]);
  expect(sent.map((envelope) => envelope.payload)).toEqual([
    { type: "remove_workspace", workspace: "w2", purge },
  ]);
});

test("a refused removal is noted under the picker's list", () => {
  const { picking, events, desk } = pickerOver();

  picking.answer(askRemoving(workspace("w2")), "Keep its sessions");
  desk.answer({ type: "command_refused", command_id: "c1", code: "busy", message: "Busy." });

  expect(events.at(-1)).toEqual({ kind: "pickerNoted", note: "Busy." });
});

test("esc, while the picker asks, cancels, sending nothing", () => {
  const { picking, events, sent } = pickerOver();

  const keys = picking.keys(askRemoving(workspace("w2")));
  press(keys, "esc");

  expect(keys.map((binding) => binding.key)).toEqual(["esc"]);
  expect(events).toEqual([{ kind: "removeAnswered" }]);
  expect(sent).toEqual([]);
});

test("an answer while the picker asks nothing sends nothing", () => {
  const { picking, sent } = pickerOver();

  picking.answer(OPEN, "Keep its sessions");
  picking.answer(VIEWING, "Keep its sessions");

  expect(sent).toEqual([]);
});

test("the switcher opens the workspace picker, as alt+w does", () => {
  const { picking, events } = pickerOver();

  picking.open();

  expect(events).toEqual([{ kind: "pickerOpened" }]);
});

test("a workspace picked in the nav opens its session picker, as its row does", () => {
  const { picking, events } = pickerOver();

  picking.pickWorkspace(VIEWING, "w2");

  expect(events).toEqual([
    { kind: "pickerOpened" },
    { kind: "pickerHighlighted", index: 1 },
    { kind: "sessionsOpened", workspace: "w2" },
  ]);
});

test("a workspace removed in the nav asks in the workspace picker, as its row's Remove does", () => {
  const { picking, events } = pickerOver();

  picking.removeWorkspace(VIEWING, "w2");

  expect(events).toEqual([
    { kind: "pickerOpened" },
    { kind: "pickerHighlighted", index: 1 },
    { kind: "removeAsked", workspace: workspace("w2") },
  ]);
});

test("a batch picked in the nav opens its view, and adding opens the explorer", () => {
  const { picking, events } = pickerOver();
  const batch: BatchSummary = {
    name: "sweep",
    repos: [],
    spec: { name: "sweep" },
    state: "running",
  };
  const state = { ...VIEWING, batches: [batch] };

  picking.pickBatch(state, "sweep");
  picking.add(state);

  expect(events.slice(0, 3)).toEqual([
    { kind: "pickerOpened" },
    { kind: "pickerHighlighted", index: 2 },
    { kind: "batchOpened", name: "sweep" },
  ]);
  expect(events.slice(3, 6)).toEqual([
    { kind: "pickerOpened" },
    { kind: "pickerHighlighted", index: 4 },
    { kind: "explorerOpened" },
  ]);
});

test("a workspace or batch the nav no longer lists does nothing", () => {
  const { picking, events } = pickerOver();

  picking.pickWorkspace(VIEWING, "w9");
  picking.removeWorkspace(VIEWING, "w9");
  picking.pickBatch(VIEWING, "gone");

  expect(events).toEqual([]);
});
