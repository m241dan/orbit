import type { Attach, CommandEnvelope, EventEnvelope, Hello, Watch } from "../protocol";
import { BACKOFF, type Backoff, computeDelay } from "./backoff";
import { HANDSHAKE_REFUSED_CLOSE, TOKEN_REFUSED_CLOSE } from "./closes";
import type { LinkState } from "./state";
import { decodeEvent, EventUnreadable } from "./wire";

export type HelloEnvelope = CommandEnvelope & { readonly payload: Hello };
export type WatchEnvelope = CommandEnvelope & { readonly payload: Watch };
export type AttachEnvelope = CommandEnvelope & { readonly payload: Attach };

export type Heard = "silent" | "heard";

export type Connection =
  | { readonly kind: "idle" }
  | { readonly kind: "opening"; readonly heard: Heard }
  | { readonly kind: "open"; readonly heard: Heard }
  | { readonly kind: "waiting" }
  | { readonly kind: "closed" };

export type Answer = "unanswered" | "accepted" | "settled";

export interface Attaching {
  readonly envelope: AttachEnvelope;
  readonly answer: Answer;
}

export interface LinkConfig {
  readonly wsUrl: string;
  readonly url: string;
  readonly backoff: Backoff;
}

export interface LinkSessionState {
  readonly config: LinkConfig;
  readonly connection: Connection;
  readonly hello: HelloEnvelope | null;
  readonly attaching: Attaching | null;
  readonly watch: WatchEnvelope | null;
  readonly viewed: Attach | null;
  readonly seq: number | null;
  readonly everLinked: boolean;
  readonly failures: number;
  readonly reported: LinkState | null;
}

export type LinkEffect =
  | { readonly kind: "connect"; readonly url: string }
  | { readonly kind: "send"; readonly envelope: CommandEnvelope }
  | { readonly kind: "retry"; readonly delayMs: number }
  | { readonly kind: "cancelRetry" }
  | { readonly kind: "closeSocket" }
  | { readonly kind: "report"; readonly state: LinkState }
  | { readonly kind: "deliver"; readonly envelope: EventEnvelope }
  | { readonly kind: "notConnected" };

export interface LinkStep {
  readonly state: LinkSessionState;
  readonly effects: readonly LinkEffect[];
}

const GOING_AWAY = 1001;

type Ending = (url: string, reason: string) => LinkState;

const ended: Ending = (url, reason) => ({ kind: "ended", url, reason });

const FINAL_CLOSES: ReadonlyMap<number, Ending> = new Map([
  [1000, ended],
  [1009, ended],
  [TOKEN_REFUSED_CLOSE, (url, message) => ({ kind: "tokenRefused", url, message })],
  [HANDSHAKE_REFUSED_CLOSE, (url, message) => ({ kind: "handshakeFailed", url, message })],
]);

export function unreadableReason(error: EventUnreadable): string {
  return `An event can't be read: ${error.message}`;
}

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

function stay(state: LinkSessionState): LinkStep {
  return { state, effects: [] };
}

export function connectUrl(state: LinkSessionState): string {
  return state.everLinked ? `${state.config.wsUrl}?linked=1` : state.config.wsUrl;
}

function connect(state: LinkSessionState): LinkStep {
  return {
    state: { ...state, connection: { kind: "opening", heard: "silent" } },
    effects: [{ kind: "connect", url: connectUrl(state) }],
  };
}

function start(state: LinkSessionState): LinkStep {
  return state.connection.kind === "idle" ? connect(state) : stay(state);
}

function isOpen(state: LinkSessionState): boolean {
  return state.connection.kind === "open";
}

function sendIfOpen(state: LinkSessionState, envelope: CommandEnvelope): LinkEffect[] {
  return isOpen(state) ? [{ kind: "send", envelope }] : [];
}

function isHello(envelope: CommandEnvelope): envelope is HelloEnvelope {
  return envelope.payload.type === "hello";
}

function isWatch(envelope: CommandEnvelope): envelope is WatchEnvelope {
  return envelope.payload.type === "watch";
}

function isAttach(envelope: CommandEnvelope): envelope is AttachEnvelope {
  return envelope.payload.type === "attach";
}

function keepHello(state: LinkSessionState, hello: HelloEnvelope): LinkStep {
  const next = { ...state, hello };
  return { state: next, effects: sendIfOpen(next, greeting(next, hello)) };
}

function keepWatch(state: LinkSessionState, watch: WatchEnvelope): LinkStep {
  return { state: { ...state, watch }, effects: sendIfOpen(state, watch) };
}

function isSendable(state: LinkSessionState, envelope: CommandEnvelope): boolean {
  const down = state.reported !== null && state.reported.kind !== "connected";
  return isOpen(state) && (isAttach(envelope) || !down);
}

function sendOther(state: LinkSessionState, envelope: CommandEnvelope): LinkStep {
  if (!isSendable(state, envelope)) {
    return { state, effects: [{ kind: "notConnected" }] };
  }
  const attaching: Attaching | null = isAttach(envelope)
    ? { envelope, answer: "unanswered" }
    : state.attaching;
  return { state: { ...state, attaching }, effects: [{ kind: "send", envelope }] };
}

export function sendCommand(state: LinkSessionState, envelope: CommandEnvelope): LinkStep {
  const started = start(state);
  const sent = isHello(envelope)
    ? keepHello(started.state, envelope)
    : isWatch(envelope)
      ? keepWatch(started.state, envelope)
      : sendOther(started.state, envelope);
  return { state: sent.state, effects: [...started.effects, ...sent.effects] };
}

function greeting(state: LinkSessionState, hello: HelloEnvelope): HelloEnvelope {
  if (state.seq === null) {
    return hello;
  }
  return { ...hello, payload: { ...hello.payload, since: state.seq } };
}

function reattach(state: LinkSessionState, attaching: Attaching): AttachEnvelope {
  if (attaching.answer !== "settled" || state.viewed === null) {
    return attaching.envelope;
  }
  return { ...attaching.envelope, payload: state.viewed };
}

function isWatching(watch: WatchEnvelope | null): watch is WatchEnvelope {
  return (watch?.payload.streams ?? []).length > 0;
}

function greet(state: LinkSessionState): CommandEnvelope[] {
  if (state.hello === null) {
    return [];
  }
  const attach = state.attaching === null ? [] : [reattach(state, state.attaching)];
  const watch = isWatching(state.watch) ? [state.watch] : [];
  return [greeting(state, state.hello), ...attach, ...watch];
}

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

function end(state: LinkSessionState, ending: LinkState): LinkStep {
  return {
    state: { ...state, connection: { kind: "closed" }, reported: ending },
    effects: [{ kind: "closeSocket" }, { kind: "report", state: ending }],
  };
}

function report(state: LinkSessionState, reported: LinkState): LinkStep {
  return { state: { ...state, reported }, effects: [{ kind: "report", state: reported }] };
}

function readEvent(text: string): EventEnvelope | null | EventUnreadable {
  try {
    return decodeEvent(text);
  } catch (error) {
    return error as EventUnreadable;
  }
}

export function receiveFrame(state: LinkSessionState, text: string): LinkStep {
  const connection = state.connection;
  if (connection.kind !== "opening" && connection.kind !== "open") {
    return stay(state);
  }
  const envelope = readEvent(text);
  if (envelope instanceof EventUnreadable) {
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

function take(state: LinkSessionState, envelope: EventEnvelope): LinkStep {
  const noted = noteView({ ...state, seq: envelope.seq }, envelope);
  return { state: noted, effects: [{ kind: "deliver", envelope }] };
}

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
  return { ...state, attaching: showNote(attaching, viewed), viewed };
}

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

function isSameAttach(one: Attach, other: Attach): boolean {
  return one.workspace === other.workspace && one.session === other.session;
}

function showNote(attaching: Attaching, viewed: Attach): Attaching {
  const answers =
    attaching.answer === "accepted" || isSameAttach(viewed, attaching.envelope.payload);
  return answers ? { ...attaching, answer: "settled" } : attaching;
}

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

export function retryDue(state: LinkSessionState): LinkStep {
  return state.connection.kind === "waiting" ? connect(state) : stay(state);
}

export function closeLink(state: LinkSessionState): LinkStep {
  return {
    state: { ...state, connection: { kind: "closed" } },
    effects: [{ kind: "cancelRetry" }, { kind: "closeSocket" }],
  };
}
