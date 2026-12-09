/** The browser's animation frames call back through `requestAnimationFrame`. */

import { browserFrames } from "./frames";

afterEach(() => vi.unstubAllGlobals());

test("a frame asked for calls back with its time, unless cancelled first", () => {
  const calls = new Map<number, (time: number) => void>();
  vi.stubGlobal("requestAnimationFrame", (call: (time: number) => void) => {
    calls.set(calls.size + 1, call);
    return calls.size;
  });
  vi.stubGlobal("cancelAnimationFrame", (id: number) => calls.delete(id));
  const times: number[] = [];

  browserFrames.next((time) => times.push(time));
  browserFrames.next((time) => times.push(-time)).cancel();
  for (const call of calls.values()) {
    call(16);
  }

  expect(times).toEqual([16]);
});
