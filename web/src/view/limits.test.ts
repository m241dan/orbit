/** The usage panel's rules: the latest report's limits and their status. */

import type { UsageChanged, UsageLimit } from "../protocol";
import {
  describeReset,
  type LimitRow,
  NO_LIMITS_NOTE,
  pickUsageColour,
  readUsage,
  type UsageShown,
} from "./limits";

/** Four hours behind UTC, as `orbit.tui`'s panel tests' zone is. */
const ZONE = "Etc/GMT+4";
/** 9:00am on Oct 16 2026 in `ZONE`. */
const NOW = Date.parse("2026-10-16T13:00:00Z");

/** What the panel shows of a report with `limits` and `fields`, alone. */
function shown(limits: UsageLimit[] = [], fields: Partial<UsageChanged> = {}): UsageShown {
  return readUsage({ type: "usage_changed", limits, ...fields }, NOW, ZONE);
}

/** The label, use and reset time of each row the panel shows of a report with `limits` and `fields`. */
function headers(limits: UsageLimit[], fields: Partial<UsageChanged> = {}): string[][] {
  return shown(limits, fields).rows.map((row) => [row.label, row.used, row.resets]);
}

test("a limit shows its label, percent and when it resets", () => {
  const limit = { label: "Session", percent: 42.4, resets_at: "2026-10-16T19:40:00Z" };
  expect(shown([limit]).rows).toEqual<LimitRow[]>([
    {
      label: "Session",
      used: "42%",
      resets: "resets 3:40pm",
      percent: 42.4,
      colour: "green",
      stale: false,
    },
  ]);
});

test("a limit without a reset time says nothing of it", () => {
  expect(headers([{ label: "Week", percent: 7 }])).toEqual([["Week", "7%", ""]]);
});

test("the Session and Week limits show in order, whatever runtime reported them", () => {
  const usage = shown(
    [
      { label: "Session", percent: 0 },
      { label: "Week", percent: 0 },
    ],
    { runtime: "kiro" },
  );
  expect(usage.rows.map((row) => row.label)).toEqual(["Session", "Week"]);
  expect(usage.status).toBe("");
});

test("a bar fills no less than none and no more than all of it", () => {
  expect(shown([{ label: "Week", percent: 130 }]).rows[0]?.percent).toBe(100);
  expect(shown([{ label: "Week", percent: -5 }]).rows[0]?.percent).toBe(0);
});

test.each([
  [74.9, "green"],
  [75, "amber"],
  [89.9, "amber"],
  [90, "red"],
  [-1, "green"],
])("a meter %d%% full is %s", (percent, colour) => {
  expect(pickUsageColour(percent)).toBe(colour);
});

test("limits are stale and say why unless the fetch was fine", () => {
  const limit = { label: "Week", percent: 95 };
  const unavailable = shown([limit], { status: "unavailable", detail: "offline" });
  expect(unavailable.rows[0]?.stale).toBe(true);
  expect(unavailable.status).toBe("usage unavailable: offline");
  expect(shown([], { status: "unavailable" }).status).toBe("usage unavailable");
});

test("rate-limited usage says when it's retried, if it's known", () => {
  const retry = { status: "rate_limited", retry_at: "2026-10-16T17:05:00Z" } as const;
  expect(shown([], retry).status).toBe("usage: rate limited, retrying 1:05pm");
  expect(shown([], { status: "rate_limited" }).status).toBe("usage: rate limited");
});

test("a fetch with no limits says so", () => {
  expect(shown().status).toBe(NO_LIMITS_NOTE);
  expect(readUsage({ type: "usage_changed" }, NOW, ZONE)).toEqual({
    rows: [],
    status: NO_LIMITS_NOTE,
  });
});

test("a reset on the same day is the time", () => {
  expect(describeReset("2026-10-16T04:05:00Z", NOW, ZONE)).toBe("12:05am");
  expect(describeReset("2026-10-16T16:00:00Z", NOW, ZONE)).toBe("12:00pm");
  expect(describeReset("2026-10-17T03:59:00Z", NOW, ZONE)).toBe("11:59pm");
});

test("a reset on another day names the day", () => {
  expect(describeReset("2026-10-19T13:00:00Z", NOW, ZONE)).toBe("Mon 9:00am");
  // Midnight UTC on the 17th is still the 16th in the zone.
  expect(describeReset("2026-10-17T00:00:00Z", NOW, ZONE)).toBe("8:00pm");
});

test("a reset reads in the local zone by default", () => {
  expect(describeReset(new Date(NOW).toISOString(), NOW)).toMatch(/^\d{1,2}:\d\d[ap]m$/);
});
