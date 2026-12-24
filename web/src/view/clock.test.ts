import { expect, test, vi } from "vitest";
import { clockTime, findOffset, findUtc, localTime, readParts, wordDate } from "./clock";

const NEW_YORK = "America/New_York";
const HOUR_MS = 60 * 60_000;
const DAY_FORMAT = { year: "numeric", month: "numeric", day: "numeric" } as const;

test("the formatter of a zone and format is built once and reused", () => {
  const built = vi.spyOn(Intl, "DateTimeFormat");
  const when = new Date("2026-10-16T03:02:00Z");
  readParts(when, { ...DAY_FORMAT }, "Asia/Kolkata");
  readParts(when, { ...DAY_FORMAT }, "Asia/Kolkata");
  expect(built).toHaveBeenCalledTimes(1);
  readParts(when, DAY_FORMAT, "Asia/Dhaka");
  readParts(when, { ...DAY_FORMAT, hour: "numeric" }, "Asia/Kolkata");
  expect(built).toHaveBeenCalledTimes(3);
  built.mockRestore();
});

test("a time's parts are read in the local zone by default", () => {
  const local = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const when = new Date("2026-10-16T03:02:00Z");
  const format = { ...DAY_FORMAT, hour: "numeric", hourCycle: "h23" } as const;
  expect(readParts(when, format)).toEqual(readParts(when, format, local));
});

test("a time's parts are read by type in the zone given", () => {
  const parts = readParts(new Date("2026-10-16T03:02:00Z"), DAY_FORMAT, NEW_YORK);
  expect([parts.year, parts.month, parts.day]).toEqual(["2026", "10", "15"]);
});

test.each([
  ["before clocks spring forward", "2026-03-08T06:59:00Z", -5],
  ["after clocks spring forward", "2026-03-08T07:00:00Z", -4],
  ["before clocks fall back", "2026-11-01T05:59:00Z", -4],
  ["after clocks fall back", "2026-11-01T07:00:00Z", -5],
])(
  "the offset %s is the zone's then, and its wall time reads back as the same time",
  (_, when, hours) => {
    const at = Date.parse(when);
    const offset = findOffset(at, NEW_YORK);
    expect(offset).toBe(hours * HOUR_MS);
    expect(findUtc(at + offset, NEW_YORK)).toBe(at);
  },
);

test("a wall time the clocks skip reads as the time once they've jumped past it", () => {
  const skipped = Date.UTC(2026, 2, 8, 2, 30);
  expect(new Date(findUtc(skipped, NEW_YORK)).toISOString()).toBe("2026-03-08T07:30:00.000Z");
});

test("a wall time the clocks repeat reads as its first time", () => {
  const repeated = Date.UTC(2026, 10, 1, 1, 30);
  expect(new Date(findUtc(repeated, NEW_YORK)).toISOString()).toBe("2026-11-01T05:30:00.000Z");
});

test("UTC runs no offset", () => {
  const at = Date.parse("2026-03-08T07:00:00.250Z");
  expect(findOffset(at, "UTC")).toBe(0);
  expect(findUtc(Date.UTC(2026, 2, 8, 7), "UTC")).toBe(Date.UTC(2026, 2, 8, 7));
});

test("the time words read the zone's clock", () => {
  const when = "2026-10-16T18:02:00Z";
  expect(localTime(when, "UTC")).toBe("Oct 16 18:02");
  expect(clockTime(when, NEW_YORK)).toBe("14:02");
});

test.each([
  ["this year's date leaves out the year", Date.UTC(2026, 10, 28, 12), "Nov 28"],
  ["another year's date gives the year", Date.UTC(2025, 10, 28, 12), "Nov 28, 2025"],
])("%s", (_, when, words) => {
  expect(wordDate(when, Date.UTC(2026, 11, 9, 12), "UTC")).toBe(words);
});
