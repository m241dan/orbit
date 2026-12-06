/** The wait before each attempt to reconnect. */

import { computeDelay } from "./backoff";

test("the wait doubles from half a second up to ten with no jitter", () => {
  const delays = [0, 1, 2, 3, 4, 5, 6].map((failures) => computeDelay(failures, 0));

  expect(delays).toEqual([500, 1000, 2000, 4000, 8000, 10_000, 10_000]);
});

test("the wait is halved at the most jitter", () => {
  expect([0, 6].map((failures) => computeDelay(failures, 1))).toEqual([250, 5000]);
});

test("hours of failures still wait ten seconds", () => {
  expect(computeDelay(100_000, 0)).toBe(10_000);
});

test("a backoff given is followed", () => {
  expect(computeDelay(2, 0.5, { firstMs: 100, mostMs: 1000, jitter: 0.2 })).toBe(360);
});
