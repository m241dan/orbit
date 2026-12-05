/** A call to make after a delay, unless cancelled first. */
export interface Timer {
  /** Stop the call being made, if it's still to be. */
  cancel(): void;
}

/** The time, and calls back after a delay. */
export interface Clock {
  /** The time now, as `Date.now()` gives it. */
  now(): number;
  /** Call `call` after `delayMs` milliseconds, unless the timer returned is cancelled first. */
  after(delayMs: number, call: () => void): Timer;
}

/** The browser's clock and timers. */
export const browserClock: Clock = {
  now: () => Date.now(),
  after: (delayMs, call) => {
    const id = setTimeout(call, delayMs);
    return { cancel: () => clearTimeout(id) };
  },
};
