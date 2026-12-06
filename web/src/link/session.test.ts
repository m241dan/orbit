/** The link to the control plane: greeting, reconnecting, backoff and how each close ends it. */

import type { CommandEnvelope } from "../protocol";
import { event, fakeDeps } from "../testing/fakes";
import { HANDSHAKE_REFUSED_CLOSE, TOKEN_REFUSED_CLOSE, UNREACHABLE_CLOSE } from "./closes";
import { LinkSession, NotConnected } from "./session";
import type { LinkState } from "./state";

const WS_URL = "ws://localhost:8433/ws";
const URL = "wss://orbit.example:7433/";

const HELLO: CommandEnvelope = {
  command_id: "h1",
  payload: { type: "hello", client: "orbit-web 1.0", protocol_version: 3 },
};
const ATTACH: CommandEnvelope = {
  command_id: "a1",
  payload: { type: "attach", workspace: "w", session: "s1" },
};
const ATTACH_S2: CommandEnvelope = {
  command_id: "a2",
  payload: { type: "attach", workspace: "w", session: "s2" },
};
const WATCH: CommandEnvelope = {
  command_id: "x1",
  payload: { type: "watch", streams: ["control_plane"] },
};
const UNWATCH: CommandEnvelope = { command_id: "x2", payload: { type: "watch", streams: [] } };
const SEND: CommandEnvelope = {
  command_id: "m1",
  payload: { type: "send_message", agent: "planner", text: "hi" },
};

/** A link over fake deps, its states recorded, and its events. */
function makeLink(chance = 0) {
  const fakes = fakeDeps(chance);
  const link = new LinkSession(WS_URL, URL, fakes.deps);
  const states: LinkState[] = [];
  const events: unknown[] = [];
  link.watch((state) => states.push(state));
  link.listen((envelope) => events.push(envelope));
  return { ...fakes, link, states, events };
}

test("the link connects on its first command and greets with the Hello", () => {
  const { link, sockets } = makeLink();

  link.send(HELLO);
  sockets.last.open();

  expect(sockets.last.url).toBe(WS_URL);
  expect(sockets.last.commands()).toEqual([HELLO]);
});

test("an opened connection is connected only once the control plane sends a frame", () => {
  const { link, sockets, states } = makeLink();
  link.send(HELLO);

  sockets.last.open();
  expect(states).toEqual([]);
  expect(link.state).toBeNull();
  sockets.last.receive(event(1, { type: "welcome", command_id: "h1", server_version: "1.0" }));
  sockets.last.receive(event(2, { type: "notice", text: "hi" }));

  expect(states).toEqual([{ kind: "connected", url: URL }]);
  expect(link.state).toEqual({ kind: "connected", url: URL });
});

test("an unreachable control plane keeps the link reconnecting from when it first went down", () => {
  const { link, sockets, clock, states } = makeLink();
  link.send(HELLO);
  const since = clock.time;

  while (clock.time - since < 120_000) {
    sockets.last.open();
    sockets.last.closeWith(UNREACHABLE_CLOSE, "control plane unreachable");
    clock.runNext();
  }

  expect(sockets.opened.length).toBeGreaterThan(10);
  expect(sockets.last.url).toBe(WS_URL);
  expect(states).toEqual([{ kind: "reconnecting", url: URL, since }]);
  expect(link.state).toEqual({ kind: "reconnecting", url: URL, since });
});

test("a Hello sent while connected goes out at once", () => {
  const { link, sockets } = makeLink();
  link.send(WATCH);
  sockets.last.open();

  link.send(HELLO);

  expect(sockets.last.commands()).toEqual([HELLO]);
});

test("a connection opened without a Hello sends nothing, and is connected once spoken to", () => {
  const { link, sockets, states } = makeLink();
  link.send(UNWATCH);

  sockets.last.open();
  sockets.last.receive({ seq: 1, payload: { type: "from_the_future" } });

  expect(sockets.last.sent).toEqual([]);
  expect(states).toEqual([{ kind: "connected", url: URL }]);
});

test("events are passed on, and an event of an unknown type is skipped", () => {
  const { link, sockets, events } = makeLink();
  link.send(HELLO);
  sockets.last.open();
  const welcome = event(1, { type: "welcome", command_id: "h1", server_version: "1.0" });

  sockets.last.receive({ seq: 2, payload: { type: "from_the_future" } });
  sockets.last.receive(welcome);

  expect(events).toEqual([welcome]);
});

test("an event that isn't JSON ends the link without retrying", () => {
  const { link, sockets, clock, states } = makeLink();
  link.send(HELLO);
  sockets.last.open();

  sockets.last.receive("{nope");

  expect(states).toEqual([
    { kind: "ended", url: URL, reason: expect.stringMatching(/^An event can't be read: Not JSON/) },
  ]);
  expect(sockets.last.closed).toBe(true);
  sockets.last.closeWith(1006);
  expect(clock.pendingDelays()).toEqual([]);
  expect(sockets.opened).toHaveLength(1);
});

test("an event with no type ends the link", () => {
  const { link, sockets, states } = makeLink();
  link.send(HELLO);
  sockets.last.open();

  sockets.last.receive({ seq: 1, payload: {} });

  expect(states).toEqual([
    { kind: "ended", url: URL, reason: "An event can't be read: The payload has no type" },
  ]);
});

test("a catalog whose workspaces aren't a list ends the link", () => {
  const { link, sockets, states, events } = makeLink();
  link.send(HELLO);
  sockets.last.open();

  sockets.last.receive({ seq: 2, payload: { type: "catalog", workspaces: null } });

  expect(states.at(-1)).toEqual({
    kind: "ended",
    url: URL,
    reason: "An event can't be read: The catalog's workspaces aren't a list",
  });
  expect(events).toEqual([]);
});

test("a lost connection reconnects saying it was linked, with since, the Attach and the Watch", () => {
  const { link, sockets, clock, states } = makeLink();
  link.send(HELLO);
  sockets.last.open();
  link.send(ATTACH);
  link.send(WATCH);
  sockets.last.receive(event(41, { type: "notice", text: "hi" }));

  sockets.last.closeWith(1006);
  expect(states.at(-1)).toEqual({ kind: "reconnecting", url: URL, since: clock.time });
  clock.runNext();
  sockets.last.open();

  expect(sockets.last.url).toBe(`${WS_URL}?linked=1`);
  expect(sockets.last.commands()).toEqual([
    { ...HELLO, payload: { ...HELLO.payload, since: 41 } },
    ATTACH,
    WATCH,
  ]);
  expect(states.at(-1)).toEqual({ kind: "reconnecting", url: URL, since: clock.time - 500 });
  sockets.last.receive(event(42, { type: "notice", text: "back" }));
  expect(states.at(-1)).toEqual({ kind: "connected", url: URL });
});

test("a Watch naming no stream isn't sent again on reconnecting", () => {
  const { link, sockets, clock } = makeLink();
  link.send(HELLO);
  sockets.last.open();
  link.send(UNWATCH);

  sockets.last.closeWith(1006);
  clock.runNext();
  sockets.last.open();

  expect(sockets.last.commands()).toEqual([HELLO]);
});

test("a Watch giving no streams isn't sent again on reconnecting", () => {
  const { link, sockets, clock } = makeLink();
  link.send(HELLO);
  link.send({ command_id: "x3", payload: { type: "watch" } });

  sockets.last.closeWith(1006);
  clock.runNext();
  sockets.last.open();

  expect(sockets.last.commands()).toEqual([HELLO]);
});

test("after a Snapshot of another session, reconnecting attaches to the one it showed", () => {
  const { link, sockets, clock } = makeLink();
  link.send(HELLO);
  sockets.last.open();
  link.send(ATTACH);
  sockets.last.receive(event(5, { type: "command_accepted", command_id: "a1" }));
  sockets.last.receive(event(6, { type: "snapshot", session: { id: "s2", name: "two" } }, "w"));

  sockets.last.closeWith(1006);
  clock.runNext();
  sockets.last.open();

  expect(sockets.last.commands()[1]).toEqual({
    ...ATTACH,
    payload: { type: "attach", workspace: "w", session: "s2" },
  });
});

test("a Snapshot naming no workspace is taken as the attached one's", () => {
  const { link, sockets, clock } = makeLink();
  link.send(HELLO);
  sockets.last.open();
  link.send(ATTACH);
  sockets.last.receive(event(6, { type: "snapshot", session: { id: "s1", name: "one" } }));
  sockets.last.receive(event(7, { type: "command_accepted", command_id: "a1" }));
  sockets.last.receive(event(8, { type: "snapshot", session: { id: "s3", name: "s3" } }));

  sockets.last.closeWith(1006);
  clock.runNext();
  sockets.last.open();

  expect(sockets.last.commands()[1]).toEqual({
    ...ATTACH,
    payload: { type: "attach", workspace: "w", session: "s3" },
  });
});

test("a Snapshot before the Attach is answered and of another session keeps it pending", () => {
  const { link, sockets, clock } = makeLink();
  link.send(HELLO);
  sockets.last.open();
  link.send(ATTACH);
  sockets.last.receive(event(6, { type: "snapshot", session: { id: "s9", name: "s9" } }, "w"));

  sockets.last.closeWith(1006);
  clock.runNext();
  sockets.last.open();

  expect(sockets.last.commands()[1]).toEqual(ATTACH);
});

test("a refused Attach is sent again as it was", () => {
  const { link, sockets, clock } = makeLink();
  link.send(HELLO);
  sockets.last.open();
  link.send(ATTACH);
  sockets.last.receive(
    event(5, { type: "command_refused", command_id: "a1", code: "unknown", message: "no" }),
  );
  sockets.last.receive(event(6, { type: "command_accepted", command_id: "other" }));

  sockets.last.closeWith(1006);
  clock.runNext();
  sockets.last.open();

  expect(sockets.last.commands()[1]).toEqual(ATTACH);
});

/** A link that viewed s1 through the accepted Attach a1, then sent Attach a2 for s2. */
function attachedThenAttaching() {
  const linkedFakes = makeLink();
  const { link, sockets } = linkedFakes;
  link.send(HELLO);
  sockets.last.open();
  link.send(ATTACH);
  sockets.last.receive(event(1, { type: "command_accepted", command_id: "a1" }));
  sockets.last.receive(event(2, { type: "snapshot", session: { id: "s1", name: "one" } }, "w"));
  link.send(ATTACH_S2);
  return linkedFakes;
}

test("a refused Attach after a Snapshot reattaches to the session the Snapshot showed", () => {
  const { sockets, clock } = attachedThenAttaching();
  sockets.last.receive(
    event(3, { type: "command_refused", command_id: "a2", code: "unknown", message: "no" }),
  );

  sockets.last.closeWith(1006);
  clock.runNext();
  sockets.last.open();

  expect(sockets.last.commands()[1]).toEqual({
    command_id: "a2",
    payload: { type: "attach", workspace: "w", session: "s1" },
  });
});

test("an unanswered Attach after a Snapshot is sent again as it was", () => {
  const { sockets, clock } = attachedThenAttaching();

  sockets.last.closeWith(1006);
  clock.runNext();
  sockets.last.open();

  expect(sockets.last.commands()[1]).toEqual(ATTACH_S2);
});

test("an accepted Attach not yet shown after a Snapshot is sent again as it was", () => {
  const { sockets, clock } = attachedThenAttaching();
  sockets.last.receive(event(3, { type: "command_accepted", command_id: "a2" }));

  sockets.last.closeWith(1006);
  clock.runNext();
  sockets.last.open();

  expect(sockets.last.commands()[1]).toEqual(ATTACH_S2);
});

test("answers and Snapshots before any Attach change nothing", () => {
  const { link, sockets, clock } = makeLink();
  link.send(HELLO);
  sockets.last.open();
  sockets.last.receive(event(1, { type: "command_accepted", command_id: "h1" }));
  sockets.last.receive(event(2, { type: "snapshot", session: { id: "s1", name: "one" } }, "w"));
  link.send(ATTACH);

  sockets.last.closeWith(1006);
  clock.runNext();
  sockets.last.open();

  expect(sockets.last.commands()[1]).toEqual(ATTACH);
});

test("other commands go out while connected and throw Not connected while down", () => {
  const { link, sockets } = makeLink();
  link.send(HELLO);
  expect(() => link.send(SEND)).toThrow(NotConnected);
  expect(() => link.send(ATTACH)).toThrow("Not connected");
  sockets.last.open();

  link.send(SEND);
  sockets.last.closeWith(1006);

  expect(sockets.last.commands()).toEqual([HELLO, SEND]);
  expect(() => link.send(SEND)).toThrow("Not connected");
});

test("a NewSession on a socket the relay greeted while the link is reconnecting is refused", () => {
  const { link, sockets, clock, states } = makeLink();
  const start: CommandEnvelope = { command_id: "n1", payload: { type: "new_session" } };
  link.send(HELLO);
  sockets.last.open();
  sockets.last.receive(event(1, { type: "catalog", workspaces: [] }));
  sockets.last.closeWith(1006);
  clock.runNext();
  sockets.last.open();

  expect(() => link.send(start)).toThrow(NotConnected);
  sockets.last.closeWith(UNREACHABLE_CLOSE, "control plane unreachable");
  clock.runNext();
  sockets.last.open();
  sockets.last.receive(event(2, { type: "catalog", workspaces: [] }));

  expect(states.map((state) => state.kind)).toEqual(["connected", "reconnecting", "connected"]);
  expect(sockets.opened.flatMap((socket) => socket.commands())).not.toContainEqual(start);
});

test("the backoff doubles up to ten seconds while no connection receives anything", () => {
  const { link, sockets, clock } = makeLink();
  link.send(HELLO);

  const delays = Array.from({ length: 7 }, () => {
    sockets.last.closeWith(1006);
    const [wait = -1] = clock.pendingDelays();
    clock.runNext();
    return wait;
  });

  expect(delays).toEqual([500, 1000, 2000, 4000, 8000, 10_000, 10_000]);
});

test("the backoff is halved with chance 1", () => {
  const { link, sockets, clock } = makeLink(1);
  link.send(HELLO);

  sockets.last.closeWith(1006);

  expect(clock.pendingDelays()).toEqual([250]);
});

test("a connection that received an event resets the backoff", () => {
  const { link, sockets, clock } = makeLink();
  link.send(HELLO);
  sockets.last.closeWith(1006);
  clock.runNext();
  sockets.last.closeWith(1006);
  clock.runNext();
  sockets.last.open();
  sockets.last.receive(event(1, { type: "notice", text: "hi" }));

  sockets.last.closeWith(1006);

  expect(clock.pendingDelays()).toEqual([500]);
});

test("a connection opened but receiving nothing counts as a failure", () => {
  const { link, sockets, clock } = makeLink();
  link.send(HELLO);
  sockets.last.closeWith(1006);
  clock.runNext();
  sockets.last.open();

  sockets.last.closeWith(1006);

  expect(clock.pendingDelays()).toEqual([1000]);
});

test("reconnecting is reported once while the link stays down", () => {
  const { link, sockets, clock, states } = makeLink();
  link.send(HELLO);
  sockets.last.closeWith(1006);
  const since = clock.time;
  clock.runNext();

  sockets.last.closeWith(UNREACHABLE_CLOSE, "control plane unreachable");

  expect(states).toEqual([{ kind: "reconnecting", url: URL, since }]);
  expect(clock.pendingDelays()).toEqual([1000]);
});

test("a close going away reports stopped, then retries", () => {
  const { link, sockets, clock, states } = makeLink();
  link.send(HELLO);
  sockets.last.open();

  sockets.last.closeWith(1001, "shutting down");

  expect(states).toEqual([
    { kind: "stopped", url: URL },
    { kind: "reconnecting", url: URL, since: clock.time },
  ]);
  expect(clock.pendingDelays()).toEqual([500]);
});

test.each([
  [1000, "x", { kind: "ended", url: URL, reason: "x" }],
  [1009, "too big", { kind: "ended", url: URL, reason: "too big" }],
  [
    TOKEN_REFUSED_CLOSE,
    "Token refused …",
    { kind: "tokenRefused", url: URL, message: "Token refused …" },
  ],
  [HANDSHAKE_REFUSED_CLOSE, "TLS …", { kind: "handshakeFailed", url: URL, message: "TLS …" }],
])("a close with %i ends the link without retrying", (code, reason, state) => {
  const { link, sockets, clock, states } = makeLink();
  link.send(HELLO);
  sockets.last.open();

  sockets.last.closeWith(code, reason);
  link.send(HELLO);

  expect(states.at(-1)).toEqual(state);
  expect(clock.pendingDelays()).toEqual([]);
  expect(sockets.opened).toHaveLength(1);
});

test("closing the link closes its socket, stops retrying and ignores what follows", () => {
  const { link, sockets, clock, states, events } = makeLink();
  link.send(HELLO);
  sockets.last.closeWith(1006);
  clock.runNext();
  const socket = sockets.last;

  link.close();
  socket.open();
  socket.receive(event(1, { type: "notice", text: "hi" }));
  socket.closeWith(1006);
  link.send(HELLO);

  expect(socket.closed).toBe(true);
  expect(socket.sent).toEqual([]);
  expect(events).toEqual([]);
  expect(states).toHaveLength(1);
  expect(sockets.opened).toHaveLength(2);
});

test("closing a link waiting to retry cancels the retry", () => {
  const { link, sockets, clock } = makeLink();
  link.send(HELLO);
  sockets.last.closeWith(1006);

  link.close();

  expect(clock.pendingDelays()).toEqual([]);
});

test("a link closed before it's used never connects", () => {
  const { link, sockets } = makeLink();

  link.close();
  link.send(HELLO);

  expect(sockets.opened).toEqual([]);
});
