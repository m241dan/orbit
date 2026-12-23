export interface Timer {
  cancel(): void;
}

export interface Clock {
  now(): number;
  after(delayMs: number, call: () => void): Timer;
}

export const browserClock: Clock = {
  now: () => Date.now(),
  after: (delayMs, call) => {
    const id = setTimeout(call, delayMs);
    return { cancel: () => clearTimeout(id) };
  },
};
