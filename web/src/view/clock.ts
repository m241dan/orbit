/**
 * The web's clock: date and time formatters built once per time zone and format, the parts of a
 * time they read, how far a zone's clock runs from UTC, and the time words the views share.
 */

/** A formatter's options, but its time zone, which each caller passes on its own. */
export type ClockFormat = Omit<Intl.DateTimeFormatOptions, "timeZone">;

/** The parts of a time, by type, such as `hour` and `minute`. */
export type ClockParts = Readonly<Record<string, string>>;

/** The formatters `findFormat` built, by time zone and format, to reuse. */
const FORMATS = new Map<string, Intl.DateTimeFormat>();

/** The year, month, day, hour and minute, as the session words read them. */
const TIME_FORMAT: ClockFormat = {
  year: "numeric",
  month: "short",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
};

/** The numeric date and time of day to the second, as the zone's offset reads it. */
const OFFSET_FORMAT: ClockFormat = {
  year: "numeric",
  month: "numeric",
  day: "numeric",
  hour: "numeric",
  minute: "numeric",
  second: "numeric",
  hourCycle: "h23",
};

const DAY_MS = 24 * 60 * 60_000;

/**
 * The formatter of `format` in `timeZone`, the local one by default, built once per zone and
 * format.
 */
export function findFormat(format: ClockFormat, timeZone?: string): Intl.DateTimeFormat {
  const key = JSON.stringify([timeZone ?? null, format]);
  const cached = FORMATS.get(key);
  if (cached !== undefined) {
    return cached;
  }
  const built = new Intl.DateTimeFormat("en-US", {
    ...format,
    ...(timeZone === undefined ? {} : { timeZone }),
  });
  FORMATS.set(key, built);
  return built;
}

/** The parts of the time `when` by `format` in `timeZone`, the local one by default, by type. */
export function readParts(when: Date, format: ClockFormat, timeZone?: string): ClockParts {
  const parts = findFormat(format, timeZone).formatToParts(when);
  return Object.fromEntries(parts.map((part) => [part.type, part.value]));
}

/** How far `timeZone`'s clock, the local one by default, runs ahead of UTC at `at`, in milliseconds. */
export function findOffset(at: number, timeZone?: string): number {
  const parts = readParts(new Date(at), OFFSET_FORMAT, timeZone);
  const wall = Date.UTC(
    Number(parts.year),
    Number(parts.month) - 1,
    Number(parts.day),
    Number(parts.hour),
    Number(parts.minute),
    Number(parts.second),
  );
  return wall - (at - (((at % 1000) + 1000) % 1000));
}

/**
 * The time `wall` reads on `timeZone`'s clock, the local one by default, as milliseconds since
 * the epoch; where a change of clocks skips `wall`, the time it reads once the clock has jumped
 * past it.
 */
export function findUtc(wall: number, timeZone?: string): number {
  const guess = wall - findOffset(wall - findOffset(wall, timeZone), timeZone);
  return guess + findOffset(guess, timeZone) === wall
    ? guess
    : Math.max(
        wall - findOffset(wall - DAY_MS, timeZone),
        wall - findOffset(wall + DAY_MS, timeZone),
      );
}

/** The parts of the time `when` in `timeZone`, the local one by default, as the words read them. */
function readTime(when: string, timeZone?: string): ClockParts {
  return readParts(new Date(when), TIME_FORMAT, timeZone);
}

/** `when` in `timeZone`, the local one by default, such as `Oct 16 18:02`. */
export function localTime(when: string, timeZone?: string): string {
  const parts = readTime(when, timeZone);
  return `${parts.month} ${parts.day} ${parts.hour}:${parts.minute}`;
}

/** The time of day of `when` in `timeZone`, the local one by default, such as `18:02`. */
export function clockTime(when: string, timeZone?: string): string {
  const parts = readTime(when, timeZone);
  return `${parts.hour}:${parts.minute}`;
}

/**
 * The date `when` in `timeZone`, the local one by default, `Nov 28`, with its year when it isn't
 * `now`'s: `Nov 28, 2025`.
 */
export function wordDate(when: number, now: number, timeZone?: string): string {
  const parts = readTime(new Date(when).toISOString(), timeZone);
  const thisYear = readTime(new Date(now).toISOString(), timeZone).year === parts.year;
  return thisYear ? `${parts.month} ${parts.day}` : `${parts.month} ${parts.day}, ${parts.year}`;
}
