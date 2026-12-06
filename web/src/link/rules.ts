/**
 * The link's reconnect rules, as pure functions of its state and what happened to it: each
 * returns the next state and the effects `LinkSession` carries out.
 *
 * A lost connection is retried with backoff until the link is closed, but for one closed as its
 * stream ended (1000), for a message over the limit (1009), for a token turned away (4401), for a
 * connection that can't be made safely (4403) or for an event that can't be read, which
 * reconnecting would only repeat; on reconnecting, the last `Hello` is sent again with `since`
 * the last `seq` received, then, once an `Attach` was sent, that one again until a `Snapshot`
 * answers it or it's refused, and after that one for the workspace and session the last
 * `Snapshot` showed, and then the last `Watch`, unless it watched nothing, as a new connection
 * watches nothing already. A connection counts as connected only once the control plane speaks
 * on it, as the relay accepts the browser's socket before it reaches the control plane; while
 * the link is reported down, commands but a `Hello`, `Watch` or `Attach` are refused until then.
 */

import type { Attach, CommandEnvelope, EventEnvelope, Hello, Watch } from "../protocol";
import { BACKOFF, type Backoff, computeDelay } from "./backoff";
import { HANDSHAKE_REFUSED_CLOSE, TOKEN_REFUSED_CLOSE } from "./closes";
import type { LinkState } from "./state";
import { decodeEvent, EventUnreadable } from "./wire";

export type HelloEnvelope = CommandEnvelope & { readonly payload: Hello };
export type WatchEnvelope = CommandEnvelope & { readonly payload: Watch };
export type AttachEnvelope = CommandEnvelope & { readonly payload: Attach };

/** Whether the connection open or opening received anything yet. */
export type Heard = "silent" | "heard";

/** Where the link's connection stands. */
export type Connection =
  /** Yet to be sent anything, so never connected. */
  | { readonly kind: "idle" }
  /** A socket is opening. */
  | { readonly kind: "opening"; readonly heard: Heard }
  /** A socket is open, and commands go out on it. */
  | { readonly kind: "open"; readonly heard: Heard }
  /** Down, waiting to connect again. */
  | { readonly kind: "waiting" }
  /** Closed, or ended in a way reconnecting would repeat; never to connect again. */
  | { readonly kind: "closed" };

/**
 * How the last `Attach` sent was answered: not yet, accepted but not yet shown, or settled, by a
 * refusal or by a `Snapshot` answering it.
 */
export type Answer = "unanswered" | "accepted" | "settled";

/** The last `Attach` sent, and how it was answered. */
export interface Attaching {
  readonly envelope: AttachEnvelope;
  readonly answer: Answer;
}

/** Where the link reaches: the relay's WebSocket, and the control plane's URL it reports. */
export interface LinkConfig {
  readonly wsUrl: string;
  readonly url: string;
  readonly backoff: Backoff;
}

/** All the link knows. */
export interface LinkSessionState {
  readonly config: LinkConfig;
  readonly connection: Connection;
  readonly hello: HelloEnvelope | null;
  readonly attaching: Attaching | null;
  readonly watch: WatchEnvelope | null;
  /** The session the last `Snapshot` received showed. */
  readonly viewed: Attach | null;
  /** The last `seq` received. */
  readonly seq: number | null;
  /** Whether the control plane ever spoke on a connection. */
  readonly everLinked: boolean;
  /** Attempts in a row that received nothing. */
  readonly failures: number;
  /** How the link stands, as last reported; `null` until first reported. */
  readonly reported: LinkState | null;
}

/** Something for `LinkSession` to do. */
export type LinkEffect =
  /** Open a socket to `url`, in place of any before it. */
  | { readonly kind: "connect"; readonly url: string }
  /** Send `envelope` on the open socket. */
  | { readonly kind: "send"; readonly envelope: CommandEnvelope }
  /** Call `retryDue` after `delayMs` milliseconds. */
  | { readonly kind: "retry"; readonly delayMs: number }
  /** Stop any retry still to come. */
  | { readonly kind: "cancelRetry" }
  /** Close the socket, if any, and forget it. */
  | { readonly kind: "closeSocket" }
  /** Tell the watchers the link moved to `state`. */
  | { readonly kind: "report"; readonly state: LinkState }
  /** Pass `envelope` on to the listeners. */
  | { readonly kind: "deliver"; readonly envelope: EventEnvelope }
  /** Refuse the command sent, as the connection is down. */
  | { readonly kind: "notConnected" };

/** The link's next state, and what to do to get there, in order. */
export interface LinkStep {
  readonly state: LinkSessionState;
  readonly effects: readonly LinkEffect[];
}

const GOING_AWAY = 1001;

/** The state a close with `reason` leaves the link to `url` in, not to be retried. */
type Ending = (url: string, reason: string) => LinkState;

const ended: Ending = (url, reason) => ({ kind: "ended", url, reason });

/**
 * The close codes that would recur on reconnecting, and the state each ends in: a stream that
 * ended, as an incompatible `Hello`'s does, an event over the limit, which the control plane
 * would resend, a token turned away and a connection that can't be made safely.
 */
const FINAL_CLOSES: ReadonlyMap<number, Ending> = new Map([
  [1000, ended],
  [1009, ended],
  [TOKEN_REFUSED_CLOSE, (url, message) => ({ kind: "tokenRefused", url, message })],
  [HANDSHAKE_REFUSED_CLOSE, (url, message) => ({ kind: "handshakeFailed", url, message })],
]);

/** Why the link ended on an event it can't read, as `error` says. */
export function unreadableReason(error: EventUnreadable): string {
  return `An event can't be read: ${error.message}`;
}

/** The link to the control plane at `url` through `wsUrl`, before it's sent anything. */
export function initialLinkState(wsUrl: string, url: string, backoff = BACKOFF): LinkSessionState {
  return {
    config: { wsUrl, url, backoff },
    connection: { kind: "idle" },
    hello: null,
    attaching: null,
    watch: null,
    viewed: null,
    seq: null,
    everLinked: false,
    failures: 0,
    reported: null,
  };
}

/** `state` with no effects. */
function stay(state: LinkSessionState): LinkStep {
  return { state, effects: [] };
}

/** The relay's URL to open, saying it connected before if the control plane ever spoke. */
export function connectUrl(state: LinkSessionState): string {
  return state.everLinked ? `${state.config.wsUrl}?linked=1` : state.config.wsUrl;
}

/** `state` opening a new socket. */
function connect(state: LinkSessionState): LinkStep {
  return {
    state: { ...state, connection: { kind: "opening", heard: "silent" } },
    effects: [{ kind: "connect", url: connectUrl(state) }],
  };
}

/** `state` started connecting, unless it has or the link is closed. */
function start(state: LinkSessionState): LinkStep {
  return state.connection.kind === "idle" ? connect(state) : stay(state);
}

/** Whether `state` has a socket open to send on. */
function isOpen(state: LinkSessionState): boolean {
  return state.connection.kind === "open";
}

/** `envelope` sent, if `state` is open. */
function sendIfOpen(state: LinkSessionState, envelope: CommandEnvelope): LinkEffect[] {
  return isOpen(state) ? [{ kind: "send", envelope }] : [];
}

/** Whether `envelope` holds a `Hello`. */
function isHello(envelope: CommandEnvelope): envelope is HelloEnvelope {
  return envelope.payload.type === "hello";
}

/** Whether `envelope` holds a `Watch`. */
function isWatch(envelope: CommandEnvelope): envelope is WatchEnvelope {
  return envelope.payload.type === "watch";
}

/** Whether `envelope` holds an `Attach`. */
function isAttach(envelope: CommandEnvelope): envelope is AttachEnvelope {
  return envelope.payload.type === "attach";
}

/** `state` keeping `hello` to greet with, sent at once if open. */
function keepHello(state: LinkSessionState, hello: HelloEnvelope): LinkStep {
  const next = { ...state, hello };
  return { state: next, effects: sendIfOpen(next, greeting(next, hello)) };
}

/** `state` keeping `watch` to send on connecting, sent at once if open. */
function keepWatch(state: LinkSessionState, watch: WatchEnvelope): LinkStep {
  return { state: { ...state, watch }, effects: sendIfOpen(state, watch) };
}

/**
 * Whether `state` sends `envelope`, any command but a `Hello` or `Watch`: an `Attach`, which is
 * sent again on reconnecting, once a socket is open, and anything else only while the link isn't
 * reported down, as the relay closing the socket before the control plane speaks on it would
 * lose it without a report to say so.
 */
function isSendable(state: LinkSessionState, envelope: CommandEnvelope): boolean {
  const down = state.reported !== null && state.reported.kind !== "connected";
  return isOpen(state) && (isAttach(envelope) || !down);
}

/** `state` sending `envelope`, any command but a `Hello` or `Watch`, or refusing it if down. */
function sendOther(state: LinkSessionState, envelope: CommandEnvelope): LinkStep {
  if (!isSendable(state, envelope)) {
    return { state, effects: [{ kind: "notConnected" }] };
  }
  const attaching: Attaching | null = isAttach(envelope)
    ? { envelope, answer: "unanswered" }
    : state.attaching;
  return { state: { ...state, attaching }, effects: [{ kind: "send", envelope }] };
}

/**
 * The link once `envelope` is sent: started, then a `Hello` or a `Watch` kept to send on
 * connecting and sent now if open, and anything else sent if `isSendable`, else refused.
 */
export function sendCommand(state: LinkSessionState, envelope: CommandEnvelope): LinkStep {
  const started = start(state);
  const sent = isHello(envelope)
    ? keepHello(started.state, envelope)
    : isWatch(envelope)
      ? keepWatch(started.state, envelope)
      : sendOther(started.state, envelope);
  return { state: sent.state, effects: [...started.effects, ...sent.effects] };
}

/** `hello` asking for the events since the last `seq` received, if any was. */
function greeting(state: LinkSessionState, hello: HelloEnvelope): HelloEnvelope {
  if (state.seq === null) {
    return hello;
  }
  return { ...hello, payload: { ...hello.payload, since: state.seq } };
}

/**
 * The last `Attach` sent, as it was until a `Snapshot` answers it or it's refused, else for the
 * session the last `Snapshot` received showed, if any was.
 */
function reattach(state: LinkSessionState, attaching: Attaching): AttachEnvelope {
  if (attaching.answer !== "settled" || state.viewed === null) {
    return attaching.envelope;
  }
  return { ...attaching.envelope, payload: state.viewed };
}

/** Whether `watch` names any stream. */
function isWatching(watch: WatchEnvelope | null): watch is WatchEnvelope {
  return (watch?.payload.streams ?? []).length > 0;
}

/**
 * What greets the control plane on a new connection: the last `Hello`, if any, then the
 * `Attach` attaching it again to what it viewed, if one was sent, then the last `Watch`, unless
 * none was sent or it watched nothing.
 */
function greet(state: LinkSessionState): CommandEnvelope[] {
  if (state.hello === null) {
    return [];
  }
  const attach = state.attaching === null ? [] : [reattach(state, state.attaching)];
  const watch = isWatching(state.watch) ? [state.watch] : [];
  return [greeting(state, state.hello), ...attach, ...watch];
}

/** The link once its opening socket opened: greeting the control plane, then open. */
export function openLink(state: LinkSessionState): LinkStep {
  const connection = state.connection;
  if (connection.kind !== "opening") {
    return stay(state);
  }
  return {
    state: { ...state, connection: { kind: "open", heard: connection.heard } },
    effects: greet(state).map((envelope) => ({ kind: "send", envelope })),
  };
}

/** The link ended in `ending`, closing any socket, never to retry. */
function end(state: LinkSessionState, ending: LinkState): LinkStep {
  return {
    state: { ...state, connection: { kind: "closed" }, reported: ending },
    effects: [{ kind: "closeSocket" }, { kind: "report", state: ending }],
  };
}

/** The link moved to `reported`, telling the watchers. */
function report(state: LinkSessionState, reported: LinkState): LinkStep {
  return { state: { ...state, reported }, effects: [{ kind: "report", state: reported }] };
}

/** The event envelope `text` holds, `null` for one to skip, or why it can't be read. */
function readEvent(text: string): EventEnvelope | null | EventUnreadable {
  try {
    return decodeEvent(text);
  } catch (error) {
    return error as EventUnreadable;
  }
}

/**
 * The link once its socket received the text frame `text`: an event to note and pass on, one to
 * skip, or one ending it. The first frame on a connection reports it connected, but for one
 * ending it.
 */
export function receiveFrame(state: LinkSessionState, text: string): LinkStep {
  const connection = state.connection;
  if (connection.kind !== "opening" && connection.kind !== "open") {
    return stay(state);
  }
  const envelope = readEvent(text);
  if (envelope instanceof EventUnreadable) {
    // The control plane would resend it on reconnecting, from the last seq received.
    return end(state, ended(state.config.url, unreadableReason(envelope)));
  }
  const heard = { ...state, connection: { ...connection, heard: "heard" as const } };
  const linked =
    connection.heard === "silent"
      ? report({ ...heard, everLinked: true }, { kind: "connected", url: state.config.url })
      : stay(heard);
  const taken = envelope === null ? stay(linked.state) : take(linked.state, envelope);
  return { state: taken.state, effects: [...linked.effects, ...taken.effects] };
}

/** The link noting `envelope`'s `seq` and what it tells of the view, then passing it on. */
function take(state: LinkSessionState, envelope: EventEnvelope): LinkStep {
  const noted = noteView({ ...state, seq: envelope.seq }, envelope);
  return { state: noted, effects: [{ kind: "deliver", envelope }] };
}

/** `state` noting what `envelope` tells of the view: how it answers the last `Attach`, or what it shows. */
function noteView(state: LinkSessionState, envelope: EventEnvelope): LinkSessionState {
  const attaching = state.attaching;
  const payload = envelope.payload;
  if (attaching === null) {
    return state;
  }
  if (payload.type === "command_accepted" || payload.type === "command_refused") {
    return { ...state, attaching: noteAnswer(attaching, payload.command_id, payload.type) };
  }
  if (payload.type !== "snapshot") {
    return state;
  }
  const viewed: Attach = {
    type: "attach",
    workspace: envelope.workspace || attaching.envelope.payload.workspace,
    session: payload.session.id,
  };
  return { ...state, attaching: noteShown(attaching, viewed), viewed };
}

/** `attaching` once the command `commandId` was accepted or refused, as `type` says. */
function noteAnswer(
  attaching: Attaching,
  commandId: string,
  type: "command_accepted" | "command_refused",
): Attaching {
  if (commandId !== attaching.envelope.command_id) {
    return attaching;
  }
  const accepted = attaching.answer !== "settled" && type === "command_accepted";
  return { ...attaching, answer: accepted ? "accepted" : "settled" };
}

/** Whether `one` and `other` attach to the same workspace and session. */
function isSameAttach(one: Attach, other: Attach): boolean {
  return one.workspace === other.workspace && one.session === other.session;
}

/**
 * `attaching` once a `Snapshot` showed `viewed`: answered if it's the session it named or it
 * came after the `Attach` was accepted.
 */
function noteShown(attaching: Attaching, viewed: Attach): Attaching {
  const answers =
    attaching.answer === "accepted" || isSameAttach(viewed, attaching.envelope.payload);
  return answers ? { ...attaching, answer: "settled" } : attaching;
}

/**
 * The link once its socket closed with `code` and `reason`, at `now`, with `chance` a random
 * number from 0 up to 1: ended if it closed in a way that would recur, else reporting the
 * control plane shutting down if it said so, and retrying. Only a connection that received
 * something resets the backoff, so one dropped as soon as it opens counts as a failure.
 */
export function loseSocket(
  state: LinkSessionState,
  close: { readonly code: number; readonly reason: string },
  now: number,
  chance: number,
): LinkStep {
  const connection = state.connection;
  if (connection.kind !== "opening" && connection.kind !== "open") {
    return stay(state);
  }
  const counted = { ...state, failures: connection.heard === "heard" ? 0 : state.failures };
  const ending = FINAL_CLOSES.get(close.code);
  if (ending !== undefined) {
    return end(counted, ending(state.config.url, close.reason));
  }
  const stopped =
    close.code === GOING_AWAY
      ? report(counted, { kind: "stopped", url: state.config.url })
      : stay(counted);
  const retrying = retryLater(stopped.state, now, chance);
  return { state: retrying.state, effects: [...stopped.effects, ...retrying.effects] };
}

/** The link reported down, from `now` unless it already was, waiting to connect again. */
function retryLater(state: LinkSessionState, now: number, chance: number): LinkStep {
  const down =
    state.reported?.kind === "reconnecting"
      ? stay(state)
      : report(state, { kind: "reconnecting", url: state.config.url, since: now });
  const wait = computeDelay(state.failures, chance, state.config.backoff);
  return {
    state: { ...down.state, connection: { kind: "waiting" }, failures: state.failures + 1 },
    effects: [...down.effects, { kind: "retry", delayMs: wait }],
  };
}

/** The link once its wait to connect again is over: connecting, unless it stopped waiting. */
export function retryDue(state: LinkSessionState): LinkStep {
  return state.connection.kind === "waiting" ? connect(state) : stay(state);
}

/** The link closed by its user: its socket closed, no retry to come, never to connect again. */
export function closeLink(state: LinkSessionState): LinkStep {
  return {
    state: { ...state, connection: { kind: "closed" } },
    effects: [{ kind: "cancelRetry" }, { kind: "closeSocket" }],
  };
}
