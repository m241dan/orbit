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
 * Thrown by `send` for a command other than `Hello` or `Watch` while no socket is open, or, but
 * for an `Attach`, while the link is reported down and the control plane is yet to speak.
 */
export class NotConnected extends Error {
  override readonly name = "NotConnected";

  constructor() {
    super("Not connected");
  }
}

export interface LinkDeps {
  readonly openSocket: OpenSocket;
  readonly clock: Clock;
  readonly random: () => number;
  readonly backoff?: Backoff;
}

type Carriers = {
  readonly [Kind in LinkEffect["kind"]]: (effect: Extract<LinkEffect, { kind: Kind }>) => void;
};

/**
 * Connects once it's first sent something, and reports it connected on the first frame the
 * control plane sends.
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

  get state(): LinkState | null {
    return this.#rules.reported;
  }

  watch(changed: (state: LinkState) => void): void {
    this.#watchers.push(changed);
  }

  listen(received: (envelope: EventEnvelope) => void): void {
    this.#listeners.push(received);
  }

  /**
   * Throws `NotConnected` as that error says; a `Hello` or `Watch` is kept to send on connecting.
   * A command sent on an open socket is lost if the relay then closes it.
   */
  send(envelope: CommandEnvelope): void {
    this.#apply(sendCommand(this.#rules, envelope));
  }

  close(): void {
    this.#apply(closeLink(this.#rules));
  }

  #apply(step: LinkStep): void {
    this.#rules = step.state;
    for (const effect of step.effects) {
      this.#carry(effect);
    }
  }

  #carry(effect: LinkEffect): void {
    (this.#carriers[effect.kind] as (effect: LinkEffect) => void)(effect);
  }

  #connect(url: string): void {
    const isStillTheLinks = () => socket === this.#openOrOpeningSocket;
    const socket: Socket = this.#deps.openSocket(url, {
      opened: () => isStillTheLinks() && this.#apply(openLink(this.#rules)),
      received: (text) => isStillTheLinks() && this.#apply(receiveFrame(this.#rules, text)),
      closed: (code, reason) => isStillTheLinks() && this.#lost(code, reason),
    });
    this.#openOrOpeningSocket = socket;
  }

  #lost(code: number, reason: string): void {
    this.#openOrOpeningSocket = null;
    const now = this.#deps.clock.now();
    this.#apply(loseSocket(this.#rules, { code, reason }, now, this.#deps.random()));
  }

  #retried(): void {
    this.#retry = null;
    this.#apply(retryDue(this.#rules));
  }

  #cancelRetry(): void {
    this.#retry?.cancel();
    this.#retry = null;
  }

  #closeSocket(): void {
    const socket = this.#openOrOpeningSocket;
    this.#openOrOpeningSocket = null;
    socket?.close();
  }

  #report(state: LinkState): void {
    for (const changed of this.#watchers) {
      changed(state);
    }
  }

  #deliver(envelope: EventEnvelope): void {
    for (const received of this.#listeners) {
      received(envelope);
    }
  }
}
