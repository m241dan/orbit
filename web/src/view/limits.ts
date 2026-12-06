/**
 * The usage panel's rules, ported from `orbit.tui.view.panels`' usage panel: each runtime's
 * subscription limits, how much of each is used and when it resets, why the numbers may be old,
 * and the runtimes whose usage isn't known.
 */

import type { AgentEntry, UsageChanged, UsageLimit } from "../protocol";
import { DEFAULT_RUNTIME } from "./sessions";

export const USAGE_TITLE = "Usage";
/** What the usage panel says before any usage was fetched. */
export const NOT_FETCHED_NOTE = "usage not fetched yet";
/** What the usage panel says of a runtime whose usage isn't known. */
export const UNKNOWN_USAGE_NOTE = "usage unknown";
/** What the usage panel says when a fetch reported no limits. */
export const NO_LIMITS_NOTE = "no usage limits reported";

/** A limit bar's colour, by how much of the limit is used. */
export type UsageColour = "red" | "yellow" | "green";

/** Bar colours by the least percent they start at, most urgent first. */
const USAGE_COLOURS: readonly (readonly [number, UsageColour])[] = [
  [90, "red"],
  [75, "yellow"],
  [0, "green"],
];

/**
 * A limit's row: its `header`, `Session  42%  resets 3:40pm`, the `percent` its bar fills, the
 * bar's `colour`, and whether its numbers are `stale`, the last good ones, dimmed.
 */
export interface LimitRow {
  readonly header: string;
  readonly percent: number;
  readonly colour: UsageColour;
  readonly stale: boolean;
}

/**
 * What the usage panel shows of a `runtime`: its limits' `rows`, and the `status` line saying
 * why the numbers are old, that there are none, or that its usage is unknown; empty for none.
 */
export interface RuntimeUsage {
  readonly runtime: string;
  readonly rows: readonly LimitRow[];
  readonly status: string;
}

/** The latest usage reported of each runtime, by runtime. */
export type UsageReports = Readonly<Record<string, UsageChanged>>;

/** `reports` with `report` in place of the one of its runtime. */
export function followUsage(reports: UsageReports, report: UsageChanged): UsageReports {
  return { ...reports, [report.runtime ?? DEFAULT_RUNTIME]: report };
}

/**
 * What the usage panel shows, at `now` in `timeZone` (the local one by default): each runtime
 * `reports` has, in the order first reported, then each runtime of `agents` whose usage isn't
 * known and that reports nothing, as unknown. Empty until there's something to show.
 */
export function listRuntimeUsage(
  reports: UsageReports,
  agents: readonly AgentEntry[],
  now: number,
  timeZone?: string,
): RuntimeUsage[] {
  const reported = Object.values(reports).map((report) => readRuntimeUsage(report, now, timeZone));
  const unknown = findUnknownRuntimes(agents)
    .filter((runtime) => reports[runtime] === undefined)
    .map((runtime) => ({ runtime, rows: [], status: UNKNOWN_USAGE_NOTE }));
  return [...reported, ...unknown];
}

/** The runtimes, each once, of the `agents` whose usage isn't known. */
function findUnknownRuntimes(agents: readonly AgentEntry[]): string[] {
  const runtimes = agents
    .filter((agent) => agent.usage_known === false)
    .map((agent) => agent.runtime ?? DEFAULT_RUNTIME);
  return [...new Set(runtimes)];
}

/** What the panel shows of `report`'s runtime at `now` in `timeZone`. */
function readRuntimeUsage(report: UsageChanged, now: number, timeZone?: string): RuntimeUsage {
  const stale = (report.status ?? "ok") !== "ok";
  return {
    runtime: report.runtime ?? DEFAULT_RUNTIME,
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
  const resets = limit.resets_at ? `  resets ${describeReset(limit.resets_at, now, timeZone)}` : "";
  return {
    header: `${limit.label}  ${limit.percent.toFixed(0)}%${resets}`,
    percent: Math.max(0, Math.min(limit.percent, 100)),
    colour: pickUsageColour(limit.percent),
    stale,
  };
}

/** The colour of a bar `percent` full: red from 90, yellow from 75, else green. */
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
