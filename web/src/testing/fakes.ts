/** Hand-written fakes of the link's ports, driven by hand in tests. */

import type { Clock, Timer } from "../link/clock";
import type { Media } from "../link/media";
import type { Preferences } from "../link/preferences";
import type { LinkDeps } from "../link/session";
import type { Socket, SocketHandlers } from "../link/socket";
import type { CommandEnvelope, EventEnvelope } from "../protocol";

/** A socket that records what's sent on it, opened, fed and closed by the test. */
export class FakeSocket implements Socket {
  readonly sent: string[] = [];
  closed = false;

  constructor(
    readonly url: string,
    readonly handlers: SocketHandlers,
  ) {}

  send(text: string): void {
    this.sent.push(text);
  }

  close(): void {
    this.closed = true;
  }

  /** The commands sent on it. */
  commands(): CommandEnvelope[] {
    return this.sent.map((text) => JSON.parse(text) as CommandEnvelope);
  }

  /** Open it. */
  open(): void {
    this.handlers.opened();
  }

  /** Have it receive `envelope`, or the text frame it is if it's text. */
  receive(envelope: EventEnvelope | object | string): void {
    this.handlers.received(typeof envelope === "string" ? envelope : JSON.stringify(envelope));
  }

  /** Have it close with `code` and `reason`. */
  closeWith(code: number, reason = ""): void {
    this.handlers.closed(code, reason);
  }
}

/** Opens fake sockets, keeping each. */
export class FakeSockets {
  readonly opened: FakeSocket[] = [];

  readonly open = (url: string, handlers: SocketHandlers): FakeSocket => {
    const socket = new FakeSocket(url, handlers);
    this.opened.push(socket);
    return socket;
  };

  /** The socket opened last. */
  get last(): FakeSocket {
    const socket = this.opened.at(-1);
    if (socket === undefined) {
      throw new Error("No socket was opened.");
    }
    return socket;
  }
}

interface PendingCall {
  readonly at: number;
  readonly delayMs: number;
  readonly call: () => void;
  cancelled: boolean;
}

/** A clock that moves only when the test advances it, making the calls then due. */
export class FakeClock implements Clock {
  time = 1_000_000;
  readonly calls: PendingCall[] = [];

  now(): number {
    return this.time;
  }

  after(delayMs: number, call: () => void): Timer {
    const pending: PendingCall = { at: this.time + delayMs, delayMs, call, cancelled: false };
    this.calls.push(pending);
    return { cancel: () => (pending.cancelled = true) };
  }

  /** The delays of the calls yet to be made, in the order they were asked for. */
  pendingDelays(): number[] {
    return this.waiting().map((pending) => pending.delayMs);
  }

  /** Move on `ms` milliseconds, making each call that falls due, soonest first. */
  advance(ms: number): void {
    this.time += ms;
    const due = this.waiting()
      .filter((pending) => pending.at <= this.time)
      .sort((one, other) => one.at - other.at);
    for (const pending of due) {
      pending.cancelled = true;
      pending.call();
    }
  }

  /** Make the call asked for last, whenever it's due. */
  runNext(): void {
    const pending = this.waiting().at(-1);
    if (pending === undefined) {
      throw new Error("No call is waiting.");
    }
    this.advance(Math.max(0, pending.at - this.time));
  }

  private waiting(): PendingCall[] {
    return this.calls.filter((pending) => !pending.cancelled);
  }
}

/** Fake sockets, a fake clock and a fixed chance, as a link's deps. */
export function fakeDeps(chance = 0): {
  sockets: FakeSockets;
  clock: FakeClock;
  deps: LinkDeps;
} {
  const sockets = new FakeSockets();
  const clock = new FakeClock();
  return { sockets, clock, deps: { openSocket: sockets.open, clock, random: () => chance } };
}

/** An event envelope at `seq` holding `payload`, for `workspace` if given. */
export function event(
  seq: number,
  payload: Record<string, unknown>,
  workspace: string | null = null,
): object {
  return { seq, payload, workspace };
}

/** Preferences kept in a map the test reads and fills. */
export class FakePreferences implements Preferences {
  readonly kept = new Map<string, string>();

  constructor(kept: Record<string, string> = {}) {
    for (const [key, value] of Object.entries(kept)) {
      this.kept.set(key, value);
    }
  }

  read(key: string): string | null {
    return this.kept.get(key) ?? null;
  }

  write(key: string, value: string): void {
    this.kept.set(key, value);
  }
}

/** Media queries that match as the test sets them, telling their watchers of each change. */
export class FakeMedia implements Media {
  readonly matching = new Map<string, boolean>();
  readonly watchers = new Map<string, Set<(matches: boolean) => void>>();

  constructor(matching: Record<string, boolean> = {}) {
    for (const [query, matches] of Object.entries(matching)) {
      this.matching.set(query, matches);
    }
  }

  matches(query: string): boolean {
    return this.matching.get(query) ?? false;
  }

  watch(query: string, heard: (matches: boolean) => void): () => void {
    const watchers = this.watchers.get(query) ?? new Set();
    this.watchers.set(query, watchers);
    watchers.add(heard);
    heard(this.matches(query));
    return () => watchers.delete(heard);
  }

  /** Have `query` match as `matches` says, telling each watcher. */
  set(query: string, matches: boolean): void {
    this.matching.set(query, matches);
    for (const heard of this.watchers.get(query) ?? []) {
      heard(matches);
    }
  }
}
