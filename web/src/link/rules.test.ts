/** The link's reconnect rules: final closes, going away, the backoff, reattaching and `?linked=1`. */

import type { CommandEnvelope } from "../protocol";
import { event } from "../testing/fakes";
import { HANDSHAKE_REFUSED_CLOSE, TOKEN_REFUSED_CLOSE, UNREACHABLE_CLOSE } from "./closes";
import {
  type Connection,
  closed,
  commandSent,
  connectUrl,
  frameReceived,
  initialLinkState,
  type LinkSessionState,
  type LinkStep,
  opened,
  retryDue,
  socketClosed,
} from "./rules";

const WS_URL = "ws://relay/ws";
const URL = "wss://cp/";
const NOW = 1_000;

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
const SEND: CommandEnvelope = {
  command_id: "m1",
  payload: { type: "send_message", agent: "planner", text: "hi" },
};

const INITIAL = initialLinkState(WS_URL, URL);

/** Something that happens to the link, as the step it takes the link to. */
type Happening = (state: LinkSessionState) => LinkStep;

const sent =
  (envelope: CommandEnvelope): Happening =>
  (state) =>
    commandSent(state, envelope);
const OPENED: Happening = opened;
const received =
  (frame: object | string): Happening =>
  (state) =>
    frameReceived(state, typeof frame === "string" ? frame : JSON.stringify(frame));
const lost =
  (code = 1006, reason = ""): Happening =>
  (state) =>
    socketClosed(state, { code, reason }, NOW, 0);
const RETRY_DUE: Happening = retryDue;

/** The step `happening` takes the link in `state` to. */
function step(state: LinkSessionState, happening: Happening): LinkStep {
  return happening(state);
}

/** The link after `happenings`, from `INITIAL`. */
function after(...happenings: Happening[]): LinkSessionState {
  return happenings.reduce((state, happening) => step(state, happening).state, INITIAL);
}

/** The commands sent opening the next connection of the link after `happenings`. */
function greeting(...happenings: Happening[]): CommandEnvelope[] {
  const effects = step(after(...happenings, lost(), RETRY_DUE), OPENED).effects;
  return effects.flatMap((effect) => (effect.kind === "send" ? [effect.envelope] : []));
}

const CONNECTED: Happening[] = [sent(HELLO), OPENED];
const ACCEPTED_A1: Happening = received(event(1, { type: "command_accepted", command_id: "a1" }));
const REFUSED_A1: Happening = received(
  event(1, { type: "command_refused", command_id: "a1", code: "unknown", message: "no" }),
);
const ACCEPTED_A2: Happening = received(event(3, { type: "command_accepted", command_id: "a2" }));
const REFUSED_A2: Happening = received(
  event(3, { type: "command_refused", command_id: "a2", code: "unknown", message: "no" }),
);

/** A received `Snapshot` of session `session`, in `workspace` if given. */
function snapshot(session: string, workspace?: string): Happening {
  return received(
    event(2, { type: "snapshot", session: { id: session, name: session } }, workspace),
  );
}

/** `ATTACH` for session `session` of workspace `w`, with `ATTACH`'s id. */
function attachTo(session: string): CommandEnvelope {
  return { ...ATTACH, payload: { type: "attach", workspace: "w", session } };
}

test.each([
  [1000, "x", { kind: "ended", url: URL, reason: "x" }],
  [1009, "too big", { kind: "ended", url: URL, reason: "too big" }],
  [TOKEN_REFUSED_CLOSE, "Token …", { kind: "tokenRefused", url: URL, message: "Token …" }],
  [HANDSHAKE_REFUSED_CLOSE, "TLS …", { kind: "handshakeFailed", url: URL, message: "TLS …" }],
])("a close with %i ends the link, closing the socket, without retrying", (code, reason, state) => {
  const { state: next, effects } = step(after(...CONNECTED), lost(code, reason));

  expect(effects).toEqual([{ kind: "closeSocket" }, { kind: "report", state }]);
  expect(next.connection).toEqual({ kind: "closed" });
  expect(next.reported).toEqual(state);
});

test.each([
  [1006, [{ kind: "reconnecting", url: URL, since: NOW }]],
  [UNREACHABLE_CLOSE, [{ kind: "reconnecting", url: URL, since: NOW }]],
  [
    1001,
    [
      { kind: "stopped", url: URL },
      { kind: "reconnecting", url: URL, since: NOW },
    ],
  ],
])("a close with %i reports %j, then retries after the first wait", (code, states) => {
  const { state: next, effects } = step(after(...CONNECTED), lost(code));

  expect(effects).toEqual([
    ...states.map((state) => ({ kind: "report", state })),
    { kind: "retry", delayMs: 500 },
  ]);
  expect(next.connection).toEqual({ kind: "waiting" });
});

test("reconnecting is reported once while the link stays down", () => {
  const { effects } = step(after(sent(HELLO), lost(), RETRY_DUE), lost());

  expect(effects).toEqual([{ kind: "retry", delayMs: 1000 }]);
});

test.each([
  ["nothing was received", [], 1000],
  ["a frame was received", [received(event(1, { type: "notice", text: "hi" }))], 500],
  ["only a skipped frame was received", [received({ seq: 1, payload: { type: "new" } })], 500],
])("after a failure, the wait resets only once %s", (_, frames, wait) => {
  const { effects } = step(after(sent(HELLO), lost(), RETRY_DUE, OPENED, ...frames), lost());

  expect(effects.at(-1)).toEqual({ kind: "retry", delayMs: wait });
});

test("the backoff passed in sets the waits", () => {
  const state = initialLinkState(WS_URL, URL, { firstMs: 100, mostMs: 100, jitter: 0 });

  const { effects } = socketClosed(
    commandSent(state, HELLO).state,
    { code: 1006, reason: "" },
    0,
    0,
  );

  expect(effects.at(-1)).toEqual({ kind: "retry", delayMs: 100 });
});

test.each([
  ["never connected", [sent(HELLO)], WS_URL],
  ["opened but never spoken to", [...CONNECTED, lost(), RETRY_DUE], WS_URL],
  [
    "spoken to before",
    [...CONNECTED, received(event(1, { type: "notice", text: "hi" })), lost(), RETRY_DUE],
    `${WS_URL}?linked=1`,
  ],
])("a link %s connects to %s", (_, happenings, url) => {
  expect(connectUrl(after(...happenings))).toBe(url);
});

test("the first command connects, and a retry due connects again saying it was linked", () => {
  const spoken = after(...CONNECTED, received(event(1, { type: "notice", text: "hi" })), lost());

  expect(commandSent(INITIAL, WATCH).effects).toEqual([{ kind: "connect", url: WS_URL }]);
  expect(retryDue(spoken).effects).toEqual([{ kind: "connect", url: `${WS_URL}?linked=1` }]);
});

test("the first frame on a connection reports it connected, then passes the event on", () => {
  const notice = event(1, { type: "notice", text: "hi" });
  const first = step(after(...CONNECTED), received(notice));
  const second = step(first.state, received(event(2, { type: "notice", text: "again" })));

  expect(first.effects).toEqual([
    { kind: "report", state: { kind: "connected", url: URL } },
    { kind: "deliver", envelope: notice },
  ]);
  expect(second.effects.map((effect) => effect.kind)).toEqual(["deliver"]);
});

test("an event that can't be read ends the link with the wording", () => {
  const { effects } = step(after(...CONNECTED), received({ seq: 1, payload: {} }));

  expect(effects).toEqual([
    { kind: "closeSocket" },
    {
      kind: "report",
      state: { kind: "ended", url: URL, reason: "An event can't be read: The payload has no type" },
    },
  ]);
});

test("commands other than Hello and Watch are refused while down and sent while open", () => {
  expect(commandSent(after(sent(HELLO)), SEND).effects).toEqual([{ kind: "notConnected" }]);
  expect(commandSent(INITIAL, SEND).effects).toEqual([
    { kind: "connect", url: WS_URL },
    { kind: "notConnected" },
  ]);
  expect(commandSent(after(...CONNECTED), SEND).effects).toEqual([
    { kind: "send", envelope: SEND },
  ]);
});

test("while reported down, commands but an Attach are refused until the control plane speaks", () => {
  const down = after(...CONNECTED, lost(), RETRY_DUE, OPENED);

  expect(commandSent(down, SEND).effects).toEqual([{ kind: "notConnected" }]);
  expect(commandSent(down, ATTACH).effects).toEqual([{ kind: "send", envelope: ATTACH }]);
  expect(
    commandSent(step(down, received(event(1, { type: "notice", text: "hi" }))).state, SEND).effects,
  ).toEqual([{ kind: "send", envelope: SEND }]);
});

test("a Hello sent while open goes out asking since the last seq", () => {
  const state = after(...CONNECTED, received(event(9, { type: "notice", text: "hi" })));

  expect(commandSent(state, HELLO).effects).toEqual([
    { kind: "send", envelope: { ...HELLO, payload: { ...HELLO.payload, since: 9 } } },
  ]);
});

test.each<[string, Happening[], CommandEnvelope[]]>([
  ["without a Hello, nothing", [sent(WATCH), OPENED], []],
  ["with a Watch, the Hello and the Watch", [...CONNECTED, sent(WATCH)], [HELLO, WATCH]],
  [
    "with an unanswered Attach, it as it was",
    [...CONNECTED, sent(ATTACH), snapshot("s9", "w")],
    [HELLO, ATTACH],
  ],
  [
    "with a refused Attach, it as it was",
    [...CONNECTED, sent(ATTACH), REFUSED_A1],
    [HELLO, ATTACH],
  ],
  [
    "with an Attach accepted then shown another session, that session",
    [...CONNECTED, sent(ATTACH), ACCEPTED_A1, snapshot("s2", "w")],
    [HELLO, attachTo("s2")],
  ],
  [
    "with an Attach shown its own session, a later Snapshot's session",
    [...CONNECTED, sent(ATTACH), snapshot("s1"), snapshot("s3")],
    [HELLO, attachTo("s3")],
  ],
  [
    "with answers and Snapshots before the Attach, the Attach as it was",
    [...CONNECTED, ACCEPTED_A1, snapshot("s1", "w"), sent(ATTACH)],
    [HELLO, ATTACH],
  ],
])("a reconnection greets %s", (_, happenings, commands) => {
  expect(greeting(...happenings).map(withoutSince)).toEqual(commands);
});

/** A viewer of s1 through the accepted `ATTACH`, then sending `ATTACH_S2`. */
const VIEWING_THEN_ATTACHING: Happening[] = [
  ...CONNECTED,
  sent(ATTACH),
  ACCEPTED_A1,
  snapshot("s1", "w"),
  sent(ATTACH_S2),
];

test.each<[string, Happening[], CommandEnvelope]>([
  ["pending", [], ATTACH_S2],
  ["accepted, not yet shown", [ACCEPTED_A2], ATTACH_S2],
  ["refused", [REFUSED_A2], { ...ATTACH_S2, payload: attachTo("s1").payload }],
  [
    "refused, then accepted",
    [REFUSED_A2, ACCEPTED_A2],
    { ...ATTACH_S2, payload: attachTo("s1").payload },
  ],
  ["accepted, then shown", [ACCEPTED_A2, snapshot("s2", "w")], ATTACH_S2],
  [
    "accepted, then refused",
    [ACCEPTED_A2, REFUSED_A2],
    { ...ATTACH_S2, payload: attachTo("s1").payload },
  ],
])("an Attach after viewing s1 that's %s reattaches as expected", (_, answers, attach) => {
  expect(greeting(...VIEWING_THEN_ATTACHING, ...answers)[1]).toEqual(attach);
});

/** `envelope` with no `since`, so greetings compare to the commands sent. */
function withoutSince(envelope: CommandEnvelope): CommandEnvelope {
  if (envelope.payload.type !== "hello") {
    return envelope;
  }
  const { since: _, ...payload } = envelope.payload;
  return { ...envelope, payload };
}

test("closing the link cancels the retry, closes the socket and stops connecting", () => {
  const { state, effects } = closed(after(sent(HELLO), lost()));

  expect(effects).toEqual([{ kind: "cancelRetry" }, { kind: "closeSocket" }]);
  expect(commandSent(state, HELLO).effects).toEqual([]);
  expect(retryDue(state).effects).toEqual([]);
});

test.each<[string, Connection]>([
  ["idle", { kind: "idle" }],
  ["waiting", { kind: "waiting" }],
  ["closed", { kind: "closed" }],
])("a link %s takes no socket's opening, frame or close", (_, connection) => {
  const state: LinkSessionState = { ...INITIAL, connection };

  expect(opened(state)).toEqual({ state, effects: [] });
  expect(frameReceived(state, "{}")).toEqual({ state, effects: [] });
  expect(socketClosed(state, { code: 1006, reason: "" }, NOW, 0)).toEqual({ state, effects: [] });
});

test("a link already open takes no second opening", () => {
  const state = after(...CONNECTED);

  expect(opened(state)).toEqual({ state, effects: [] });
});
