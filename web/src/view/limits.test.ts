/** The usage panel's rules: each runtime's limits, their status, and runtimes of unknown usage. */

import type { AgentEntry, UsageChanged, UsageLimit } from "../protocol";
import {
  describeReset,
  followUsage,
  type LimitRow,
  listRuntimeUsage,
  NO_LIMITS_NOTE,
  pickUsageColour,
  type RuntimeUsage,
  UNKNOWN_USAGE_NOTE,
} from "./limits";

/** Four hours behind UTC, as `orbit.tui`'s panel tests' zone is. */
const ZONE = "Etc/GMT+4";
/** 9:00am on Oct 16 2026 in `ZONE`. */
const NOW = Date.parse("2026-10-16T13:00:00Z");

/** What the panel shows of a report with `limits` and `fields`, alone. */
function shown(limits: UsageLimit[] = [], fields: Partial<UsageChanged> = {}): RuntimeUsage {
  const report: UsageChanged = { type: "usage_changed", limits, ...fields };
  const [usage] = listRuntimeUsage(followUsage({}, report), [], NOW, ZONE);
  return usage as RuntimeUsage;
}

/** The headers of the rows the panel shows of a report with `limits` and `fields`. */
function headers(limits: UsageLimit[], fields: Partial<UsageChanged> = {}): string[] {
  return shown(limits, fields).rows.map((row) => row.header);
}

test("a limit shows its header, percent and when it resets", () => {
  const limit = { label: "Session", percent: 42.4, resets_at: "2026-10-16T19:40:00Z" };
  expect(shown([limit]).rows).toEqual<LimitRow[]>([
    { header: "Session  42%  resets 3:40pm", percent: 42.4, colour: "green", stale: false },
  ]);
});

test("a limit without a reset time leaves it out of the header", () => {
  expect(headers([{ label: "Week", percent: 7 }])).toEqual(["Week  7%"]);
});

test("the Session and Week limits show in order, under their runtime", () => {
  const usage = shown([
    { label: "Session", percent: 0 },
    { label: "Week", percent: 0 },
  ]);
  expect(usage.runtime).toBe("claude");
  expect(usage.rows.map((row) => row.header)).toEqual(["Session  0%", "Week  0%"]);
  expect(usage.status).toBe("");
});

test("a bar fills no less than none and no more than all of it", () => {
  expect(shown([{ label: "Week", percent: 130 }]).rows[0]?.percent).toBe(100);
  expect(shown([{ label: "Week", percent: -5 }]).rows[0]?.percent).toBe(0);
});

test.each([
  [74.9, "green"],
  [75, "yellow"],
  [89.9, "yellow"],
  [90, "red"],
  [-1, "green"],
])("a bar %d%% full is %s", (percent, colour) => {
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
});

test("a runtime's later report replaces its earlier one, and each runtime keeps its own", () => {
  const first = followUsage({}, { type: "usage_changed", limits: [{ label: "Week", percent: 1 }] });
  const later = followUsage(first, {
    type: "usage_changed",
    runtime: "claude",
    limits: [{ label: "Week", percent: 2 }],
  });
  const both = followUsage(later, { type: "usage_changed", runtime: "kiro" });
  const usage = listRuntimeUsage(both, [], NOW, ZONE);
  expect(usage.map((each) => each.runtime)).toEqual(["claude", "kiro"]);
  expect(usage[0]?.rows.map((row) => row.header)).toEqual(["Week  2%"]);
});

test("a runtime whose usage isn't known shows as unknown, once, unless it reports some", () => {
  const agents: AgentEntry[] = [
    { name: "kiro-coder", runtime: "kiro", usage_known: false },
    { name: "kiro-reviewer", runtime: "kiro", usage_known: false },
    { name: "odd", usage_known: false },
    { name: "planner", usage_known: true },
  ] as AgentEntry[];
  const usage = listRuntimeUsage({}, agents, NOW, ZONE);
  expect(usage).toEqual<RuntimeUsage[]>([
    { runtime: "kiro", rows: [], status: UNKNOWN_USAGE_NOTE },
    { runtime: "claude", rows: [], status: UNKNOWN_USAGE_NOTE },
  ]);
  const reported = followUsage({}, { type: "usage_changed", runtime: "kiro" });
  expect(listRuntimeUsage(reported, agents, NOW, ZONE).map((each) => each.status)).toEqual([
    NO_LIMITS_NOTE,
    UNKNOWN_USAGE_NOTE,
  ]);
});

test("nothing shows before any usage is reported or known to be unknown", () => {
  expect(listRuntimeUsage({}, [], NOW, ZONE)).toEqual([]);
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
