/** The browser's clock and timers. */

import { browserClock } from "./clock";

beforeEach(() => {
  vi.useFakeTimers({ now: 5000 });
});

afterEach(() => {
  vi.useRealTimers();
});

test("the browser clock reads the time now", () => {
  expect(browserClock.now()).toBe(5000);
});

test("a call is made after its delay", () => {
  const call = vi.fn();

  browserClock.after(100, call);
  vi.advanceTimersByTime(99);
  expect(call).not.toHaveBeenCalled();
  vi.advanceTimersByTime(1);

  expect(call).toHaveBeenCalledOnce();
});

test("a cancelled call isn't made", () => {
  const call = vi.fn();

  browserClock.after(100, call).cancel();
  vi.advanceTimersByTime(200);

  expect(call).not.toHaveBeenCalled();
});
