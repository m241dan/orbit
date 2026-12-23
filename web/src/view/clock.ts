export type ClockFormat = Omit<Intl.DateTimeFormatOptions, "timeZone">;

export type ClockParts = Readonly<Record<string, string>>;

const FORMATS = new Map<string, Intl.DateTimeFormat>();

const TIME_FORMAT: ClockFormat = {
  year: "numeric",
  month: "short",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
};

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

export function readParts(when: Date, format: ClockFormat, timeZone?: string): ClockParts {
  const parts = findFormat(format, timeZone).formatToParts(when);
  return Object.fromEntries(parts.map((part) => [part.type, part.value]));
}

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

/** Where a change of clocks skips `wall`, the time it reads once the clock has jumped past it. */
export function findUtc(wall: number, timeZone?: string): number {
  const guess = wall - findOffset(wall - findOffset(wall, timeZone), timeZone);
  return guess + findOffset(guess, timeZone) === wall
    ? guess
    : Math.max(
        wall - findOffset(wall - DAY_MS, timeZone),
        wall - findOffset(wall + DAY_MS, timeZone),
      );
}

function readTime(when: string, timeZone?: string): ClockParts {
  return readParts(new Date(when), TIME_FORMAT, timeZone);
}

export function localTime(when: string, timeZone?: string): string {
  const parts = readTime(when, timeZone);
  return `${parts.month} ${parts.day} ${parts.hour}:${parts.minute}`;
}

export function clockTime(when: string, timeZone?: string): string {
  const parts = readTime(when, timeZone);
  return `${parts.hour}:${parts.minute}`;
}

export function wordDate(when: number, now: number, timeZone?: string): string {
  const parts = readTime(new Date(when).toISOString(), timeZone);
  const thisYear = readTime(new Date(now).toISOString(), timeZone).year === parts.year;
  return thisYear ? `${parts.month} ${parts.day}` : `${parts.month} ${parts.day}, ${parts.year}`;
}
