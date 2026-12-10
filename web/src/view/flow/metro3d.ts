/**
 * Metro in 3D, the time tunnel: Metro's map laid out in scene units around a trunk running along
 * the time axis, `x`, left to right. Each Work line leaves the trunk on its own lane of the inner
 * ring, rejoins it at Land once landed, and its review rides the outer ring; a fix leaves from
 * where it was filed. Time is the journey through Metro's stations, one step each, a fix's
 * starting where its fixed line filed it. Colours are CSS variables, named, for the renderer to
 * read.
 */

import { cutText } from "../wording";
import { findAcrossPhase, sampleCircle, VIEW_ANGLES } from "./framing";
import { TUNNEL_LABEL_CHARS } from "./labels";
import { METRO_STATIONS, type Metro, type MetroLine, type MetroStation } from "./metro";
import type { Point3 } from "./space3d";
import { wordFlowItem } from "./words";

/** How far apart two stations' steps sit along the time axis. */
export const STEP = 4;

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

/** How far above or below a line's head its label sits, outward on its lane's side. */
const LABEL_RISE = 0.45;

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

/** A time tick: a ring around the lanes at `at`, labelled with its station's `label`. */
export interface Metro3dTick {
  readonly label: string;
  readonly at: Point3;
}

/**
 * Metro's tunnel: the `trunk` from `from` to `to`, a path per line's work and review, a marker and
 * a label per line, the time `ticks`, the points outlining the tunnel's rings, `outline`,
 * and the `items` `j`/`k` step through, Metro's own.
 */
export interface Metro3d {
  readonly trunk: { readonly from: Point3; readonly to: Point3 };
  readonly paths: readonly Metro3dPath[];
  readonly markers: readonly Metro3dMarker[];
  readonly labels: readonly Metro3dLabel[];
  readonly ticks: readonly Metro3dTick[];
  readonly outline: readonly Point3[];
  readonly items: readonly string[];
}

/** The step of each station along a line's journey. */
const STEPS: Readonly<Record<MetroStation, number>> = Object.fromEntries(
  METRO_STATIONS.map(({ station }, step) => [station, step]),
) as Record<MetroStation, number>;

/** The step a line lands at, rejoining the trunk, and its review's first. */
const LAND = STEPS.land;
const LENSES = STEPS.lenses;

/** The stations whose `here` is work running now: an agent coding, the checks, the lenses. */
const RUNNING: ReadonlySet<MetroStation> = new Set(["code", "checks", "lenses"]);

/**
 * Where a line sits: its lane's `angle`, its `slot` across the trunk as the camera first sees
 * it, from 1 at the top to -1 at the bottom, and the step its journey starts at, `origin`.
 */
interface Lane {
  readonly angle: number;
  readonly slot: number;
  readonly origin: number;
}

/** The point on the trunk at `step`. */
function placeOnTrunk(step: number): Point3 {
  return [step * STEP, 0, 0];
}

/** The point at `step` on the ring of `radius`, at `angle`. */
function placeOnRing(radius: number, angle: number, step: number): Point3 {
  return [step * STEP, radius * Math.cos(angle), radius * Math.sin(angle)];
}

/** Whether `line` has landed, past Land. */
function isLanded(line: MetroLine): boolean {
  return line.column > LAND;
}

/** The ring of a line at the station `column`: the outer for its review's, else the inner. */
function pickRadius(column: number): number {
  return column >= LENSES ? TUNNEL_OUTER_RADIUS : TUNNEL_INNER_RADIUS;
}

/**
 * The step `line`'s journey starts at among `lines`: 0, or a fix's where its fixed line filed it,
 * that line's own start on; 0 for a fix whose fixed line isn't drawn, or in a loop of fixes, which
 * `seen` holds.
 */
function findOrigin(
  line: MetroLine,
  lines: ReadonlyMap<string, MetroLine>,
  seen: ReadonlySet<string>,
): number {
  const branch = line.branch;
  const from = branch === null ? undefined : lines.get(branch.from);
  if (branch === null || from === undefined || seen.has(from.id)) {
    return 0;
  }
  return findOrigin(from, lines, new Set([...seen, from.id])) + branch.column;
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
  const byId = new Map(metro.lines.map((line) => [line.id, line]));
  return new Map(
    metro.lines.map((line) => {
      const slot = findSlot(line.row, metro.rows);
      return [
        line.id,
        {
          angle: Math.acos(slot) - LANE_PHASE,
          slot,
          origin: findOrigin(line, byId, new Set([line.id])),
        },
      ];
    }),
  );
}

/** Where `line`'s work starts: on the trunk, or a fix's on its fixed line, where it was filed. */
function placeStart(line: MetroLine, lane: Lane, lanes: ReadonlyMap<string, Lane>): Point3 {
  const branch = line.branch;
  const from = branch === null ? undefined : lanes.get(branch.from);
  if (branch === null || from === undefined) {
    return placeOnTrunk(lane.origin);
  }
  return placeOnRing(pickRadius(branch.column), from.angle, from.origin + branch.column);
}

/** The steps from `first` to `last`, both kept. */
function listSteps(first: number, last: number): readonly number[] {
  return Array.from({ length: Math.max(0, last - first + 1) }, (_, at) => first + at);
}

/**
 * The points of `line`'s work in `lane`: from its start out to its lane, along it to the station
 * it reached, and, landed, back to the trunk at Land.
 */
function placeWork(line: MetroLine, lane: Lane, start: Point3): readonly Point3[] {
  const { angle, origin } = lane;
  const landed = isLanded(line);
  const last = landed ? LAND - 1 : Math.min(line.column, LAND);
  const lanePoints = listSteps(1, last).map((step) =>
    placeOnRing(TUNNEL_INNER_RADIUS, angle, origin + step),
  );
  const rejoin = landed ? [placeOnTrunk(origin + LAND)] : [];
  return [start, placeOnRing(TUNNEL_INNER_RADIUS, angle, origin + 0.5), ...lanePoints, ...rejoin];
}

/**
 * The points of `line`'s review in `lane`, from the trunk at Land out to the outer ring and along
 * it to the station it reached; none while it's unreviewed or not landed.
 */
function placeReview(line: MetroLine, lane: Lane): readonly Point3[] {
  if (!isLanded(line) || line.lenses === null) {
    return [];
  }
  const { angle, origin } = lane;
  const ring = listSteps(LENSES, line.column).map((step) =>
    placeOnRing(TUNNEL_OUTER_RADIUS, angle, origin + step),
  );
  return [placeOnTrunk(origin + LAND), ...ring];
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

/** The paths, marker and label of `line` in `lane`, among the `lanes` of every line. */
function layLine(line: MetroLine, lane: Lane, lanes: ReadonlyMap<string, Lane>) {
  const token = pickWorkToken(line);
  const work = placeWork(line, lane, placeStart(line, lane, lanes));
  const review = placeReview(line, lane);
  const kind = pickMarkerKind(line);
  const head = findHead(work, review, isLanded(line));
  const paths: Metro3dPath[] = [
    { id: line.id, kind: line.branch === null ? "work" : "fix", points: work, token },
    ...(review.length > 0
      ? [{ id: line.id, kind: "review" as const, points: review, token: "--role-4" }]
      : []),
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
  return { paths, marker, label };
}

/**
 * The points outlining the tunnel from `from` to `to` along the trunk: the ticks' rings at its
 * ends, every lane inside them; the labels over the lines are left out.
 */
function traceTunnel(from: Point3, to: Point3): readonly Point3[] {
  return [...sampleCircle(from, TICK_RADIUS, 0), ...sampleCircle(to, TICK_RADIUS, 0)];
}

/**
 * Metro's tunnel of `metro`, Metro's map: the trunk along the time axis, through the last step any
 * line reaches; per line its work on the inner ring, its review on the outer, its marker and its
 * label; a tick per station; and Metro's own item order.
 */
export function layoutMetro3d(metro: Metro): Metro3d {
  const lanes = placeLanes(metro);
  const laid = metro.lines.map((line) => layLine(line, lanes.get(line.id) as Lane, lanes));
  const last = Math.max(
    METRO_STATIONS.length - 1,
    ...metro.lines.map((line) => (lanes.get(line.id) as Lane).origin + line.column),
  );
  const trunk = { from: placeOnTrunk(-0.5), to: placeOnTrunk(last + 0.5) };
  const labels = laid.map((each) => each.label);
  return {
    trunk,
    paths: laid.flatMap((each) => each.paths),
    markers: laid.map((each) => each.marker),
    labels,
    ticks: METRO_STATIONS.map(({ label }, step) => ({ label, at: placeOnTrunk(step) })),
    outline: traceTunnel(trunk.from, trunk.to),
    items: metro.items,
  };
}
