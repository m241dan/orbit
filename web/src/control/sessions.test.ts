import { NotConnected } from "../link/session";
import type { CommandEnvelope, SessionSummary } from "../protocol";
import {
  type AppEvent,
  type AppState,
  findListedSessions,
  INITIAL_STATE,
  type SessionsBox,
  type SessionsShown,
  type Workspace,
} from "../state/app";
import { NOWHERE } from "../state/place";
import { findShownSessions } from "../state/shown";
import { confirmDeleteSession } from "../view/confirm";
import type { Binding } from "./bindings";
import { CommandDesk } from "./desk";
import { SessionPicking } from "./sessions";

const MAIN: SessionSummary = {
  id: "s1",
  name: "main",
  active: true,
  state: "idle",
};
const OLD: SessionSummary = { id: "s2", name: "old" };
const LOCKED: SessionSummary = { id: "s3", name: "theirs", locked: true };
const UNREADABLE: SessionSummary = {
  id: "s4",
  name: "s4",
  unreadable: "bad JSON",
};

function workspace(id: string, sessions: readonly SessionSummary[]): Workspace {
  return {
    id,
    label: id,
    path: null,
    readOnly: false,
    managed: false,
    sessions: [...sessions],
    agents: [],
    mappedSkills: [],
  };
}

function picking(
  highlighted = 0,
  box: SessionsBox = { kind: "list" },
  sessions: readonly SessionSummary[] = [MAIN, OLD, LOCKED],
): AppState {
  return {
    ...INITIAL_STATE,
    workspaces: [workspace("w1", sessions)],
    place: { ...NOWHERE, workspace: "w9", session: "s9" },
    sessions: {
      kind: "open",
      workspace: "w1",
      startup: true,
      highlighted,
      note: null,
      box,
    },
  };
}

function readShown(state: AppState): SessionsShown {
  const shown = findShownSessions(state);
  if (shown === null) {
    throw new Error("The session picker is closed.");
  }
  return shown;
}

/** The link is down once `sent` holds `downAfter` envelopes. */
function pickerOver(state: AppState = INITIAL_STATE, downAfter = Number.POSITIVE_INFINITY) {
  const sent: CommandEnvelope[] = [];
  const events: AppEvent[] = [];
  const desk = new CommandDesk({
    send: (envelope) => {
      if (sent.length >= downAfter) {
        throw new NotConnected();
      }
      sent.push(envelope);
    },
    newId: () => `c${sent.length + 1}`,
    spot: () => ({ workspace: "w9", session: "s9" }),
    show: () => {},
  });
  const held = { state };
  const sessions = new SessionPicking({
    desk,
    dispatch: (event) => events.push(event),
    read: () => held.state,
  });
  return { sessions, sent, events, held };
}

function press(bindings: readonly Binding[], key: string): void {
  const binding = bindings.find((each) => each.key === key);
  if (binding === undefined) {
    throw new Error(`Nothing binds ${key}.`);
  }
  binding.run();
}

test("a closed session picker shows nothing", () => {
  expect(findShownSessions(INITIAL_STATE)).toBeNull();
});

test("picking Resume attaches to the active session, at that session", () => {
  const { sessions, sent, events } = pickerOver(picking());

  sessions.pick(0);

  const attach = { type: "attach", workspace: "w1", session: "s1" } as const;
  expect(events).toEqual([{ kind: "sessionsClosed" }, { kind: "attachSent", attach }]);
  expect(sent).toEqual([{ command_id: "c1", workspace: "w1", session: "s1", payload: attach }]);
});

test("picking another session attaches to it and activates it, at the session attached to", () => {
  const { sessions, sent } = pickerOver(picking());

  sessions.pick(1);

  expect(sent).toEqual([
    {
      command_id: "c1",
      workspace: "w1",
      session: "s2",
      payload: { type: "attach", workspace: "w1", session: "s2" },
    },
    {
      command_id: "c2",
      workspace: "w1",
      session: "s2",
      payload: { type: "activate_session", session: "s2" },
    },
  ]);
});

test("picking New session starts naming one", () => {
  const { sessions, sent, events } = pickerOver(picking());

  sessions.pick(3);

  expect(events).toEqual([{ kind: "namingStarted" }]);
  expect(sent).toEqual([]);
});

test.each([
  ["a session it can't open", 2],
  ["a row past the list", 4],
])("picking %s sends nothing", (_case, index) => {
  const { sessions, sent, events } = pickerOver(picking());

  sessions.pick(index);

  expect(events).toEqual([]);
  expect(sent).toEqual([]);
});

test("a focused row takes the highlight and nothing else", () => {
  const { sessions, events, sent } = pickerOver();

  sessions.highlight(1);

  expect(events).toEqual([{ kind: "sessionsHighlighted", index: 1 }]);
  expect(sent).toEqual([]);
});

test("typing in the name box names the session and nothing else", () => {
  const { sessions, events, sent } = pickerOver();

  sessions.name("x");

  expect(events).toEqual([{ kind: "nameTyped", text: "x" }]);
  expect(sent).toEqual([]);
});

test("a click highlights its row and picks it", () => {
  const { sessions, events } = pickerOver(picking());

  sessions.click(3);

  expect(events).toEqual([{ kind: "sessionsHighlighted", index: 3 }, { kind: "namingStarted" }]);
});

test("a send refused stops the rest, opening the picker again saying why", () => {
  const { sessions, sent, events } = pickerOver(picking(), 0);

  sessions.pick(1);

  expect(sent).toEqual([]);
  expect(events.at(-1)).toEqual({
    kind: "pickRefused",
    workspace: "w1",
    startup: true,
    why: "Not connected",
  });
  expect(events.filter((event) => event.kind === "attachSent")).toHaveLength(1);
});

test("starting a session attaches to the active one first, then starts it, trimmed", () => {
  const { sessions, sent, events } = pickerOver(picking(3, { kind: "naming", text: " new " }));

  sessions.start(" new ");

  expect(sent.map((envelope) => envelope.payload)).toEqual([
    { type: "attach", workspace: "w1", session: "s1" },
    { type: "new_session", name: "new" },
  ]);
  expect(sent[1]).toMatchObject({ workspace: "w1", session: "s1" });
  expect(events.at(-1)).toEqual({ kind: "startSent", workspace: "w1" });
});

test("starting a session with an empty name names it for the date and time", () => {
  const { sessions, sent } = pickerOver(picking(3, { kind: "naming", text: "" }));

  sessions.start("  ");

  expect(sent.at(-1)?.payload).toEqual({ type: "new_session", name: null });
});

test.each([
  ["j", 1],
  ["down", 1],
  ["k", -1],
  ["up", -1],
])("%s moves the highlight by %i", (key, by) => {
  const { sessions, events } = pickerOver(picking());

  press(sessions.keys(), key);

  expect(events).toEqual([{ kind: "sessionsMoved", by }]);
});

test("enter picks the highlighted row, and esc goes back", () => {
  const { sessions, events } = pickerOver(picking(3));
  const keys = sessions.keys();

  press(keys, "enter");
  press(keys, "esc");

  expect(events).toEqual([{ kind: "namingStarted" }, { kind: "sessionsBack" }]);
});

test("while naming, enter starts the session named and esc goes back, even while typing", () => {
  const { sessions, sent, events } = pickerOver(picking(3, { kind: "naming", text: "fresh" }));
  const keys = sessions.keys();

  press(keys, "enter");
  press(keys, "esc");

  expect(keys.every((binding) => binding.whileTyping === true)).toBe(true);
  expect(sent.at(-1)?.payload).toEqual({ type: "new_session", name: "fresh" });
  expect(events.at(-1)).toEqual({ kind: "sessionsBack" });
});

test("r on a session renames it, starting from its name", () => {
  const { sessions, events } = pickerOver(picking(1));

  press(sessions.keys(), "r");

  expect(events).toEqual([{ kind: "renameStarted", session: "s2", name: "old" }]);
});

test("r on the open session renames it too", () => {
  const { sessions, events } = pickerOver(picking());

  sessions.rename(0);

  expect(events).toEqual([{ kind: "renameStarted", session: "s1", name: "main" }]);
});

test.each([
  ["New session", 3],
  ["a row past the list", 4],
])("r and x on %s do nothing", (_case, index) => {
  const { sessions, events, sent } = pickerOver(picking(index));
  const keys = sessions.keys();

  press(keys, "r");
  press(keys, "x");

  expect(events).toEqual([]);
  expect(sent).toEqual([]);
});

test("saving a new name sends RenameSession at the session viewed, trimmed, going back", () => {
  const { sessions, sent, events } = pickerOver(
    picking(1, { kind: "renaming", session: "s2", text: " older " }),
  );

  press(sessions.keys(), "enter");

  expect(events).toEqual([{ kind: "sessionsBack" }]);
  expect(sent).toEqual([
    {
      command_id: "c1",
      workspace: "w1",
      session: "s1",
      payload: { type: "rename_session", session_id: "s2", name: "older" },
    },
  ]);
});

test("submitting saves the name while renaming, else starts a session named so", () => {
  const saved = pickerOver(picking(1, { kind: "renaming", session: "s2", text: "older" }));
  const started = pickerOver(picking(3, { kind: "naming", text: "fresh" }));

  saved.sessions.submit("older");
  started.sessions.submit("fresh");

  expect(saved.sent.map((envelope) => envelope.payload)).toEqual([
    { type: "rename_session", session_id: "s2", name: "older" },
  ]);
  expect(saved.events).toEqual([{ kind: "sessionsBack" }]);
  expect(started.sent.map((envelope) => envelope.payload)).toEqual([
    { type: "attach", workspace: "w1", session: "s1" },
    { type: "new_session", name: "fresh" },
  ]);
});

test("saving an emptied name keeps the old one, sending nothing", () => {
  const { sessions, sent, events } = pickerOver(
    picking(1, { kind: "renaming", session: "s2", text: "  " }),
  );

  sessions.save("  ");

  expect(events).toEqual([{ kind: "sessionsBack" }]);
  expect(sent).toEqual([]);
});

test("x on a session asks first, to delete it at the session viewed", () => {
  const { sessions, sent, events } = pickerOver(picking(1));

  press(sessions.keys(), "x");

  expect(events).toEqual([makeDeleteAsked("s2", "old")]);
  expect(sent).toEqual([]);
});

test("removing a session's row asks first, as x does", () => {
  const { sessions, events } = pickerOver(picking());

  sessions.remove(1);

  expect(events).toEqual([makeDeleteAsked("s2", "old")]);
});

test("x on the open session is refused here, as the backend would", () => {
  const { sessions, sent, events } = pickerOver(picking(0));

  press(sessions.keys(), "x");

  expect(events).toEqual([
    {
      kind: "changeRefused",
      workspace: "w1",
      why: "Can't delete the open session.",
    },
  ]);
  expect(sent).toEqual([]);
});

test("r and x on a session open in another orbit are refused here", () => {
  const { sessions, sent, events } = pickerOver(picking(2));
  const keys = sessions.keys();

  press(keys, "r");
  press(keys, "x");

  expect(events).toEqual([
    {
      kind: "changeRefused",
      workspace: "w1",
      why: `Can't rename "theirs": it's open in another orbit.`,
    },
    {
      kind: "changeRefused",
      workspace: "w1",
      why: `Can't delete "theirs": it's open in another orbit.`,
    },
  ]);
  expect(sent).toEqual([]);
});

test("an unreadable session can be deleted but not renamed", () => {
  const { sessions, events } = pickerOver(picking(1, { kind: "list" }, [MAIN, UNREADABLE]));
  const keys = sessions.keys();

  press(keys, "r");
  press(keys, "x");

  expect(events).toEqual([
    {
      kind: "changeRefused",
      workspace: "w1",
      why: "Can't rename the session s4: bad JSON.",
    },
    makeDeleteAsked("s4", "s4"),
  ]);
});

test("a rename or delete refused, or sent while the link is down, says why under the list", () => {
  const { sessions, events } = pickerOver(
    picking(1, { kind: "renaming", session: "s2", text: "older" }),
    0,
  );

  sessions.save("older");

  expect(events.at(-1)).toEqual({
    kind: "changeRefused",
    workspace: "w1",
    why: "Not connected",
  });
});

test("a click on a row's buttons highlights it and renames or deletes its session", () => {
  const { sessions, events } = pickerOver(picking());

  sessions.clickRename(1);
  sessions.clickRemove(1);

  expect(events).toEqual([
    { kind: "sessionsHighlighted", index: 1 },
    { kind: "renameStarted", session: "s2", name: "old" },
    { kind: "sessionsHighlighted", index: 1 },
    makeDeleteAsked("s2", "old"),
  ]);
});

test("a key acts on the highlight as it is at the press, not as the keys were bound", () => {
  const { sessions, events, held } = pickerOver(picking(0));
  const keys = sessions.keys();

  held.state = picking(1);
  press(keys, "r");
  press(keys, "x");
  held.state = picking(3);
  press(keys, "enter");

  expect(events).toEqual([
    { kind: "renameStarted", session: "s2", name: "old" },
    makeDeleteAsked("s2", "old"),
    { kind: "namingStarted" },
  ]);
});

test("enter acts on the box as it is at the press, starting what the box names", () => {
  const { sessions, sent, held } = pickerOver(picking(3));
  const keys = sessions.keys();

  held.state = picking(3, { kind: "naming", text: "fresh" });
  press(keys, "enter");

  expect(sent.at(-1)?.payload).toEqual({ type: "new_session", name: "fresh" });
});

test("enter while naming picks the highlighted row once the box is back to the list", () => {
  const { sessions, events, held } = pickerOver(picking(3, { kind: "naming", text: "fresh" }));
  const keys = sessions.keys();

  held.state = picking(3);
  press(keys, "enter");

  expect(events).toEqual([{ kind: "namingStarted" }]);
});

test("with the session picker closed, it binds no keys and its rows' actions do nothing", () => {
  const { sessions, sent, events } = pickerOver();

  sessions.pick(0);
  sessions.click(0);
  sessions.start("x");
  sessions.submit("x");
  sessions.rename(1);
  sessions.save("x");
  sessions.remove(1);
  sessions.clickRename(1);
  sessions.clickRemove(1);

  expect(sessions.keys()).toEqual([]);
  expect(events).toEqual([]);
  expect(sent).toEqual([]);
});

test("keys pressed after the session picker closes do nothing", () => {
  const { sessions, sent, events, held } = pickerOver(picking(1));
  const keys = sessions.keys();

  held.state = INITIAL_STATE;
  press(keys, "enter");
  press(keys, "r");
  press(keys, "x");

  expect(events).toEqual([]);
  expect(sent).toEqual([]);
});

function makeDeleteAsked(session: string, name: string): AppEvent {
  const from = { workspace: "w1", session: "s1" };
  return {
    kind: "confirmOpened",
    confirm: confirmDeleteSession(name, session, from),
  };
}

function makeViewingState(
  viewed: string | null = "s1",
  sessions: readonly SessionSummary[] = [MAIN, OLD, LOCKED],
): AppState {
  return {
    ...INITIAL_STATE,
    workspaces: [workspace("w1", sessions)],
    place: { ...NOWHERE, workspace: "w1", session: viewed },
  };
}

function openOn(state: AppState): AppState {
  return {
    ...state,
    sessions: {
      kind: "open",
      workspace: "w1",
      startup: false,
      highlighted: 0,
      note: null,
      box: { kind: "list" },
    },
  };
}

test("the nav lists no sessions before a workspace is open", () => {
  expect(findListedSessions(INITIAL_STATE)).toBeNull();
});

test("the nav lists the open workspace's sessions as its session picker would, with its note", () => {
  const state = { ...makeViewingState(), navNote: "No." };

  const listed = findListedSessions(state);
  const opened = readShown(openOn(state));

  expect(listed?.rows).toEqual(opened.rows);
  expect(listed?.picker.note).toBe("No.");
});

test("picking a session in the nav sends what picking its row in the session picker sends", () => {
  const nav = pickerOver();
  const state = makeViewingState();
  const picker = pickerOver(openOn(state));

  nav.held.state = state;
  nav.sessions.pickListed("s2");
  picker.sessions.pick(1);

  expect(nav.sent.map((envelope) => envelope.payload)).toEqual(
    picker.sent.map((envelope) => envelope.payload),
  );
  expect(nav.events[0]).toEqual({ kind: "navCleared" });
});

test("picking a session the nav can't open, or doesn't list, sends nothing", () => {
  const { sessions, sent, events, held } = pickerOver();

  held.state = makeViewingState();
  sessions.pickListed("s3");
  sessions.pickListed("s9");
  held.state = INITIAL_STATE;
  sessions.pickListed("s1");

  expect(sent).toEqual([]);
  expect(events).toEqual([{ kind: "navCleared" }]);
});

test("a pick in the nav refused says why under its Sessions heading", () => {
  const { sessions, events, held } = pickerOver(INITIAL_STATE, 0);
  held.state = makeViewingState();

  sessions.pickListed("s2");

  expect(events.at(-1)).toEqual({ kind: "navRefused", why: "Not connected" });
  expect(events.some((event) => event.kind === "pickRefused")).toBe(false);
});

test("renaming or deleting in the nav opens the session picker on that session's row", () => {
  const { sessions, events, held } = pickerOver();
  held.state = makeViewingState();

  sessions.renameListed("s2");
  sessions.removeListed("s2");

  expect(events).toEqual([
    { kind: "sessionsOpened", workspace: "w1" },
    { kind: "sessionsHighlighted", index: 1 },
    { kind: "renameStarted", session: "s2", name: "old" },
    { kind: "sessionsOpened", workspace: "w1" },
    { kind: "sessionsHighlighted", index: 1 },
    makeDeleteAsked("s2", "old"),
  ]);
});

test("renaming a session the nav doesn't list does nothing", () => {
  const { sessions, events, held } = pickerOver();

  held.state = makeViewingState();
  sessions.renameListed("s9");
  held.state = INITIAL_STATE;
  sessions.removeListed("s1");

  expect(events).toEqual([]);
});

test("searching and New session open the session picker once a session is viewed", () => {
  const { sessions, events, held } = pickerOver();

  held.state = makeViewingState(null);
  sessions.open();
  sessions.startNew();
  held.state = INITIAL_STATE;
  sessions.startNew();
  held.state = makeViewingState();
  sessions.open();
  sessions.startNew();

  expect(events).toEqual([
    { kind: "sessionsOpened", workspace: "w1" },
    { kind: "sessionsOpened", workspace: "w1" },
    { kind: "sessionsHighlighted", index: 3 },
    { kind: "namingStarted" },
  ]);
});
