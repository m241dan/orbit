/** Picking workspaces, binding the picker's keys, and watching while a picker is open. */

import type { CommandEnvelope, CommandRefused } from "../protocol";
import { type AppEvent, type AppState, INITIAL_STATE, type Workspace } from "../state/app";
import { NOWHERE } from "../state/place";
import type { Binding } from "./bindings";
import { CommandDesk } from "./desk";
import { isWatching, noteRefused, WorkspacePicking } from "./picker";

function workspace(id: string): Workspace {
  return { id, label: id, path: null, readOnly: false, managed: false, sessions: [] };
}

const OPEN: AppState = {
  ...INITIAL_STATE,
  workspaces: [workspace("w1"), workspace("w2")],
  picker: { kind: "open", highlighted: 1, note: null },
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
  return { picking, sent, events };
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

  picking.pick(OPEN, 2);

  expect(events).toEqual([]);
  expect(sent).toEqual([]);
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

test("alt+w opens the workspace picker", () => {
  const { picking, events } = pickerOver();

  press(picking.appKeys(OPEN), "alt+w");

  expect(events).toEqual([{ kind: "pickerOpened" }]);
});

test("ctrl+p opens the session picker of the workspace the app views", () => {
  const { picking, events } = pickerOver();

  press(picking.appKeys(VIEWING), "ctrl+p");

  expect(events).toEqual([{ kind: "sessionsOpened", workspace: "w1" }]);
});

test("ctrl+p does nothing before the app views a session", () => {
  const { picking, events } = pickerOver();

  press(picking.appKeys({ ...VIEWING, place: { ...NOWHERE, workspace: "w1" } }), "ctrl+p");

  expect(events).toEqual([]);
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

test("the stream is watched while either picker is open, and not while both are closed", () => {
  const sessions: AppState["sessions"] = {
    kind: "open",
    workspace: "w1",
    startup: false,
    highlighted: 0,
    note: null,
    naming: null,
  };

  expect(isWatching(OPEN)).toBe(true);
  expect(isWatching({ ...VIEWING, sessions })).toBe(true);
  expect(isWatching(VIEWING)).toBe(false);
});

test("a refusal nothing awaits is noted under the picker's list", () => {
  const refused: CommandRefused = {
    type: "command_refused",
    command_id: "c1",
    code: "invalid",
    message: "Not connected",
  };

  expect(noteRefused(refused)).toEqual({ kind: "pickerNoted", note: "Not connected" });
});
