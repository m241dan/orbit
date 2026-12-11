/**
 * Metro in 3D, the time tunnel: Metro's map laid out in scene units around a trunk running along
 * the time axis, `x`, left to right, in real time: from the window's start in Live, or the
 * earliest start in Session, to now snapped up to its `METRO_AXIS_STEP`, the map's `axisEnd`,
 * where a `now` plane leads. Each Work line leaves the trunk
 * on its own lane of the inner ring when its work starts, rejoins it when it lands, or runs on to
 * now while open, its stations markers spaced along it in order; its review rides the outer ring;
 * a fix leaves from its fixed line's station where it was filed; an untimed line is a stub at now.
 * Colours are CSS variables, named, for the renderer to read.
 */

import { cutText } from "../wording";
import { findAcrossPhase, sampleCircle, VIEW_ANGLES } from "./framing";
import { TUNNEL_LABEL_CHARS } from "./labels";
import { METRO_STATIONS, type Metro, type MetroLine, type MetroStation } from "./metro";
import type { Point3 } from "./space3d";
import { laySummary, type Summary3d } from "./summary3d";
import { listAxisTicks } from "./trace";
import { LIVE_WINDOW } from "./window";
import { wordFlowItem } from "./words";

/** How long the time axis is in scene units, from its start to now. */
export const TUNNEL_LENGTH = 28;

/** The shortest a line's work or review runs along the time axis, an untimed line's stub. */
export const MIN_SPAN = 1.2;

/** How far a finished review runs past its line's landing, up to now. */
const REVIEW_SPAN = 2;

/**
 * How far short of now a line's last stop sits, at the most: half the room left when its span
 * starts nearer now than twice this, so every stop, and so every branch point, sits before now.
 */
export const NOW_SLIVER = 0.05;

/**
 * The radius of the inner ring, the work lanes, and of the outer ring, the review lanes: wide
 * enough that Metro's 30 lines' work lanes sit at least `TUNNEL_LANE_GAP` apart across the trunk.
 */
export const TUNNEL_INNER_RADIUS = 3;
export const TUNNEL_OUTER_RADIUS = 4.6;

/**
 * The smallest gap across the trunk, as the camera first sees it, that keeps two neighbouring
 * work lanes readable: the diameter of the work tubes the scene draws, 0.14, and a margin of
 * 0.04 between them.
 */
export const TUNNEL_LANE_GAP = 0.18;

/** The radius of the time ticks' rings, around both lanes. */
export const TICK_RADIUS = 6;

/** How far past the ticks' rings each tick's time label sits. */
export const TICK_LABEL_RISE = 0.3;

/** How far past the ticks' rings the `now` plane's label sits, clear of a tick's label at now. */
const NOW_LABEL_RISE = 0.9;

/** How far above or below a line's head its label sits, outward on its lane's side. */
const LABEL_RISE = 0.45;

/**
 * How far below the trunk Live's `landed earlier` summary sits at the axis's start, at the foot
 * past the review lanes and inside the ticks' rings.
 */
const SUMMARY_DROP = TUNNEL_OUTER_RADIUS + 0.8;

/**
 * The phase of the tunnel's rings as the camera first sees them: a lane at angle `a` lies across
 * the trunk by its radius times `cos(a + LANE_PHASE)`.
 */
const LANE_PHASE = findAcrossPhase(VIEW_ANGLES.metro);

/** What a path draws: a task's `work`, a `fix`'s work from where it was filed, or a `review`. */
export type Metro3dPathKind = "work" | "fix" | "review";

/** A tube through `points` for the line `id`, of its `kind`, coloured by the variable `token`. */
export interface Metro3dPath {
  readonly id: string;
  readonly kind: Metro3dPathKind;
  readonly points: readonly Point3[];
  readonly token: string;
}

/**
 * How a line's head is marked: a `node` where it stands, the `head` of work running now, which
 * glows, a `failed` line's red marker, or a `held` line's, waiting to merge.
 */
export type Metro3dMarkerKind = "node" | "head" | "failed" | "held";

/** The marker of the line `id` at its head, `at`, of its `kind`, coloured by `token`. */
export interface Metro3dMarker {
  readonly id: string;
  readonly kind: Metro3dMarkerKind;
  readonly at: Point3;
  readonly token: string;
}

/** How a label reads: `plain`, an `error`'s, or a `warning`'s. */
export type Metro3dTone = "plain" | "error" | "warning";

/** The label of the line `id`, `#7 token bucket`, its full `title`, pinned `at`, in its `tone`. */
export interface Metro3dLabel {
  readonly id: string;
  readonly text: string;
  readonly title: string;
  readonly at: Point3;
  readonly tone: Metro3dTone;
}

/** A station the line `id` passes, `station`, marked `at` a point of its path, coloured by `token`. */
export interface Metro3dStation {
  readonly id: string;
  readonly station: MetroStation;
  readonly at: Point3;
  readonly token: string;
}

/** A time tick: a ring around the lanes at `at`, labelled with its time, `label`, `10:40`. */
export interface Metro3dTick {
  readonly label: string;
  readonly at: Point3;
}

/**
 * The `now` plane: standing across the trunk `at` the axis's end, `size` wide and tall, its label
 * pinned at `label`.
 */
export interface Metro3dNow {
  readonly at: Point3;
  readonly size: number;
  readonly label: Point3;
}

/**
 * Metro's tunnel: the `trunk` from `from` to `to`, a path per line's work and review, the
 * `stations` each line passes, a marker and a label per line, the time `ticks`, the `now` plane,
 * the points outlining the tunnel's rings, `outline`, Live's `landed earlier` `summary`, if any,
 * and the `items` `j`/`k` step through, Metro's own.
 */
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

/** The column of each station along a line's journey. */
const STEPS: Readonly<Record<MetroStation, number>> = Object.fromEntries(
  METRO_STATIONS.map(({ station }, step) => [station, step]),
) as Record<MetroStation, number>;

/** The station a line lands at, rejoining the trunk, and its review's first. */
const LAND = STEPS.land;
const LENSES = STEPS.lenses;

/** The stations whose `here` is work running now: an agent coding, the checks, the lenses. */
const RUNNING: ReadonlySet<MetroStation> = new Set(["code", "checks", "lenses"]);

/**
 * Where a line sits: its lane's `angle`, and its `slot` across the trunk as the camera first sees
 * it, from 1 at the top to -1 at the bottom.
 */
interface Lane {
  readonly angle: number;
  readonly slot: number;
}

/** The time axis, from `start` to `end`, in milliseconds since the epoch. */
interface TimeAxis {
  readonly start: number;
  readonly end: number;
}

/** Where along the time axis a line runs, `from` leaving the trunk `to` its end. */
interface Span {
  readonly from: number;
  readonly to: number;
}

/** A station `at` a point of a line's path. */
interface Stop {
  readonly station: MetroStation;
  readonly at: Point3;
}

/** The point on the trunk at `x`. */
function placeOnTrunk(x: number): Point3 {
  return [x, 0, 0];
}

/** The point at `x` on the ring of `radius`, at `angle`. */
function placeOnRing(radius: number, angle: number, x: number): Point3 {
  return [x, radius * Math.cos(angle), radius * Math.sin(angle)];
}

/**
 * The time axis of `metro`: from `LIVE_WINDOW` before its axis's end in Live, else from its lines'
 * earliest start, or that window while none started, to its axis's end, `now` snapped up to its
 * `METRO_AXIS_STEP`, or to its latest start or end when the control plane's clock runs ahead of
 * it, so every time fits.
 */
function findAxis(metro: Metro): TimeAxis {
  const times = metro.lines.flatMap((line) => [line.started, line.ended]);
  const starts = metro.lines.flatMap((line) => (line.started === null ? [] : [line.started]));
  const windowStart = metro.axisEnd - LIVE_WINDOW;
  const start = metro.window === "live" || starts.length === 0 ? windowStart : Math.min(...starts);
  const end = Math.max(metro.axisEnd, ...times.filter((time) => time !== null));
  return { start, end };
}

/** Where along the trunk `time` lands on `axis`: from 0 at its start to `TUNNEL_LENGTH` at now. */
function placeTime(axis: TimeAxis, time: number): number {
  const share = (time - axis.start) / Math.max(1, axis.end - axis.start);
  return Math.min(1, Math.max(0, share)) * TUNNEL_LENGTH;
}

/** Whether `line` has landed, past Land. */
function isLanded(line: MetroLine): boolean {
  return line.column > LAND;
}

/** When `line`'s work ended: at its end once landed or failed; none while it runs on to now. */
function findEnd(line: MetroLine): number | null {
  return isLanded(line) || line.reach === "failed" ? line.ended : null;
}

/**
 * Where along the trunk `line` runs on `axis`: from its start, clamped to the axis, to its end, or
 * to now while it runs; an untimed line a stub up to now; never shorter than `MIN_SPAN`.
 */
function findSpan(line: MetroLine, axis: TimeAxis): Span {
  const end = findEnd(line);
  const to = end === null ? TUNNEL_LENGTH : placeTime(axis, end);
  const start = line.started === null ? to : placeTime(axis, line.started);
  return { from: Math.min(start, to - MIN_SPAN), to };
}

/**
 * `span` held from starting before `floor`, a fix's branch point, up to now, so its path never
 * runs back in time nor past now: still `MIN_SPAN` long at the least, but shorter, ending at now,
 * when it branches less than `MIN_SPAN` before now. Since every stop, the branch point among
 * them, sits short of now (`placeLastStop`), the span always has room for its stops after it.
 */
function holdSpan(span: Span, floor: number): Span {
  const from = Math.max(span.from, floor);
  return { from, to: Math.max(span.to, Math.min(TUNNEL_LENGTH, from + MIN_SPAN)) };
}

/**
 * The `x` of the last stop along `span`: its end, but never closer to now than `NOW_SLIVER`, nor
 * than half the room between its start and now, so it stays after its start and short of now.
 */
function placeLastStop(span: Span): number {
  const room = TUNNEL_LENGTH - span.from;
  return Math.min(span.to, TUNNEL_LENGTH - Math.min(NOW_SLIVER, room / 2));
}

/** The steps from `first` to `last`, both kept. */
function listSteps(first: number, last: number): readonly number[] {
  return Array.from({ length: Math.max(0, last - first + 1) }, (_, at) => first + at);
}

/**
 * The `x` of the `at`th of `count` stops spaced along `span`, past its start, the last at its
 * last stop's `x`.
 */
function placeAlong(span: Span, at: number, count: number): number {
  return span.from + ((at + 1) / count) * (placeLastStop(span) - span.from);
}

/** The station at `column`. */
function findStation(column: number): MetroStation {
  return (METRO_STATIONS[column] as (typeof METRO_STATIONS)[number]).station;
}

/**
 * The stops of `line`'s work in `lane` along `span`, a station each from its start through the
 * one it reached, Land at the most, spaced in order: on the inner ring, but Land on the trunk once
 * landed.
 */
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

/**
 * Where `line`'s review runs once its work, along `work`, landed, at its Land stop: from there to
 * now while it runs, else `REVIEW_SPAN` on; `MIN_SPAN` long at the least, but never past now, so
 * shorter, ending at now, when it landed less than `MIN_SPAN` before now. Its Land stop sits short
 * of now (`placeLastStop`), so the span always has room for its stops after it.
 */
function findReviewSpan(line: MetroLine, work: Span): Span {
  const open = line.reach === "here" || line.reach === "held";
  const from = placeLastStop(work);
  const to = open ? TUNNEL_LENGTH : from + REVIEW_SPAN;
  return { from, to: Math.min(TUNNEL_LENGTH, Math.max(to, from + MIN_SPAN)) };
}

/**
 * The stops of `line`'s review in `lane`, its work along `work`, on the outer ring from Lenses to
 * the station it reached; none while it's unreviewed or not landed.
 */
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

/** A line's stops: its `span`, its `work`'s stops and its `review`'s. */
interface Stops {
  readonly span: Span;
  readonly work: readonly Stop[];
  readonly review: readonly Stop[];
}

/**
 * The stops of `line` in `lane` on `axis`, its span starting no earlier than `floor`, where a fix
 * branches, when it has one.
 */
function placeStops(line: MetroLine, lane: Lane, axis: TimeAxis, floor?: number): Stops {
  const span = floor === undefined ? findSpan(line, axis) : holdSpan(findSpan(line, axis), floor);
  return {
    span,
    work: placeWorkStops(line, lane, span),
    review: placeReviewStops(line, lane, span),
  };
}

/** The slot across the trunk of the lane at `row` of `rows`: evenly from the top down. */
function findSlot(row: number, rows: number): number {
  return 1 - (2 * (row + 0.5)) / Math.max(1, rows);
}

/**
 * The lane of each line of `metro`, by id, in row order, round the half of the rings facing the
 * camera, each at the angle whose offset across the trunk, as the camera first sees it, is its
 * slot's, so the lanes' offsets are evenly spaced.
 */
function placeLanes(metro: Metro): ReadonlyMap<string, Lane> {
  return new Map(
    metro.lines.map((line) => {
      const slot = findSlot(line.row, metro.rows);
      return [line.id, { angle: Math.acos(slot) - LANE_PHASE, slot }];
    }),
  );
}

/** The point of the station at `column` among `stops`, a line's; none when it hasn't reached it. */
function findStop(stops: Stops, column: number): Point3 | undefined {
  const station = findStation(column);
  return [...stops.work, ...stops.review].find((stop) => stop.station === station)?.at;
}

/** What every line's stops are placed from: `metro`'s lines by id, their `lanes` and the `axis`. */
interface Placing {
  readonly lines: ReadonlyMap<string, MetroLine>;
  readonly lanes: ReadonlyMap<string, Lane>;
  readonly axis: TimeAxis;
}

/**
 * The stops of `line` as `placing` places them, a fix's from no earlier than its fixed line's
 * stop where it was filed, that line's placed first; `seen` the fixes on the way to it, so a loop
 * of branches ends.
 */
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

/** The stops of every line of `metro`, by id, in `lanes`, on `axis`. */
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

/**
 * Where `line`'s work starts: on the trunk where its span leaves it, or a fix's at its fixed
 * line's stop where it was filed, among every line's `stops`.
 */
function placeStart(line: MetroLine, span: Span, stops: ReadonlyMap<string, Stops>): Point3 {
  const branch = line.branch;
  const from = branch === null ? undefined : stops.get(branch.from);
  const filed = branch === null || from === undefined ? undefined : findStop(from, branch.column);
  return filed ?? placeOnTrunk(span.from);
}

/** The colour of `line`'s work: a fix's amber, the error's when it failed, held's, else its hue. */
function pickWorkToken(line: MetroLine): string {
  if (line.branch !== null) {
    return "--warn";
  }
  if (line.reach === "failed") {
    return "--error";
  }
  return line.reach === "held" ? "--warn" : `--role-${line.hue}`;
}

/** How `line`'s head is marked: failed, held, running now, or a plain node. */
function pickMarkerKind(line: MetroLine): Metro3dMarkerKind {
  if (line.reach === "failed" || line.reach === "held") {
    return line.reach;
  }
  return line.reach === "here" && RUNNING.has(line.station) ? "head" : "node";
}

/** The colour of a marker of `kind` on a line whose work is `token`. */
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

/** How the label of a line marked `kind` reads. */
function pickTone(kind: Metro3dMarkerKind): Metro3dTone {
  if (kind === "failed") {
    return "error";
  }
  return kind === "held" ? "warning" : "plain";
}

/** Where a line's head is: its review's end, else, landed, its lane's last point, else its end. */
function findHead(work: readonly Point3[], review: readonly Point3[], landed: boolean): Point3 {
  const end = review.at(-1) ?? (landed ? work.at(-2) : work.at(-1));
  return end as Point3;
}

/**
 * The paths, station markers, head marker and label of `line` in `lane`, among every line's
 * `stops`.
 */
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

/**
 * The points outlining the tunnel from `from` to `to` along the trunk: the ticks' rings at its
 * ends, every lane inside them; the labels over the lines are left out.
 */
function traceTunnel(from: Point3, to: Point3): readonly Point3[] {
  return [...sampleCircle(from, TICK_RADIUS, 0), ...sampleCircle(to, TICK_RADIUS, 0)];
}

/** The `now` plane `at` the axis's end, across both lanes, its label above a tick's label at now. */
function layNow(at: Point3): Metro3dNow {
  return { at, size: 2 * TICK_RADIUS, label: [at[0], TICK_RADIUS + NOW_LABEL_RISE, at[2]] };
}

/**
 * The `landed earlier` summary of `metro`'s history, at the foot below the trunk at the axis's
 * start, its label under it; none while it has none.
 */
function laySummaryAtFoot(metro: Metro): Summary3d | null {
  return laySummary(metro.history, [0, -SUMMARY_DROP, 0], [0, -SUMMARY_DROP - LABEL_RISE, 0]);
}

/**
 * Metro's tunnel of `metro`, Metro's map, its ticks labelled in `timeZone`, the local one by
 * default: the trunk along the time axis, from the window's start in Live or the earliest start in
 * Session to now; per line its work on the inner ring from its start to its end, its review on
 * the outer, its stations, its marker and its label; a tick at each round time; the `now` plane
 * at the axis's end; in Live, its history's `landed earlier` summary at the foot, at the axis's
 * start; and Metro's own item order.
 */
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
