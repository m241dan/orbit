import type { BatchSummary, CommandEnvelope } from "../protocol";
import {
  type AppEvent,
  type AppState,
  INITIAL_STATE,
  listPickerRows,
  type Workspace,
} from "../state/app";
import { NOWHERE } from "../state/place";
import { PICKER_OPENED } from "../testing/picker";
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

function pickerOver(state: AppState = OPEN) {
  const sent: CommandEnvelope[] = [];
  const events: AppEvent[] = [];
  const desk = new CommandDesk({
    send: (envelope) => sent.push(envelope),
    newId: () => `c${sent.length + 1}`,
    spot: () => NOWHERE,
    show: () => {},
  });
  const picking = new WorkspacePicking({
    desk,
    dispatch: (event) => events.push(event),
    read: () => state,
  });
  return { picking, sent, events, desk };
}

function askRemoving(entry: Workspace): AppState {
  return { ...OPEN, picker: { ...PICKER_OPENED, removing: { kind: "asking", workspace: entry } } };
}

function press(bindings: readonly Binding[], key: string): void {
  const binding = bindings.find((each) => each.key === key);
  if (binding === undefined) {
    throw new Error(`Nothing binds ${key}.`);
  }
  binding.run();
}

test("picking a listed workspace opens its session picker", () => {
  const { picking, events } = pickerOver(OPEN);

  picking.pick(1);

  expect(events).toEqual([{ kind: "sessionsOpened", workspace: "w2" }]);
});

test("picking a row past the list does nothing", () => {
  const { picking, events, sent } = pickerOver(OPEN);

  picking.pick(4);

  expect(events).toEqual([]);
  expect(sent).toEqual([]);
});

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
  const { picking, events, sent } = pickerOver(WITH_CLONE);

  picking.pick(1);

  expect(events).toEqual([]);
  expect(sent).toEqual([]);
});

test("a clicked clone's row takes the highlight and nothing else", () => {
  const { picking, events, sent } = pickerOver(WITH_CLONE);

  picking.click(1);

  expect(events).toEqual([{ kind: "pickerHighlighted", index: 1 }]);
  expect(sent).toEqual([]);
});

test("picking Add a path or URL… opens the explorer", () => {
  const { picking, events } = pickerOver(WITH_CLONE);

  picking.pick(3);

  expect(events[0]).toEqual({ kind: "explorerOpened" });
});

test("a focused row takes the highlight and nothing else", () => {
  const { picking, events, sent } = pickerOver();

  picking.highlight(1);

  expect(events).toEqual([{ kind: "pickerHighlighted", index: 1 }]);
  expect(sent).toEqual([]);
});

test("a clicked row takes the highlight and is picked", () => {
  const { picking, events } = pickerOver(OPEN);

  picking.click(0);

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
  const { picking, events } = pickerOver(OPEN);

  press(picking.keys(), key);

  expect(events).toEqual([{ kind: "pickerMoved", by }]);
});

test("enter picks the highlighted workspace", () => {
  const { picking, events } = pickerOver(OPEN);

  press(picking.keys(), "enter");

  expect(events).toEqual([{ kind: "sessionsOpened", workspace: "w2" }]);
});

test("esc closes the picker", () => {
  const { picking, events } = pickerOver(OPEN);

  press(picking.keys(), "esc");

  expect(events).toEqual([{ kind: "pickerClosed" }]);
});

test("the closed picker binds no keys", () => {
  expect(pickerOver(VIEWING).picking.keys()).toEqual([]);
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
  const { picking, events } = pickerOver(OPEN);

  press(picking.keys(), "x");

  expect(events).toEqual([{ kind: "removeAsked", workspace: workspace("w2") }]);
});

test("removing Add a path or URL… or a row past the list asks nothing", () => {
  const { picking, events } = pickerOver(OPEN);

  picking.remove(2);
  picking.remove(5);

  expect(events).toEqual([]);
});

test("removing a clone's row asks nothing", () => {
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
  const { picking, events } = pickerOver(cloning);

  picking.remove(2);

  expect(events).toEqual([]);
});

test("a remove button highlights its row and asks whether to stop serving its workspace", () => {
  const { picking, events } = pickerOver(OPEN);

  picking.clickRemove(0);

  expect(events).toEqual([
    { kind: "pickerHighlighted", index: 0 },
    { kind: "removeAsked", workspace: workspace("w1") },
  ]);
});

test.each([
  ["Keep its sessions", false],
  ["Delete its sessions too", true],
])("choosing %s sends RemoveWorkspace, purge %s, clearing the note", (choice, purge) => {
  const { picking, events, sent } = pickerOver(askRemoving(workspace("w2")));

  picking.answer(choice);

  expect(events).toEqual([{ kind: "removeAnswered" }, { kind: "pickerNoted", note: null }]);
  expect(sent.map((envelope) => envelope.payload)).toEqual([
    { type: "remove_workspace", workspace: "w2", purge },
  ]);
});

test("a refused removal is noted under the picker's list", () => {
  const { picking, events, desk } = pickerOver(askRemoving(workspace("w2")));

  picking.answer("Keep its sessions");
  desk.answer({ type: "command_refused", command_id: "c1", code: "busy", message: "Busy." });

  expect(events.at(-1)).toEqual({ kind: "pickerNoted", note: "Busy." });
});

test("esc, while the picker asks, cancels, sending nothing", () => {
  const { picking, events, sent } = pickerOver(askRemoving(workspace("w2")));

  const keys = picking.keys();
  press(keys, "esc");

  expect(keys.map((binding) => binding.key)).toEqual(["esc"]);
  expect(events).toEqual([{ kind: "removeAnswered" }]);
  expect(sent).toEqual([]);
});

test("an answer while the picker asks nothing sends nothing", () => {
  const open = pickerOver(OPEN);
  const viewing = pickerOver(VIEWING);

  open.picking.answer("Keep its sessions");
  viewing.picking.answer("Keep its sessions");

  expect([...open.sent, ...viewing.sent]).toEqual([]);
});

test("the switcher opens the workspace picker, as alt+w does", () => {
  const { picking, events } = pickerOver();

  picking.open();

  expect(events).toEqual([{ kind: "pickerOpened" }]);
});

test("a workspace picked in the nav opens its session picker, as its row does", () => {
  const { picking, events } = pickerOver(VIEWING);

  picking.pickWorkspace("w2");

  expect(events).toEqual([
    { kind: "pickerOpened" },
    { kind: "pickerHighlighted", index: 1 },
    { kind: "sessionsOpened", workspace: "w2" },
  ]);
});

test("a workspace removed in the nav asks in the workspace picker, as its row's Remove does", () => {
  const { picking, events } = pickerOver(VIEWING);

  picking.removeWorkspace("w2");

  expect(events).toEqual([
    { kind: "pickerOpened" },
    { kind: "pickerHighlighted", index: 1 },
    { kind: "removeAsked", workspace: workspace("w2") },
  ]);
});

test("a batch picked in the nav opens its view, and adding opens the explorer", () => {
  const batch: BatchSummary = {
    name: "sweep",
    repos: [],
    spec: { name: "sweep" },
    state: "running",
  };
  const { picking, events } = pickerOver({ ...VIEWING, batches: [batch] });

  picking.pickBatch("sweep");
  picking.add();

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
  const { picking, events } = pickerOver(VIEWING);

  picking.pickWorkspace("w9");
  picking.removeWorkspace("w9");
  picking.pickBatch("gone");

  expect(events).toEqual([]);
});
