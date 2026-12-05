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
    { id: "w1", label: "one", path: "/src/one", readOnly: true, managed: true },
    { id: "w2", label: "two", path: null, readOnly: false, managed: false },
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
