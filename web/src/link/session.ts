/**
 * The link to the control plane through the relay's WebSocket: one text frame per envelope.
 *
 * It owns the socket, the retry timer and those watching and listening, and carries out what
 * the reconnect rules in `rules.ts` decide: when to retry, what to greet a connection with, and
 * how each close ends the link. How the link stands is reported to whoever watches it.
 */

import type { CommandEnvelope, EventEnvelope } from "../protocol";
import type { Backoff } from "./backoff";
import type { Clock, Timer } from "./clock";
import {
  closeLink,
  initialLinkState,
  type LinkEffect,
  type LinkSessionState,
  type LinkStep,
  loseSocket,
  openLink,
  receiveFrame,
  retryDue,
  sendCommand,
} from "./rules";
import type { OpenSocket, Socket } from "./socket";
import type { LinkState } from "./state";
import { encode } from "./wire";

/**
 * A command other than `Hello` or `Watch` sent while no socket is open and greeted, or, but for
 * an `Attach`, while the link is reported down and the control plane is yet to speak on the
 * socket; one sent once a socket is open before the link was ever reported goes out at once.
 */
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

/** How `LinkSession` carries out each kind of effect. */
type Carriers = {
  readonly [Kind in LinkEffect["kind"]]: (effect: Extract<LinkEffect, { kind: Kind }>) => void;
};

/**
 * The control plane at `controlPlaneUrl`, through the relay's WebSocket at `wsUrl`, reached as
 * `deps` says. It connects once it's first sent something, and reports it connected on the
 * first frame the control plane sends. While the socket is down, or yet to open and be greeted,
 * `send` throws `NotConnected`, but for a `Hello` or a `Watch`, which is kept to be sent on
 * connecting; once it's open, other commands go out on it, the relay holding them until the
 * control plane is reached, but for those other than an `Attach` while the link is reported down
 * and the control plane is yet to speak on the new socket.
 */
export class LinkSession {
  readonly #deps: LinkDeps;
  #rules: LinkSessionState;
  #openOrOpeningSocket: Socket | null = null;
  #retry: Timer | null = null;
  readonly #watchers: ((state: LinkState) => void)[] = [];
  readonly #listeners: ((envelope: EventEnvelope) => void)[] = [];
  readonly #carriers: Carriers = {
    connect: (effect) => this.#connect(effect.url),
    send: (effect) => this.#openOrOpeningSocket?.send(encode(effect.envelope)),
    retry: (effect) => {
      this.#retry = this.#deps.clock.after(effect.delayMs, () => this.#retried());
    },
    cancelRetry: () => this.#cancelRetry(),
    closeSocket: () => this.#closeSocket(),
    report: (effect) => this.#report(effect.state),
    deliver: (effect) => this.#deliver(effect.envelope),
    notConnected: () => {
      throw new NotConnected();
    },
  };

  constructor(wsUrl: string, controlPlaneUrl: string, deps: LinkDeps) {
    this.#deps = deps;
    this.#rules = initialLinkState(wsUrl, controlPlaneUrl, deps.backoff);
  }

  /** How the link stands; `null` until the control plane first speaks or a connection closes. */
  get state(): LinkState | null {
    return this.#rules.reported;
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
   * Send `envelope`; throws `NotConnected` while no socket is open and greeted, unless it holds
   * a `Hello` or a `Watch`, which is sent on connecting, and, but for an `Attach`, which is sent
   * again on reconnecting, while the link is reported down. Otherwise it goes out once a socket
   * is open, the relay holding it, even before the link is first reported connected, and is lost
   * if the relay then closes the socket, which reports the link reconnecting.
   */
  send(envelope: CommandEnvelope): void {
    this.#apply(sendCommand(this.#rules, envelope));
  }

  /** Close the WebSocket and stop reconnecting. */
  close(): void {
    this.#apply(closeLink(this.#rules));
  }

  /** Move to the state `step` gives, then carry out its effects in order. */
  #apply(step: LinkStep): void {
    this.#rules = step.state;
    for (const effect of step.effects) {
      this.#carry(effect);
    }
  }

  /** Carry out `effect`. */
  #carry(effect: LinkEffect): void {
    (this.#carriers[effect.kind] as (effect: LinkEffect) => void)(effect);
  }

  /** Open a new socket to `url`, in place of any before it. */
  #connect(url: string): void {
    const isStillTheLinks = () => socket === this.#openOrOpeningSocket;
    const socket: Socket = this.#deps.openSocket(url, {
      opened: () => isStillTheLinks() && this.#apply(openLink(this.#rules)),
      received: (text) => isStillTheLinks() && this.#apply(receiveFrame(this.#rules, text)),
      closed: (code, reason) => isStillTheLinks() && this.#lost(code, reason),
    });
    this.#openOrOpeningSocket = socket;
  }

  /** Forget the socket that closed with `code` and `reason`, and note how it closed. */
  #lost(code: number, reason: string): void {
    this.#openOrOpeningSocket = null;
    const now = this.#deps.clock.now();
    this.#apply(loseSocket(this.#rules, { code, reason }, now, this.#deps.random()));
  }

  /** Connect again, the wait being over. */
  #retried(): void {
    this.#retry = null;
    this.#apply(retryDue(this.#rules));
  }

  /** Stop any retry still to come. */
  #cancelRetry(): void {
    this.#retry?.cancel();
    this.#retry = null;
  }

  /** Close the socket, if any, and forget it, so nothing more is sent on it nor taken from it. */
  #closeSocket(): void {
    const socket = this.#openOrOpeningSocket;
    this.#openOrOpeningSocket = null;
    socket?.close();
  }

  /** Tell the watchers the link moved to `state`. */
  #report(state: LinkState): void {
    for (const changed of this.#watchers) {
      changed(state);
    }
  }

  /** Pass `envelope` on to the listeners. */
  #deliver(envelope: EventEnvelope): void {
    for (const received of this.#listeners) {
      received(envelope);
    }
  }
}
