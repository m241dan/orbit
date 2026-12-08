/**
 * The usage panel's rules, ported from `orbit.tui.view.panels`' usage panel: the subscription
 * limits the latest report gave, how much of each is used and when it resets, and why the numbers
 * may be old.
 */

import type { UsageChanged, UsageLimit } from "../protocol";

export const USAGE_TITLE = "Usage";
/** What the usage panel says when a fetch reported no limits. */
export const NO_LIMITS_NOTE = "no usage limits reported";

/** A limit meter's colour, by how much of the limit is used. */
export type UsageColour = "red" | "amber" | "green";

/** Meter colours by the least percent they start at, most urgent first. */
const USAGE_COLOURS: readonly (readonly [number, UsageColour])[] = [
  [90, "red"],
  [75, "amber"],
  [0, "green"],
];

/**
 * A limit's row: its `label` (`Session`), how much of it is `used` (`42%`), when it `resets`
 * (`resets 3:40pm`, empty when not known), the `percent` its meter fills, the meter's `colour`,
 * and whether its numbers are `stale`, the last good ones, dimmed.
 */
export interface LimitRow {
  readonly label: string;
  readonly used: string;
  readonly resets: string;
  readonly percent: number;
  readonly colour: UsageColour;
  readonly stale: boolean;
}

/**
 * What the usage panel shows of a report: its limits' `rows`, and the `status` line saying why
 * the numbers are old or that there are none; empty for none.
 */
export interface UsageShown {
  readonly rows: readonly LimitRow[];
  readonly status: string;
}

/**
 * What the usage panel shows of `report`, the latest usage reported, at `now` in `timeZone` (the
 * local one by default), as `orbit.tui.view.panels.usage_lines` lays it out.
 */
export function readUsage(report: UsageChanged, now: number, timeZone?: string): UsageShown {
  const stale = (report.status ?? "ok") !== "ok";
  return {
    rows: (report.limits ?? []).map((limit) => buildLimitRow(limit, stale, now, timeZone)),
    status: describeStatus(report, now, timeZone),
  };
}

/** `limit`'s row, `stale` or not, its reset time as it reads at `now` in `timeZone`. */
function buildLimitRow(
  limit: UsageLimit,
  stale: boolean,
  now: number,
  timeZone?: string,
): LimitRow {
  return {
    label: limit.label,
    used: `${limit.percent.toFixed(0)}%`,
    resets: limit.resets_at ? `resets ${describeReset(limit.resets_at, now, timeZone)}` : "",
    percent: Math.max(0, Math.min(limit.percent, 100)),
    colour: pickUsageColour(limit.percent),
    stale,
  };
}

/** The colour of a meter `percent` full: red from 90, amber from 75, else green. */
export function pickUsageColour(percent: number): UsageColour {
  return USAGE_COLOURS.find(([least]) => percent >= least)?.[1] ?? "green";
}

/** Where a fetch of a runtime's usage stands, fine when its `UsageChanged` says nothing. */
type UsageStatus = NonNullable<UsageChanged["status"]>;

/** The line on a report's status, at a time in a zone, by status; empty for none to say. */
const STATUS_LINES: Readonly<
  Record<UsageStatus, (report: UsageChanged, now: number, timeZone?: string) => string>
> = {
  rate_limited: (report, now, timeZone) =>
    describeRateLimited(report.retry_at ?? null, now, timeZone),
  unavailable: (report) => ["usage unavailable", report.detail ?? ""].filter(Boolean).join(": "),
  ok: (report) => ((report.limits ?? []).length > 0 ? "" : NO_LIMITS_NOTE),
};

/** The line on `report`'s status, at `now` in `timeZone`, if there's one to say; else empty. */
function describeStatus(report: UsageChanged, now: number, timeZone?: string): string {
  return STATUS_LINES[report.status ?? "ok"](report, now, timeZone);
}

/** That a fetch was rate limited, and when it's tried again, `retryAt`, if known. */
function describeRateLimited(retryAt: string | null, now: number, timeZone?: string): string {
  if (retryAt === null) {
    return "usage: rate limited";
  }
  return `usage: rate limited, retrying ${describeReset(retryAt, now, timeZone)}`;
}

/** The formatters `splitDate` built, by time zone (`undefined` for the local one), to reuse. */
const DATE_FORMATS = new Map<string | undefined, Intl.DateTimeFormat>();

/** The formatter of the date, weekday, hour and minute in `timeZone`, built once per zone. */
function findDateFormat(timeZone: string | undefined): Intl.DateTimeFormat {
  const cached = DATE_FORMATS.get(timeZone);
  if (cached !== undefined) {
    return cached;
  }
  const format = new Intl.DateTimeFormat("en-US", {
    weekday: "short",
    year: "numeric",
    month: "numeric",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    hourCycle: "h23",
    ...(timeZone === undefined ? {} : { timeZone }),
  });
  DATE_FORMATS.set(timeZone, format);
  return format;
}

/** The parts of the time `when` in `timeZone`, the local one by default, by type. */
function splitDate(when: Date, timeZone?: string): Readonly<Record<string, string>> {
  const parts = findDateFormat(timeZone).formatToParts(when);
  return Object.fromEntries(parts.map((part) => [part.type, part.value]));
}

/** The day of `parts`, to tell days apart. */
function formatDay(parts: Readonly<Record<string, string>>): string {
  return `${parts.year}-${parts.month}-${parts.day}`;
}

/**
 * `when` in `timeZone`, the local one by default: the time, like `3:40pm`, on the same day as
 * `now`, or on another day with the weekday, like `Mon 9:00am`.
 */
export function describeReset(when: string, now: number, timeZone?: string): string {
  const local = splitDate(new Date(when), timeZone);
  const hours = Number(local.hour);
  const time = `${hours % 12 || 12}:${local.minute}${hours < 12 ? "am" : "pm"}`;
  const today = formatDay(local) === formatDay(splitDate(new Date(now), timeZone));
  return today ? time : `${local.weekday} ${time}`;
}
