/**
 * The link to the control plane through the relay's WebSocket: one text frame per envelope.
 *
 * A lost connection is retried with backoff until the link is closed, but for one closed as its
 * stream ended (1000), for a message over the limit (1009), for a token turned away (4401), for a
 * connection that can't be made safely (4403) or for an event that can't be read, which
 * reconnecting would only repeat; on reconnecting, the last `Hello` is sent again with `since`
 * the last `seq` received, then, once an `Attach` was sent, that one again until a `Snapshot`
 * answers it or it's refused, and after that one for the workspace and session the last
 * `Snapshot` showed, and then the last `Watch`, unless it watched nothing, as a new connection
 * watches nothing already. How the link stands is reported to whoever watches it: a connection
 * counts as connected only once the control plane speaks on it, as the relay accepts the
 * browser's socket before it reaches the control plane.
 */

import type { Attach, CommandEnvelope, EventEnvelope, Hello, Watch } from "../protocol";
import { type Backoff, delay } from "./backoff";
import type { Clock, Timer } from "./clock";
import { HANDSHAKE_REFUSED_CLOSE, TOKEN_REFUSED_CLOSE } from "./closes";
import type { OpenSocket, Socket } from "./socket";
import type { LinkState } from "./state";
import { decodeEvent, EventUnreadable, encode } from "./wire";

/** A command other than `Hello` or `Watch` sent while the connection is down. */
export class NotConnected extends Error {
  override readonly name = "NotConnected";

  constructor() {
    super("Not connected");
  }
}

/** What the link reaches outside through: sockets, the clock and randomness. */
export interface LinkDeps {
  readonly openSocket: OpenSocket;
  readonly clock: Clock;
  /** A random number from 0 up to 1. */
  readonly random: () => number;
  readonly backoff?: Backoff;
}

type HelloEnvelope = CommandEnvelope & { readonly payload: Hello };
type WatchEnvelope = CommandEnvelope & { readonly payload: Watch };
type AttachEnvelope = CommandEnvelope & { readonly payload: Attach };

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

/** The event envelope `text` holds, `null` for one to skip, or why it can't be read. */
function readEvent(text: string): EventEnvelope | null | EventUnreadable {
  try {
    return decodeEvent(text);
  } catch (error) {
    return error as EventUnreadable;
  }
}

/** Whether `one` and `other` attach to the same workspace and session. */
function isSameAttach(one: Attach, other: Attach): boolean {
  return one.workspace === other.workspace && one.session === other.session;
}

/** Whether `envelope` holds an `Attach`. */
function isAttach(envelope: CommandEnvelope): envelope is AttachEnvelope {
  return envelope.payload.type === "attach";
}

/** Whether `watch` names any stream. */
function isWatching(watch: WatchEnvelope): boolean {
  return (watch.payload.streams ?? []).length > 0;
}

/**
 * The control plane at `controlPlaneUrl`, through the relay's WebSocket at `wsUrl`, reached as
 * `deps` says. It connects once it's first sent something, and reports it connected on the
 * first frame the control plane sends. While the socket is down, or yet to open and be greeted,
 * `send` throws `NotConnected`, but for a `Hello` or a `Watch`, which is kept to be sent on
 * connecting; once it's open, other commands go out on it, the relay holding them until the
 * control plane is reached.
 */
export class LinkSession {
  readonly #wsUrl: string;
  readonly #url: string;
  readonly #deps: LinkDeps;
  #socket: Socket | null = null; // The socket open or opening.
  #live: Socket | null = null; // The socket once open and greeted.
  #hello: HelloEnvelope | null = null; // The last Hello sent.
  #attach: AttachEnvelope | null = null; // The last Attach sent.
  #watch: WatchEnvelope | null = null; // The last Watch sent.
  #pending = false; // Whether the last Attach sent is yet to be shown or refused.
  #accepted = false; // Whether the last Attach sent was accepted.
  #viewed: Attach | null = null; // The session the last Snapshot received showed.
  #seq: number | null = null; // The last seq received.
  #everLinked = false; // Whether the control plane ever spoke on a connection.
  #received = false; // Whether the socket open or opening received anything.
  #failures = 0; // Attempts in a row that received nothing.
  #retry: Timer | null = null;
  #started = false;
  #closed = false; // Closed, or ended in a way reconnecting would repeat.
  readonly #watchers: ((state: LinkState) => void)[] = [];
  readonly #listeners: ((envelope: EventEnvelope) => void)[] = [];
  /** How the link stands; `null` until the control plane first speaks or a connection closes. */
  state: LinkState | null = null;

  constructor(wsUrl: string, controlPlaneUrl: string, deps: LinkDeps) {
    this.#wsUrl = wsUrl;
    this.#url = controlPlaneUrl;
    this.#deps = deps;
  }

  /** Have `changed` called with each state the link moves to. */
  watch(changed: (state: LinkState) => void): void {
    this.#watchers.push(changed);
  }

  /** Have `received` called with each event the control plane sends, across reconnections. */
  listen(received: (envelope: EventEnvelope) => void): void {
    this.#listeners.push(received);
  }

  /**
   * Send `envelope`; throws `NotConnected` while the connection is down, unless it holds a
   * `Hello` or a `Watch`, which is sent on connecting.
   */
  send(envelope: CommandEnvelope): void {
    this.#start();
    if (envelope.payload.type === "hello" || envelope.payload.type === "watch") {
      this.#keep(envelope as HelloEnvelope | WatchEnvelope);
      return;
    }
    const live = this.#live;
    if (live === null) {
      throw new NotConnected();
    }
    if (isAttach(envelope)) {
      this.#attach = envelope;
      this.#pending = true;
      this.#accepted = false;
    }
    live.send(encode(envelope));
  }

  /** Close the WebSocket and stop reconnecting. */
  close(): void {
    this.#closed = true;
    this.#retry?.cancel();
    this.#retry = null;
    const socket = this.#socket;
    this.#drop();
    socket?.close();
  }

  /** Keep `envelope`, a `Hello` or a `Watch`, to send on connecting, and send it now if up. */
  #keep(envelope: HelloEnvelope | WatchEnvelope): void {
    if (envelope.payload.type === "hello") {
      this.#hello = envelope as HelloEnvelope;
      this.#live?.send(encode(this.#greeting(this.#hello)));
      return;
    }
    this.#watch = envelope as WatchEnvelope;
    this.#live?.send(encode(envelope));
  }

  /** Start connecting, unless it's started or the link is closed. */
  #start(): void {
    if (this.#started || this.#closed) {
      return;
    }
    this.#started = true;
    this.#connect();
  }

  /** Open a new socket, saying it connected before if the control plane ever spoke on one. */
  #connect(): void {
    this.#retry = null;
    this.#received = false;
    const url = this.#everLinked ? `${this.#wsUrl}?linked=1` : this.#wsUrl;
    // Each handler acts only while its socket is the link's, not after it's dropped.
    const socket: Socket = this.#deps.openSocket(url, {
      opened: () => socket === this.#socket && this.#opened(socket),
      received: (text) => socket === this.#socket && this.#take(text),
      closed: (code, reason) => socket === this.#socket && this.#lost(code, reason),
    });
    this.#socket = socket;
  }

  /**
   * Greet the control plane on `socket` with the last `Hello`, if any, then send commands on it.
   * It's reported connected only once the control plane speaks on it.
   */
  #opened(socket: Socket): void {
    this.#greet(socket);
    this.#live = socket;
  }

  /**
   * Send the last `Hello` on `socket`, if any, then, if an `Attach` was sent, the one attaching
   * the connection again to what it viewed, then the last `Watch`, unless none was sent or it
   * watched nothing.
   */
  #greet(socket: Socket): void {
    if (this.#hello === null) {
      return;
    }
    socket.send(encode(this.#greeting(this.#hello)));
    if (this.#attach !== null) {
      socket.send(encode(this.#reattach(this.#attach)));
    }
    if (this.#watch !== null && isWatching(this.#watch)) {
      socket.send(encode(this.#watch));
    }
  }

  /** `hello` asking for the events since the last `seq` received, if any was. */
  #greeting(hello: HelloEnvelope): HelloEnvelope {
    if (this.#seq === null) {
      return hello;
    }
    return { ...hello, payload: { ...hello.payload, since: this.#seq } };
  }

  /**
   * `attach`, the last `Attach` sent, as it was until a `Snapshot` answers it or it's refused,
   * else for the session the last `Snapshot` received showed, if any was.
   */
  #reattach(attach: AttachEnvelope): AttachEnvelope {
    if (this.#pending || this.#viewed === null) {
      return attach;
    }
    return { ...attach, payload: this.#viewed };
  }

  /**
   * Take the text frame `text`: an event to note and pass on, one to skip, or one ending it. The
   * first frame on a connection reports it connected, but for one ending it.
   */
  #take(text: string): void {
    const first = !this.#received;
    this.#received = true;
    const envelope = readEvent(text);
    if (envelope instanceof EventUnreadable) {
      // The control plane would resend it on reconnecting, from the last seq received.
      this.#end(ended(this.#url, `An event can't be read: ${envelope.message}`));
      return;
    }
    if (first) {
      this.#linked();
    }
    if (envelope !== null) {
      this.#seq = envelope.seq;
      this.#note(envelope);
      for (const received of this.#listeners) {
        received(envelope);
      }
    }
  }

  /** Note that the control plane spoke on the connection, and report it connected. */
  #linked(): void {
    this.#everLinked = true;
    this.#report({ kind: "connected", url: this.#url });
  }

  /**
   * Note what `envelope` tells of the view: whether it answers the last `Attach` sent, and the
   * session it shows, if it holds a `Snapshot`.
   */
  #note(envelope: EventEnvelope): void {
    const attach = this.#attach;
    const answer = envelope.payload;
    if (answer.type !== "command_accepted" && answer.type !== "command_refused") {
      this.#noteShown(envelope);
    } else if (answer.command_id === attach?.command_id) {
      this.#accepted = answer.type === "command_accepted";
      this.#pending = this.#pending && this.#accepted;
    }
  }

  /**
   * Note the session `envelope` shows, if it holds a `Snapshot`, in the workspace it names, or
   * else that of the last `Attach` sent, as answering that `Attach` if it's the one it named or
   * it came after the `Attach` was accepted.
   */
  #noteShown(envelope: EventEnvelope): void {
    const snapshot = envelope.payload;
    const attached = this.#attach?.payload;
    if (snapshot.type !== "snapshot" || attached === undefined) {
      return;
    }
    const workspace = envelope.workspace || attached.workspace;
    const viewed: Attach = { type: "attach", workspace, session: snapshot.session.id };
    this.#viewed = viewed;
    this.#pending = this.#pending && !(this.#accepted || isSameAttach(viewed, attached));
  }

  /**
   * Note how the connection closed, with `code` and `reason`: end the link if it closed in a
   * way that would recur, else report the control plane shutting down if it said so, and
   * retry. Only a connection that received something resets the backoff, so one dropped as
   * soon as it opens counts as a failure.
   */
  #lost(code: number, reason: string): void {
    this.#drop();
    this.#failures = this.#received ? 0 : this.#failures;
    const ending = FINAL_CLOSES.get(code);
    if (ending !== undefined) {
      this.#end(ending(this.#url, reason));
      return;
    }
    if (code === GOING_AWAY) {
      this.#report({ kind: "stopped", url: this.#url });
    }
    this.#retryLater();
  }

  /** Report the link down, from now unless it already was, and connect again after the wait. */
  #retryLater(): void {
    if (this.state?.kind !== "reconnecting") {
      this.#report({ kind: "reconnecting", url: this.#url, since: this.#deps.clock.now() });
    }
    const wait = delay(this.#failures, this.#deps.random(), this.#deps.backoff);
    this.#failures += 1;
    this.#retry = this.#deps.clock.after(wait, () => this.#connect());
  }

  /** End the link in `state`, closing any socket, never to retry. */
  #end(state: LinkState): void {
    this.#closed = true;
    const socket = this.#socket;
    this.#drop();
    socket?.close();
    this.#report(state);
  }

  /** Forget the socket, so nothing more is sent on it nor taken from it. */
  #drop(): void {
    this.#socket = null;
    this.#live = null;
  }

  /** Move to `state`, telling the watchers. */
  #report(state: LinkState): void {
    this.state = state;
    for (const changed of this.#watchers) {
      changed(state);
    }
  }
}
