import type { UsageChanged, UsageLimit } from "../protocol";
import { type ClockFormat, type ClockParts, readParts } from "./clock";

export const USAGE_TITLE = "Usage";
export const NO_LIMITS_NOTE = "no usage limits reported";

export type UsageColour = "red" | "amber" | "green";

const USAGE_COLOURS: readonly (readonly [number, UsageColour])[] = [
  [90, "red"],
  [75, "amber"],
  [0, "green"],
];

export interface LimitRow {
  readonly label: string;
  readonly used: string;
  readonly resets: string;
  readonly percent: number;
  readonly colour: UsageColour;
  readonly stale: boolean;
}

export interface UsageShown {
  readonly rows: readonly LimitRow[];
  readonly status: string;
}

export function readUsage(report: UsageChanged, now: number, timeZone?: string): UsageShown {
  const stale = (report.status ?? "ok") !== "ok";
  return {
    rows: (report.limits ?? []).map((limit) => buildLimitRow(limit, stale, now, timeZone)),
    status: describeStatus(report, now, timeZone),
  };
}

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

export function pickUsageColour(percent: number): UsageColour {
  return USAGE_COLOURS.find(([least]) => percent >= least)?.[1] ?? "green";
}

type UsageStatus = NonNullable<UsageChanged["status"]>;

const STATUS_LINES: Readonly<
  Record<UsageStatus, (report: UsageChanged, now: number, timeZone?: string) => string>
> = {
  rate_limited: (report, now, timeZone) =>
    describeRateLimited(report.retry_at ?? null, now, timeZone),
  unavailable: (report) => ["usage unavailable", report.detail ?? ""].filter(Boolean).join(": "),
  ok: (report) => ((report.limits ?? []).length > 0 ? "" : NO_LIMITS_NOTE),
};

function describeStatus(report: UsageChanged, now: number, timeZone?: string): string {
  return STATUS_LINES[report.status ?? "ok"](report, now, timeZone);
}

function describeRateLimited(retryAt: string | null, now: number, timeZone?: string): string {
  if (retryAt === null) {
    return "usage: rate limited";
  }
  return `usage: rate limited, retrying ${describeReset(retryAt, now, timeZone)}`;
}

const RESET_FORMAT: ClockFormat = {
  weekday: "short",
  year: "numeric",
  month: "numeric",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
  hourCycle: "h23",
};

function formatDay(parts: ClockParts): string {
  return `${parts.year}-${parts.month}-${parts.day}`;
}

export function describeReset(when: string, now: number, timeZone?: string): string {
  const local = readParts(new Date(when), RESET_FORMAT, timeZone);
  const hours = Number(local.hour);
  const time = `${hours % 12 || 12}:${local.minute}${hours < 12 ? "am" : "pm"}`;
  const today = formatDay(local) === formatDay(readParts(new Date(now), RESET_FORMAT, timeZone));
  return today ? time : `${local.weekday} ${time}`;
}
