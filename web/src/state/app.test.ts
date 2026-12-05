/** The app's state as a reducer of what happens to it. */

import type { LinkState } from "../link/state";
import type { EventEnvelope } from "../protocol";
import { type AppEvent, type AppState, INITIAL_STATE, lostSince, reduce } from "./app";

const URL = "wss://cp/";
const CONNECTED: LinkState = { kind: "connected", url: URL };
const RECONNECTING: LinkState = { kind: "reconnecting", url: URL, since: 7 };
const STOPPED: LinkState = { kind: "stopped", url: URL };

function after(...events: AppEvent[]): AppState {
  return events.reduce(reduce, INITIAL_STATE);
}

function received(payload: object): AppEvent {
  return { kind: "received", envelope: { seq: 1, payload } as EventEnvelope };
}

test("Welcome gives the server's version and the Catalog its workspaces", () => {
  const state = after(
    received({ type: "welcome", command_id: "h", server_version: "1.0" }),
    received({
      type: "catalog",
      agents: [],
      lanes: [],
      triggers: [],
      workspaces: [
        { id: "w1", label: "one", path: "/src/one", read_only: true, managed: true, sessions: [] },
        { id: "w2", label: "two", sessions: [] },
      ],
    }),
    received({ type: "notice", text: "ignored" }),
  );

  expect(state.serverVersion).toBe("1.0");
  expect(state.workspaces).toEqual([
    { id: "w1", label: "one", path: "/src/one", readOnly: true, managed: true, sessions: [] },
    { id: "w2", label: "two", path: null, readOnly: false, managed: false, sessions: [] },
  ]);
});

test("the link's state is kept", () => {
  expect(after({ kind: "linkChanged", state: CONNECTED }).link).toEqual(CONNECTED);
});

test("a stopped control plane asks at once, and keeps asking while reconnecting", () => {
  const state = after(
    { kind: "linkChanged", state: STOPPED },
    { kind: "linkChanged", state: RECONNECTING },
  );

  expect(state.asking).toBe("stopped");
});

test("a link down long enough asks whether it's lost, unless something's asked", () => {
  const lost = after({ kind: "linkChanged", state: RECONNECTING }, { kind: "lostDue" });
  const stopped = after(
    { kind: "linkChanged", state: STOPPED },
    { kind: "linkChanged", state: RECONNECTING },
    { kind: "lostDue" },
  );

  expect(lost.asking).toBe("lost");
  expect(stopped.asking).toBe("stopped");
  expect(
    after({ kind: "linkChanged", state: STOPPED }, { kind: "linkChanged", state: STOPPED }).asking,
  ).toBe("stopped");
});

test("a stop while asking whether the link's lost keeps asking that", () => {
  const state = after(
    { kind: "linkChanged", state: RECONNECTING },
    { kind: "lostDue" },
    { kind: "linkChanged", state: STOPPED },
  );

  expect(state.asking).toBe("lost");
});

test("being due to ask changes nothing once connected", () => {
  expect(after({ kind: "linkChanged", state: CONNECTED }, { kind: "lostDue" }).asking).toBe(
    "nothing",
  );
});

test("connecting again stops asking, and so does keeping trying", () => {
  const down = [{ kind: "linkChanged", state: RECONNECTING }, { kind: "lostDue" }] as const;

  expect(after(...down, { kind: "linkChanged", state: CONNECTED }).asking).toBe("nothing");
  expect(after(...down, { kind: "keptTrying" }).asking).toBe("nothing");
});

test("disconnecting shows the disconnected page, and reconnecting starts afresh", () => {
  const disconnected = after(
    { kind: "linkChanged", state: RECONNECTING },
    { kind: "lostDue" },
    { kind: "disconnected" },
  );
  const reconnected = reduce(disconnected, { kind: "reconnected" });

  expect(disconnected.page).toBe("disconnected");
  expect(disconnected.asking).toBe("nothing");
  expect(reconnected).toEqual({ ...INITIAL_STATE, generation: 1 });
});

test("the link counts as lost since it went down only while the app is live", () => {
  const down = after({ kind: "linkChanged", state: RECONNECTING });

  expect(lostSince(down)).toBe(7);
  expect(lostSince(reduce(down, { kind: "disconnected" }))).toBeNull();
  expect(lostSince(after({ kind: "linkChanged", state: CONNECTED }))).toBeNull();
});

const ATTACH = { type: "attach" as const, workspace: "w2", session: "s2" };

function catalog(...ids: string[]): AppEvent {
  return received({
    type: "catalog",
    agents: [],
    lanes: [],
    triggers: [],
    workspaces: ids.map((id) => ({
      id,
      label: id,
      sessions: [{ id: `s${id.slice(1)}`, name: `session ${id}`, active: true, state: "idle" }],
    })),
  });
}

function snapshot(id: string, workspace: string | null = null): AppEvent {
  return {
    kind: "received",
    envelope: { seq: 3, workspace, payload: { type: "snapshot", session: { id, name: id } } },
  } as AppEvent;
}

/** The app on the workspace w2, having picked it from a catalog of w1 and w2. */
const ON_W2 = [
  catalog("w1", "w2"),
  { kind: "attachSent", attach: ATTACH },
  snapshot("s2"),
] as const;

test("the first catalog opens the picker, the first row highlighted", () => {
  expect(after(catalog("w1", "w2")).picker).toEqual({ kind: "open", highlighted: 0, note: null });
});

test("the picker's highlight moves within its rows", () => {
  const down = after(catalog("w1", "w2"), ...Array(3).fill({ kind: "pickerMoved", by: 1 }));

  expect(down.picker).toMatchObject({ highlighted: 1 });
  expect(reduce(down, { kind: "pickerMoved", by: -5 }).picker).toMatchObject({ highlighted: 0 });
});

test("a catalog with fewer workspaces keeps the highlight on a row", () => {
  const state = after(catalog("w1", "w2"), { kind: "pickerMoved", by: 1 }, catalog("w1"));

  expect(state.picker).toMatchObject({ highlighted: 0 });
});

test("the snapshot answering the Attach sent closes the picker, on its workspace", () => {
  const state = after(...ON_W2);

  expect(state.picker).toEqual({ kind: "closed" });
  expect(state.place).toEqual({
    workspace: "w2",
    session: "s2",
    sessionName: "s2",
    attaching: null,
  });
});

test("a snapshot answering nothing sent leaves the picker as it is", () => {
  expect(after(catalog("w1"), snapshot("s1", "w1")).picker.kind).toBe("open");
});

test("closing the picker is refused while the app is on no workspace", () => {
  expect(after(catalog("w1"), { kind: "pickerClosed" }).picker.kind).toBe("open");
  expect(after(...ON_W2, { kind: "pickerOpened" }, { kind: "pickerClosed" }).picker.kind).toBe(
    "closed",
  );
});

test("opening the picker shown already keeps its highlight", () => {
  const state = after(
    catalog("w1", "w2"),
    { kind: "pickerMoved", by: 1 },
    { kind: "pickerOpened" },
  );

  expect(state.picker).toMatchObject({ highlighted: 1 });
});

test("a refused Attach shows why under the list, which sending again clears", () => {
  const refused = after(
    catalog("w1"),
    { kind: "attachSent", attach: ATTACH },
    { kind: "attachRefused", why: "No such session" },
  );

  expect(refused.picker).toMatchObject({ note: "No such session" });
  expect(refused.place.attaching).toBeNull();
  expect(reduce(refused, { kind: "attachSent", attach: ATTACH }).picker).toMatchObject({
    note: null,
  });
});

test("notes and moves change nothing while the picker is closed", () => {
  const on = after(...ON_W2);

  expect(reduce(on, { kind: "pickerNoted", note: "x" }).picker).toEqual({ kind: "closed" });
  expect(reduce(on, { kind: "pickerMoved", by: 1 }).picker).toEqual({ kind: "closed" });
  expect(reduce(on, { kind: "attachSent", attach: ATTACH }).picker).toEqual({ kind: "closed" });
});

test("a catalog without the workspace the app is on reopens the picker", () => {
  const state = after(...ON_W2, catalog("w1"));

  expect(state.place.workspace).toBeNull();
  expect(state.picker.kind).toBe("open");
});

test("AgentsChanged gives the agents running, and SessionStateChanged a session's state", () => {
  const agents = [{ agent_id: "a", role: "coder", session: "s1", task_id: "t", workspace: "w1" }];
  const state = after(
    catalog("w1"),
    received({ type: "agents_changed", agents }),
    received({
      type: "session_state_changed",
      session: "s1",
      active: true,
      state: "running",
      viewers: 1,
    }),
  );

  expect(state.agents).toEqual(agents);
  expect(state.workspaces[0]?.sessions[0]?.state).toBe("running");
});

test("a catalog still listing the workspace the app is on leaves the picker closed", () => {
  expect(after(...ON_W2, catalog("w1", "w2")).picker).toEqual({ kind: "closed" });
});
