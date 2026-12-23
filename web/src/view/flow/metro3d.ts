import { cutText } from "../wording";
import { findAcrossPhase, sampleCircle, VIEW_ANGLES } from "./framing";
import { TUNNEL_LABEL_CHARS } from "./labels";
import { METRO_STATIONS, type Metro, type MetroLine, type MetroStation } from "./metro";
import type { Point3 } from "./space3d";
import { laySummary, type Summary3d } from "./summary3d";
import { listAxisTicks } from "./trace";
import { LIVE_WINDOW } from "./window";
import { wordFlowItem } from "./words";

/** In scene units, from the axis's start to now. */
export const TUNNEL_LENGTH = 28;

export const MIN_SPAN = 1.2;

const REVIEW_SPAN = 2;

/**
 * Every stop, and so every branch point, sits before now: at most this far short of it, or half the
 * room left.
 */
export const NOW_SLIVER = 0.05;

/** Wide enough that Metro's 30 work lanes sit at least `TUNNEL_LANE_GAP` apart across the trunk. */
export const TUNNEL_INNER_RADIUS = 3;
export const TUNNEL_OUTER_RADIUS = 4.6;

/** The diameter of the scene's work tubes, 0.14, and a margin of 0.04. */
export const TUNNEL_LANE_GAP = 0.18;

export const TICK_RADIUS = 6;

export const TICK_LABEL_RISE = 0.3;

const NOW_LABEL_RISE = 0.9;

const LABEL_RISE = 0.45;

const SUMMARY_DROP = TUNNEL_OUTER_RADIUS + 0.8;

/**
 * A lane at angle `a` lies across the trunk, as the camera first sees it, by its radius times
 * `cos(a + LANE_PHASE)`.
 */
const LANE_PHASE = findAcrossPhase(VIEW_ANGLES.metro);

export type Metro3dPathKind = "work" | "fix" | "review";

export interface Metro3dPath {
  readonly id: string;
  readonly kind: Metro3dPathKind;
  readonly points: readonly Point3[];
  readonly token: string;
}

export type Metro3dMarkerKind = "node" | "head" | "failed" | "held";

export interface Metro3dMarker {
  readonly id: string;
  readonly kind: Metro3dMarkerKind;
  readonly at: Point3;
  readonly token: string;
}

export type Metro3dTone = "plain" | "error" | "warning";

export interface Metro3dLabel {
  readonly id: string;
  readonly text: string;
  readonly title: string;
  readonly at: Point3;
  readonly tone: Metro3dTone;
}

export interface Metro3dStation {
  readonly id: string;
  readonly station: MetroStation;
  readonly at: Point3;
  readonly token: string;
}

export interface Metro3dTick {
  readonly label: string;
  readonly at: Point3;
}

export interface Metro3dNow {
  readonly at: Point3;
  readonly size: number;
  readonly label: Point3;
}

export interface Metro3d {
  readonly trunk: { readonly from: Point3; readonly to: Point3 };
  readonly paths: readonly Metro3dPath[];
  readonly stations: readonly Metro3dStation[];
  readonly markers: readonly Metro3dMarker[];
  readonly labels: readonly Metro3dLabel[];
  readonly ticks: readonly Metro3dTick[];
  readonly now: Metro3dNow;
  readonly outline: readonly Point3[];
  readonly summary: Summary3d | null;
  readonly items: readonly string[];
}

const STEPS: Readonly<Record<MetroStation, number>> = Object.fromEntries(
  METRO_STATIONS.map(({ station }, step) => [station, step]),
) as Record<MetroStation, number>;

const LAND = STEPS.land;
const LENSES = STEPS.lenses;

const RUNNING: ReadonlySet<MetroStation> = new Set(["code", "checks", "lenses"]);

/** `slot` runs from 1 at the top to -1 at the bottom, as the camera first sees it. */
interface Lane {
  readonly angle: number;
  readonly slot: number;
}

/** In milliseconds since the epoch. */
interface TimeAxis {
  readonly start: number;
  readonly end: number;
}

interface Span {
  readonly from: number;
  readonly to: number;
}

interface Stop {
  readonly station: MetroStation;
  readonly at: Point3;
}

function placeOnTrunk(x: number): Point3 {
  return [x, 0, 0];
}

function placeOnRing(radius: number, angle: number, x: number): Point3 {
  return [x, radius * Math.cos(angle), radius * Math.sin(angle)];
}

/**
 * Ends at the latest start or end when the control plane's clock runs ahead of `now`, so every time
 * fits.
 */
function findAxis(metro: Metro): TimeAxis {
  const times = metro.lines.flatMap((line) => [line.started, line.ended]);
  const starts = metro.lines.flatMap((line) => (line.started === null ? [] : [line.started]));
  const windowStart = metro.axisEnd - LIVE_WINDOW;
  const start = metro.window === "live" || starts.length === 0 ? windowStart : Math.min(...starts);
  const end = Math.max(metro.axisEnd, ...times.filter((time) => time !== null));
  return { start, end };
}

function placeTime(axis: TimeAxis, time: number): number {
  const share = (time - axis.start) / Math.max(1, axis.end - axis.start);
  return Math.min(1, Math.max(0, share)) * TUNNEL_LENGTH;
}

function isLanded(line: MetroLine): boolean {
  return line.column > LAND;
}

function findEnd(line: MetroLine): number | null {
  return isLanded(line) || line.reach === "failed" ? line.ended : null;
}

function findSpan(line: MetroLine, axis: TimeAxis): Span {
  const end = findEnd(line);
  const to = end === null ? TUNNEL_LENGTH : placeTime(axis, end);
  const start = line.started === null ? to : placeTime(axis, line.started);
  return { from: Math.min(start, to - MIN_SPAN), to };
}

/**
 * Never runs back past `floor` nor past now, and keeps room for its stops, as `placeLastStop` keeps
 * every stop short of now.
 */
function holdSpan(span: Span, floor: number): Span {
  const from = Math.max(span.from, floor);
  return { from, to: Math.max(span.to, Math.min(TUNNEL_LENGTH, from + MIN_SPAN)) };
}

function placeLastStop(span: Span): number {
  const room = TUNNEL_LENGTH - span.from;
  return Math.min(span.to, TUNNEL_LENGTH - Math.min(NOW_SLIVER, room / 2));
}

function listSteps(first: number, last: number): readonly number[] {
  return Array.from({ length: Math.max(0, last - first + 1) }, (_, at) => first + at);
}

function placeAlong(span: Span, at: number, count: number): number {
  return span.from + ((at + 1) / count) * (placeLastStop(span) - span.from);
}

function findStation(column: number): MetroStation {
  return (METRO_STATIONS[column] as (typeof METRO_STATIONS)[number]).station;
}

function placeWorkStops(line: MetroLine, lane: Lane, span: Span): readonly Stop[] {
  const landed = isLanded(line);
  const steps = listSteps(line.start, landed ? LAND : Math.min(line.reached, LAND));
  return steps.map((step, at) => {
    const x = placeAlong(span, at, steps.length);
    return {
      station: findStation(step),
      at:
        landed && step === LAND ? placeOnTrunk(x) : placeOnRing(TUNNEL_INNER_RADIUS, lane.angle, x),
    };
  });
}

function findReviewSpan(line: MetroLine, work: Span): Span {
  const open = line.reach === "here" || line.reach === "held";
  const from = placeLastStop(work);
  const to = open ? TUNNEL_LENGTH : from + REVIEW_SPAN;
  return { from, to: Math.min(TUNNEL_LENGTH, Math.max(to, from + MIN_SPAN)) };
}

function placeReviewStops(line: MetroLine, lane: Lane, work: Span): readonly Stop[] {
  if (!isLanded(line) || line.lenses === null) {
    return [];
  }
  const span = findReviewSpan(line, work);
  const steps = listSteps(LENSES, line.column);
  return steps.map((step, at) => ({
    station: findStation(step),
    at: placeOnRing(TUNNEL_OUTER_RADIUS, lane.angle, placeAlong(span, at, steps.length)),
  }));
}

interface Stops {
  readonly span: Span;
  readonly work: readonly Stop[];
  readonly review: readonly Stop[];
}

function placeStops(line: MetroLine, lane: Lane, axis: TimeAxis, floor?: number): Stops {
  const span = floor === undefined ? findSpan(line, axis) : holdSpan(findSpan(line, axis), floor);
  return {
    span,
    work: placeWorkStops(line, lane, span),
    review: placeReviewStops(line, lane, span),
  };
}

function findSlot(row: number, rows: number): number {
  return 1 - (2 * (row + 0.5)) / Math.max(1, rows);
}

function placeLanes(metro: Metro): ReadonlyMap<string, Lane> {
  return new Map(
    metro.lines.map((line) => {
      const slot = findSlot(line.row, metro.rows);
      return [line.id, { angle: Math.acos(slot) - LANE_PHASE, slot }];
    }),
  );
}

function findStop(stops: Stops, column: number): Point3 | undefined {
  const station = findStation(column);
  return [...stops.work, ...stops.review].find((stop) => stop.station === station)?.at;
}

interface Placing {
  readonly lines: ReadonlyMap<string, MetroLine>;
  readonly lanes: ReadonlyMap<string, Lane>;
  readonly axis: TimeAxis;
}

/** `seen` holds the fixes on the way here, so a loop of branches ends. */
function placeLineStops(line: MetroLine, placing: Placing, seen: ReadonlySet<string>): Stops {
  const lane = placing.lanes.get(line.id) as Lane;
  const branch = line.branch;
  const source =
    branch === null || seen.has(branch.from) ? undefined : placing.lines.get(branch.from);
  if (branch === null || source === undefined) {
    return placeStops(line, lane, placing.axis);
  }
  const from = placeLineStops(source, placing, new Set([...seen, source.id]));
  return placeStops(line, lane, placing.axis, findStop(from, branch.column)?.[0]);
}

function placeAllStops(
  metro: Metro,
  lanes: ReadonlyMap<string, Lane>,
  axis: TimeAxis,
): ReadonlyMap<string, Stops> {
  const placing = { lines: new Map(metro.lines.map((line) => [line.id, line])), lanes, axis };
  return new Map(
    metro.lines.map((line) => [line.id, placeLineStops(line, placing, new Set([line.id]))]),
  );
}

function placeStart(line: MetroLine, span: Span, stops: ReadonlyMap<string, Stops>): Point3 {
  const branch = line.branch;
  const from = branch === null ? undefined : stops.get(branch.from);
  const filed = branch === null || from === undefined ? undefined : findStop(from, branch.column);
  return filed ?? placeOnTrunk(span.from);
}

function pickWorkToken(line: MetroLine): string {
  if (line.branch !== null) {
    return "--warn";
  }
  if (line.reach === "failed") {
    return "--error";
  }
  return line.reach === "held" ? "--warn" : `--role-${line.hue}`;
}

function pickMarkerKind(line: MetroLine): Metro3dMarkerKind {
  if (line.reach === "failed" || line.reach === "held") {
    return line.reach;
  }
  return line.reach === "here" && RUNNING.has(line.station) ? "head" : "node";
}

function pickMarkerToken(kind: Metro3dMarkerKind, token: string): string {
  switch (kind) {
    case "failed":
      return "--error";
    case "held":
      return "--warn";
    case "head":
      return "--running";
    case "node":
      return token;
  }
}

function pickTone(kind: Metro3dMarkerKind): Metro3dTone {
  if (kind === "failed") {
    return "error";
  }
  return kind === "held" ? "warning" : "plain";
}

function findHead(work: readonly Point3[], review: readonly Point3[], landed: boolean): Point3 {
  const end = review.at(-1) ?? (landed ? work.at(-2) : work.at(-1));
  return end as Point3;
}

function layLine(line: MetroLine, lane: Lane, stops: ReadonlyMap<string, Stops>) {
  const token = pickWorkToken(line);
  const own = stops.get(line.id) as Stops;
  const work = [placeStart(line, own.span, stops), ...own.work.map((stop) => stop.at)];
  const review =
    own.review.length > 0
      ? [placeOnTrunk(placeLastStop(own.span)), ...own.review.map((stop) => stop.at)]
      : [];
  const kind = pickMarkerKind(line);
  const head = findHead(work, review, isLanded(line));
  const paths: Metro3dPath[] = [
    { id: line.id, kind: line.branch === null ? "work" : "fix", points: work, token },
    ...(review.length > 0
      ? [{ id: line.id, kind: "review" as const, points: review, token: "--role-4" }]
      : []),
  ];
  const stations: Metro3dStation[] = [
    ...own.work.map((stop) => ({ id: line.id, ...stop, token })),
    ...own.review.map((stop) => ({ id: line.id, ...stop, token: "--role-4" })),
  ];
  const marker: Metro3dMarker = {
    id: line.id,
    kind,
    at: head,
    token: pickMarkerToken(kind, token),
  };
  const label: Metro3dLabel = {
    id: line.id,
    text: wordFlowItem(line.id, cutText(line.title, TUNNEL_LABEL_CHARS)),
    title: wordFlowItem(line.id, line.title),
    at: [head[0], head[1] + (lane.slot >= 0 ? LABEL_RISE : -LABEL_RISE), head[2]],
    tone: pickTone(kind),
  };
  return { paths, stations, marker, label };
}

function traceTunnel(from: Point3, to: Point3): readonly Point3[] {
  return [...sampleCircle(from, TICK_RADIUS, 0), ...sampleCircle(to, TICK_RADIUS, 0)];
}

function layNow(at: Point3): Metro3dNow {
  return { at, size: 2 * TICK_RADIUS, label: [at[0], TICK_RADIUS + NOW_LABEL_RISE, at[2]] };
}

function laySummaryAtFoot(metro: Metro): Summary3d | null {
  return laySummary(metro.history, [0, -SUMMARY_DROP, 0], [0, -SUMMARY_DROP - LABEL_RISE, 0]);
}

export function layoutMetro3d(metro: Metro, timeZone?: string): Metro3d {
  const axis = findAxis(metro);
  const lanes = placeLanes(metro);
  const stops = placeAllStops(metro, lanes, axis);
  const laid = metro.lines.map((line) => layLine(line, lanes.get(line.id) as Lane, stops));
  const trunk = { from: placeOnTrunk(0), to: placeOnTrunk(TUNNEL_LENGTH) };
  return {
    trunk,
    paths: laid.flatMap((each) => each.paths),
    stations: laid.flatMap((each) => each.stations),
    markers: laid.map((each) => each.marker),
    labels: laid.map((each) => each.label),
    ticks: listAxisTicks(axis.start, axis.end, timeZone).map(({ at, label }) => ({
      label,
      at: placeOnTrunk(placeTime(axis, at)),
    })),
    now: layNow(trunk.to),
    outline: traceTunnel(trunk.from, trunk.to),
    summary: laySummaryAtFoot(metro),
    items: metro.items,
  };
}
