import type { ScenarioChanged, TaskState } from "../../protocol";
import {
  buildIndexedStrip,
  findIndexedFiledFrom,
  isProver,
  MERGE_PASS_ORIGIN,
  type ReviewIndex,
} from "../lensStrip";
import { extractTitle, listTitles, type TitledTask } from "../tasks";
import { filterTab } from "../taskTabs";
import { countNoun, cutText } from "../wording";
import type { AreaSize, ViewBox } from "./area";
import type { FlowContext, FlowTasks } from "./filters";
import { FLAT_LABEL_FONT, measureLabelWidth, ORBITAL_LABEL_CHARS, RING_LABEL_FONT } from "./labels";
import { hasScenarios } from "./scenarioGate";
import { type FlowPlace, type FlowStation, placeTask } from "./stages";
import {
  type FlowWindow,
  fadeByAge,
  fadeInWindow,
  isLanded,
  LIVE_WINDOW,
  readTime,
  splitLive,
} from "./window";
import { wordFlowItem, wordLandedEarlier } from "./words";

export type OrbitalRing = "code" | "verify" | "lenses" | "prove" | "merge" | "scenarios";

interface OrbitalRingSpec {
  readonly ring: OrbitalRing;
  readonly label: string;
  readonly radius: number;
}

const INNER_RING_RADIUS = 0.3;
const OUTER_RING_RADIUS = 0.9;

export const ORBITAL_RINGS: readonly OrbitalRingSpec[] = [
  { ring: "code", label: "Code", radius: INNER_RING_RADIUS },
  { ring: "verify", label: "Verify", radius: 0.45 },
  { ring: "lenses", label: "Lenses", radius: 0.6 },
  { ring: "prove", label: "Prove", radius: 0.75 },
  { ring: "merge", label: "Merge pass", radius: OUTER_RING_RADIUS },
];

const SCENARIOS_RING: OrbitalRingSpec = { ring: "scenarios", label: "Scenarios", radius: 0 };

function placeRings(rings: readonly OrbitalRingSpec[]): OrbitalRingSpec[] {
  const last = rings.length - 1;
  return rings.map((ring, at) => ({
    ...ring,
    radius: (INNER_RING_RADIUS * (last - at) + OUTER_RING_RADIUS * at) / last,
  }));
}

const SCENARIO_RINGS = placeRings([...ORBITAL_RINGS, SCENARIOS_RING]);

/** Scenarios join outside Merge pass while any scenario isn't retired, the radii re-spaced evenly. */
export function listOrbitalRings(
  scenarios: readonly ScenarioChanged[],
): readonly OrbitalRingSpec[] {
  return hasScenarios(scenarios) ? SCENARIO_RINGS : ORBITAL_RINGS;
}

export const CORE_RADIUS = 0.13;

const MAX_SPOKES = 15;

export const LANDED_SPOKE = "landed";

export const CORE_LABEL = "Plan";

const FIX_NOTE = "fix";

export const ORBITAL_LEGEND = "Spoke = task · ring = stage · dot = agent";
export const ARC_LEGEND = "- - - fix filed by a merge pass";

const ARC_BULGE = 0.1;

type OrbitalOutcome = "open" | "failed" | "landed";

/** `angle` is in degrees clockwise from the top, `radius` from 0 at the core to 1. */
export interface OrbitalPoint {
  readonly angle: number;
  readonly radius: number;
}

export function findBend(start: OrbitalPoint, end: OrbitalPoint): OrbitalPoint {
  const turn = ((end.angle - start.angle + 540) % 360) - 180;
  return {
    angle: (start.angle + turn / 2 + 360) % 360,
    radius: (start.radius + end.radius) / 2 + ARC_BULGE,
  };
}

type OrbitalAlign = "start" | "end" | "middle";

function anchorLabel(angle: number): OrbitalAlign {
  const across = Math.sin((angle * Math.PI) / 180);
  if (Math.abs(across) < 0.2) {
    return "middle";
  }
  return across > 0 ? "start" : "end";
}

const SPOKE_MARGIN = 8;

/** Angles in degrees, joined the shorter way round. */
interface OrbitalSector {
  readonly start: number;
  readonly end: number;
}

interface Span {
  readonly start: number;
  readonly length: number;
}

const TIE = 1e-6;

function turnAround(angle: number): number {
  return ((angle % 360) + 360) % 360;
}

function findSpan({ start, end }: OrbitalSector): Span {
  const turn = ((end - start + 540) % 360) - 180;
  return { start: turnAround(turn < 0 ? end : start), length: Math.abs(turn) };
}

function isInside(angle: number, span: Span): boolean {
  return turnAround(angle - span.start) < span.length;
}

function listGaps(blocked: readonly Span[]): Span[] {
  return blocked
    .map((span) => turnAround(span.start + span.length))
    .filter((from) => !blocked.some((span) => isInside(from, span)))
    .map((from) => ({
      start: from,
      length: Math.min(...blocked.map((span) => turnAround(span.start - from))),
    }))
    .filter((gap) => gap.length > 0);
}

function measureFromTop(angle: number): number {
  return Math.min(angle, 360 - angle);
}

interface Middle {
  readonly width: number;
  readonly angle: number;
}

function isBetter(middle: Middle, best: Middle): boolean {
  if (Math.abs(middle.width - best.width) > TIE) {
    return middle.width > best.width;
  }
  const nearer = measureFromTop(middle.angle) - measureFromTop(best.angle);
  return Math.abs(nearer) > TIE ? 0 > nearer : best.angle > middle.angle;
}

function findClearAngle(
  spokeAngles: readonly number[],
  arcSectors: readonly OrbitalSector[],
): number {
  const blocked = [
    ...spokeAngles.map((angle) => ({
      start: turnAround(angle - SPOKE_MARGIN),
      length: 2 * SPOKE_MARGIN,
    })),
    ...arcSectors.map(findSpan),
  ];
  const middles = listGaps(blocked).map<Middle>((gap) => ({
    width: gap.length,
    angle: turnAround(gap.start + gap.length / 2),
  }));
  return middles.reduce((best, middle) => (isBetter(middle, best) ? middle : best), {
    width: 0,
    angle: 0,
  }).angle;
}

const RING_LABEL_PAD = 4;

function measureRingLabel(label: string): number {
  return measureLabelWidth(label.length, RING_LABEL_FONT);
}

/**
 * The degrees either side of its middle a ring's `label` reaches, on a ring `radius` pixels from
 * the core.
 */
function measureRingLabelAngle(label: string, radius: number): number {
  return (Math.atan2(measureRingLabel(label) / 2 + RING_LABEL_PAD, radius) * 180) / Math.PI;
}

function measureFromSpan(angle: number, span: Span): number {
  return isInside(angle, span)
    ? 0
    : Math.min(turnAround(span.start - angle), turnAround(angle - span.start - span.length));
}

/**
 * `unit` is the drawing's unit radius in pixels. A label that doesn't fit isn't drawn; the legend
 * still names its ring.
 */
export function fitRingLabels(
  angle: number,
  spokeAngles: readonly number[],
  arcSectors: readonly OrbitalSector[],
  unit: number,
  rings: readonly OrbitalRingSpec[] = ORBITAL_RINGS,
): OrbitalRing[] {
  const blocked = [
    ...spokeAngles.map((spoke) => ({ start: turnAround(spoke), length: 0 })),
    ...arcSectors.map(findSpan),
  ];
  const clearance = Math.min(Infinity, ...blocked.map((span) => measureFromSpan(angle, span)));
  return rings
    .filter(({ label, radius }) => measureRingLabelAngle(label, radius * unit) <= clearance)
    .map(({ ring }) => ring);
}

/** `fade` runs from 0 to 1: 1 in flight and in Session, fainter as Live's recent work ages. */
export interface OrbitalSpoke {
  readonly id: string;
  readonly angle: number;
  readonly label: string;
  readonly note: string | null;
  readonly ring: OrbitalRing | null;
  readonly radius: number;
  readonly outcome: OrbitalOutcome;
  readonly fade: number;
}

export interface OrbitalAgent {
  readonly agent: string;
  readonly spoke: string;
  readonly ring: OrbitalRing;
  readonly at: OrbitalPoint;
}

export interface OrbitalArc {
  readonly fix: string;
  readonly from: string;
  readonly to: string;
  readonly start: OrbitalPoint;
  readonly end: OrbitalPoint;
}

/**
 * `items` are the spokes' ids clockwise from the top, the order `j`/`k` step through; `rings` are
 * the rings drawn, inside out.
 */
export interface Orbital {
  readonly rings: readonly OrbitalRingSpec[];
  readonly count: number;
  readonly spokes: readonly OrbitalSpoke[];
  readonly agents: readonly OrbitalAgent[];
  readonly arcs: readonly OrbitalArc[];
  readonly folded: readonly TitledTask[];
  readonly items: readonly string[];
  readonly ringLabelAngle: number;
}

const STATION_RINGS: Readonly<Record<FlowStation, OrbitalRing | null>> = {
  draft: null,
  code: "code",
  checks: "verify",
  land: "verify",
  lenses: "lenses",
  prove: "prove",
  merge: "merge",
  scenarios: "scenarios",
  done: "merge",
};

function findOuterRing(rings: readonly OrbitalRingSpec[]): OrbitalRing {
  return (rings.at(-1) as OrbitalRingSpec).ring;
}

function findStationRing(
  station: FlowStation,
  rings: readonly OrbitalRingSpec[],
): OrbitalRing | null {
  return station === "done" ? findOuterRing(rings) : STATION_RINGS[station];
}

function findRingRadius(ring: OrbitalRing, rings: readonly OrbitalRingSpec[]): number {
  return (rings.find((each) => each.ring === ring) as OrbitalRingSpec).radius;
}

interface Placed {
  readonly task: TaskState;
  readonly place: FlowPlace;
}

type Unplaced = Omit<OrbitalSpoke, "angle">;

function findOutcome(place: FlowPlace): OrbitalOutcome {
  if (place.reach === "failed") {
    return "failed";
  }
  return isLanded(place) ? "landed" : "open";
}

function findRadius(ring: OrbitalRing | null, rings: readonly OrbitalRingSpec[]): number {
  return ring === null ? CORE_RADIUS : findRingRadius(ring, rings);
}

function isFix(task: TaskState, index: ReviewIndex): boolean {
  return Boolean(task.fixes) || index.filed.has(task.id);
}

const LANDED_LEAST_SHARE = 0.5;

function measureReach(
  ring: OrbitalRing | null,
  outcome: OrbitalOutcome,
  fade: number,
  rings: readonly OrbitalRingSpec[],
): number {
  const radius = findRadius(ring, rings);
  return outcome === "landed" ? radius * Math.max(fade, LANDED_LEAST_SHARE) : radius;
}

function fadeSpoke({ task, place }: Placed, window: FlowWindow, now: number): number {
  return fadeInWindow(task, place, window, now, fadeByAge);
}

function buildTaskSpoke(
  placed: Placed,
  index: ReviewIndex,
  fade: number,
  rings: readonly OrbitalRingSpec[],
): Unplaced {
  const { task, place } = placed;
  const ring = findStationRing(place.station, rings);
  const outcome = findOutcome(place);
  return {
    id: task.id,
    label: wordFlowItem(task.id, extractTitle(task.task.prompt)),
    note: isFix(task, index) ? FIX_NOTE : null,
    ring,
    radius: measureReach(ring, outcome, fade, rings),
    outcome,
    fade,
  };
}

type LandedLabel = "landed" | "landed-earlier";

interface Folded {
  readonly tasks: ReadonlySet<Placed>;
  readonly label: LandedLabel;
}

function buildLandedSpoke({ tasks, label }: Folded, rings: readonly OrbitalRingSpec[]): Unplaced {
  const ring = findOuterRing(rings);
  return {
    id: LANDED_SPOKE,
    label: label === "landed-earlier" ? wordLandedEarlier(tasks.size) : `${tasks.size} landed`,
    note: null,
    ring,
    radius: findRingRadius(ring, rings),
    outcome: "landed",
    fade: 1,
  };
}

function listFolded(placed: readonly Placed[]): readonly Placed[] {
  return placed.length > MAX_SPOKES ? placed.filter(({ place }) => isLanded(place)) : [];
}

function foldPlaced(placed: readonly Placed[], window: FlowWindow, now: number): Folded {
  const { history, rest } = splitLive(placed, window, now);
  const folded = new Set([...history, ...listFolded(rest)]);
  return {
    tasks: new Set(placed.filter((each) => folded.has(each))),
    label: history.length > 0 ? "landed-earlier" : "landed",
  };
}

function placeAround(spokes: readonly Unplaced[]): OrbitalSpoke[] {
  return spokes.map((spoke, at) => ({ ...spoke, angle: (at * 360) / spokes.length }));
}

const DIAL_END = 330;

const LEAST_GAP = 8;

const UNSTARTED_SPAN = 90;

interface SpokeFrame {
  readonly window: FlowWindow;
  readonly now: number;
  readonly rings: readonly OrbitalRingSpec[];
}

interface Timed {
  readonly spoke: Unplaced;
  readonly started: number | null;
}

function placeUnstarted(spokes: readonly Unplaced[]): OrbitalSpoke[] {
  const step = Math.min(LEAST_GAP, UNSTARTED_SPAN / (spokes.length + 1));
  return spokes.map((spoke, at) => ({ ...spoke, angle: 360 - step * (spokes.length - at) }));
}

function keepApart(ideals: readonly number[], limit: number): number[] {
  const gap = Math.min(LEAST_GAP, limit / Math.max(1, ideals.length - 1));
  const lessGapsSoFar = ideals.map((ideal, at) => ideal - gap * at);
  return lessGapsSoFar.map((_, at) =>
    Math.min(
      gap * at + Math.max(...lessGapsSoFar.slice(0, at + 1)),
      limit - gap * (ideals.length - 1 - at),
    ),
  );
}

function placeStart(started: number, limit: number, now: number): number {
  return Math.min(keepBetween((now - started) / LIVE_WINDOW, 0, 1) * DIAL_END, limit);
}

function placeStarts(timed: readonly Timed[], limit: number, now: number): OrbitalSpoke[] {
  const ordered = timed
    .flatMap(({ spoke, started }, at) => (started === null ? [] : [{ spoke, at, started }]))
    .toSorted((one, other) => other.started - one.started || other.at - one.at);
  const angles = keepApart(
    ordered.map(({ started }) => placeStart(started, limit, now)),
    limit,
  );
  return ordered.map(({ spoke }, at) => ({ ...spoke, angle: angles[at] as number }));
}

function placeByStart(
  timed: readonly Timed[],
  landed: Unplaced | null,
  now: number,
): OrbitalSpoke[] {
  const waiting = placeUnstarted(
    timed.filter(({ started }) => started === null).map(({ spoke }) => spoke),
  );
  const end = Math.min(DIAL_END, ...waiting.map((spoke) => spoke.angle - LEAST_GAP));
  const started = placeStarts(timed, landed === null ? end : end - LEAST_GAP, now);
  return [...started, ...(landed === null ? [] : [{ ...landed, angle: end }]), ...waiting];
}

function buildSpokes(
  placed: readonly Placed[],
  folded: Folded,
  index: ReviewIndex,
  { window, now, rings }: SpokeFrame,
): OrbitalSpoke[] {
  const timed = placed
    .filter((each) => !folded.tasks.has(each))
    .map((each) => ({
      spoke: buildTaskSpoke(each, index, fadeSpoke(each, window, now), rings),
      started: readTime(each.task.started_at),
    }));
  const landed = folded.tasks.size > 0 ? buildLandedSpoke(folded, rings) : null;
  if (window === "live") {
    return placeByStart(timed, landed, now);
  }
  return placeAround([...(landed === null ? [] : [landed]), ...timed.map(({ spoke }) => spoke)]);
}

type SpokeOf = (id: string | undefined) => OrbitalSpoke | undefined;

function mapSpokes(
  placed: readonly Placed[],
  folded: ReadonlySet<Placed>,
  spokes: readonly OrbitalSpoke[],
): SpokeOf {
  const byId = new Map(spokes.map((spoke) => [spoke.id, spoke]));
  const drawn = new Map(
    placed.map((each) => [each.task.id, folded.has(each) ? LANDED_SPOKE : each.task.id]),
  );
  return (id) => byId.get(drawn.get(id ?? "") ?? "");
}

function findPoint(
  spoke: OrbitalSpoke,
  ring: OrbitalRing,
  rings: readonly OrbitalRingSpec[],
): OrbitalPoint {
  if (ring === spoke.ring) {
    return { angle: spoke.angle, radius: spoke.radius };
  }
  const share = spoke.radius / findRadius(spoke.ring, rings);
  return { angle: spoke.angle, radius: findRingRadius(ring, rings) * share };
}

interface OrbitalPass {
  readonly ring: OrbitalRing;
  readonly at: OrbitalPoint;
}

export function listPasses(
  spoke: OrbitalSpoke,
  rings: readonly OrbitalRingSpec[] = ORBITAL_RINGS,
): OrbitalPass[] {
  const reached = rings.findIndex((each) => each.ring === spoke.ring);
  return rings.slice(0, reached + 1).map(({ ring }) => ({
    ring,
    at: findPoint(spoke, ring, rings),
  }));
}

function findReviewRing(task: TaskState): OrbitalRing {
  if (task.origin === MERGE_PASS_ORIGIN) {
    return "merge";
  }
  return isProver(task) ? "prove" : "lenses";
}

function placeAgent(
  task: TaskState,
  spokeOf: SpokeOf,
): { readonly spoke: OrbitalSpoke; readonly ring: OrbitalRing } | null {
  const own = spokeOf(task.id);
  if (own !== undefined) {
    return { spoke: own, ring: own.ring ?? "code" };
  }
  const reviewed = spokeOf(task.reviewed?.[0]);
  if (reviewed === undefined) {
    return null;
  }
  return { spoke: reviewed, ring: findReviewRing(task) };
}

function buildAgents(
  tasks: readonly TaskState[],
  context: FlowContext,
  spokeOf: SpokeOf,
  rings: readonly OrbitalRingSpec[],
): OrbitalAgent[] {
  const byId = new Map(tasks.map((task) => [task.id, task]));
  return [...context.agentTasks].flatMap(([agent, taskId]) => {
    const task = byId.get(taskId);
    const placed = task === undefined ? null : placeAgent(task, spokeOf);
    return placed === null
      ? []
      : [
          {
            agent,
            spoke: placed.spoke.id,
            ring: placed.ring,
            at: findPoint(placed.spoke, placed.ring, rings),
          },
        ];
  });
}

function buildArc(
  task: TaskState,
  index: ReviewIndex,
  spokeOf: SpokeOf,
  rings: readonly OrbitalRingSpec[],
): OrbitalArc | null {
  const from = spokeOf(findIndexedFiledFrom(task.id, index)?.reviewed[0]);
  const to = spokeOf(task.id);
  if (from === undefined || to === undefined || from.id === to.id) {
    return null;
  }
  return {
    fix: task.id,
    from: from.id,
    to: to.id,
    start: findPoint(from, "merge", rings),
    end: findPoint(to, "code", rings),
  };
}

export function findArcSector(arc: OrbitalArc): OrbitalSector {
  return { start: arc.start.angle, end: arc.end.angle };
}

export function buildOrbital(
  { tasks, kept, index }: FlowTasks,
  context: FlowContext,
  window: FlowWindow = "session",
  now = 0,
): Orbital {
  const shown = filterTab(kept, "work");
  const rings = listOrbitalRings(context.scenarios);
  const placed = shown.map((task) => ({
    task,
    place: placeTask(task, buildIndexedStrip(task.id, index), context),
  }));
  const folded = foldPlaced(placed, window, now);
  const spokes = buildSpokes(placed, folded, index, { window, now, rings });
  const spokeOf = mapSpokes(placed, folded.tasks, spokes);
  const arcs = shown.flatMap((task) => buildArc(task, index, spokeOf, rings) ?? []);
  return {
    rings,
    count: shown.length,
    spokes,
    agents: buildAgents(tasks, context, spokeOf, rings),
    arcs,
    folded: listTitles([...folded.tasks].map(({ task }) => task)),
    items: spokes.map((spoke) => spoke.id),
    ringLabelAngle: findClearAngle(
      spokes.map((spoke) => spoke.angle),
      arcs.map(findArcSector),
    ),
  };
}

export function wordCoreCount(count: number): string {
  return countNoun(count, "task");
}

export const OUTER_RADIUS = Math.max(...ORBITAL_RINGS.map(({ radius }) => radius));

/** `GUIDE_OVERRUN` is a share of the unit radius, `LABEL_GAP` in pixels. */
export const GUIDE_OVERRUN = 0.06;
const LABEL_GAP = 14;

const MIN_RADIUS = 80;

const LABEL_HEIGHT = 12;
const LABEL_RISE = 8;
const NOTE_HEIGHT = 14;

export const LEGEND_INSET = 24;
export const LEGEND_ROW = 18;
const LEGEND_WIDTH = 290;

const UNIT_PRECISION = 0.25;

/** In the area's pixels. */
export interface OrbitalScale {
  readonly cx: number;
  readonly cy: number;
  readonly unit: number;
}

export type LabelledSpoke = Pick<OrbitalSpoke, "angle" | "label" | "note">;

/** `ringCount` is how many rings the legend names. */
export function placeLegend(height: number, ringCount = ORBITAL_RINGS.length): number {
  return height - LEGEND_INSET - (ringCount + 2) * LEGEND_ROW;
}

export function findLegendBox(height: number, ringCount = ORBITAL_RINGS.length): ViewBox {
  return {
    left: LEGEND_INSET,
    top: placeLegend(height, ringCount) - LABEL_HEIGHT,
    right: LEGEND_INSET + LEGEND_WIDTH,
    bottom: height - LEGEND_INSET,
  };
}

function measureHang(width: number, anchor: OrbitalAlign): number {
  if (anchor === "start") {
    return 0;
  }
  return anchor === "end" ? width : width / 2;
}

interface SpokeLabelPlace {
  readonly x: number;
  readonly y: number;
  readonly noteY: number | null;
  readonly anchor: OrbitalAlign;
}

function placeLabelPoint(angle: number, unit: number): { readonly x: number; readonly y: number } {
  const turn = (angle * Math.PI) / 180;
  const reach = (OUTER_RADIUS + GUIDE_OVERRUN) * unit + LABEL_GAP;
  return { x: Math.sin(turn) * reach, y: -Math.cos(turn) * reach };
}

export function placeSpokeLabel(spoke: LabelledSpoke, scale: OrbitalScale): SpokeLabelPlace {
  const point = placeLabelPoint(spoke.angle, scale.unit);
  const y = scale.cy + point.y + LABEL_HEIGHT - LABEL_RISE;
  return {
    x: scale.cx + point.x,
    y,
    noteY: spoke.note === null ? null : y + NOTE_HEIGHT,
    anchor: anchorLabel(spoke.angle),
  };
}

function measureLabelBox(spoke: LabelledSpoke, unit: number): ViewBox {
  const { x, y } = placeLabelPoint(spoke.angle, unit);
  const width = measureLabelWidth(
    [...cutText(spoke.label, ORBITAL_LABEL_CHARS)].length,
    FLAT_LABEL_FONT,
  );
  const left = x - measureHang(width, anchorLabel(spoke.angle));
  const below = LABEL_HEIGHT - LABEL_RISE + (spoke.note === null ? 0 : NOTE_HEIGHT);
  return { left, top: y - LABEL_RISE, right: left + width, bottom: y + below };
}

function measureGuideBox(unit: number): ViewBox {
  const reach = (OUTER_RADIUS + GUIDE_OVERRUN) * unit;
  return { left: -reach, top: -reach, right: reach, bottom: reach };
}

function isWithinAt(box: ViewBox, size: AreaSize, cx: number, cy: number): boolean {
  return (
    box.left + cx >= 0 &&
    box.top + cy >= 0 &&
    box.right + cx <= size.width &&
    box.bottom + cy <= size.height
  );
}

function isOverlappingAt(box: ViewBox, legend: ViewBox, cx: number, cy: number): boolean {
  return (
    box.left + cx < legend.right &&
    legend.left < box.right + cx &&
    box.top + cy < legend.bottom &&
    legend.top < box.bottom + cy
  );
}

function isFittingAt(
  size: AreaSize,
  kept: readonly ViewBox[],
  labels: readonly ViewBox[],
  legend: ViewBox,
  centre: { readonly cx: number; readonly cy: number },
): boolean {
  const { cx, cy } = centre;
  return (
    kept.every((box) => isWithinAt(box, size, cx, cy)) &&
    !labels.some((box) => isOverlappingAt(box, legend, cx, cy))
  );
}

function keepBetween(value: number, least: number, most: number): number {
  return Math.min(most, Math.max(least, value));
}

function listStops(
  least: number,
  most: number,
  middle: number,
  edges: readonly number[],
): number[] {
  return [
    ...new Set([least, most, middle, ...edges].map((stop) => keepBetween(stop, least, most))),
  ];
}

export function findClearCentre(
  size: AreaSize,
  spokes: readonly LabelledSpoke[],
  legend: ViewBox,
  unit: number,
): OrbitalScale | null {
  const boxes = spokes.map((spoke) => measureLabelBox(spoke, unit));
  const kept = [measureGuideBox(unit), ...boxes];
  const leastAcross = Math.max(...kept.map((box) => -box.left));
  const mostAcross = Math.min(...kept.map((box) => size.width - box.right));
  const leastDown = Math.max(...kept.map((box) => -box.top));
  const mostDown = Math.min(...kept.map((box) => size.height - box.bottom));
  if (leastAcross > mostAcross || leastDown > mostDown) {
    return null;
  }
  const middle = { cx: size.width / 2, cy: size.height / 2 };
  const across = listStops(
    leastAcross,
    mostAcross,
    middle.cx,
    boxes.flatMap((box) => [legend.left - box.right, legend.right - box.left]),
  );
  const down = listStops(
    leastDown,
    mostDown,
    middle.cy,
    boxes.flatMap((box) => [legend.top - box.bottom, legend.bottom - box.top]),
  );
  const nearest = across
    .flatMap((cx) =>
      down.map((cy) => ({ cx, cy, off: Math.hypot(cx - middle.cx, cy - middle.cy) })),
    )
    .toSorted((one, other) => one.off - other.off)
    .find((spot) => isFittingAt(size, kept, boxes, legend, spot));
  return nearest === undefined ? null : { cx: nearest.cx, cy: nearest.cy, unit };
}

type UnitFit = (unit: number) => OrbitalScale | null;

function searchUnit(fitUnit: UnitFit, least: OrbitalScale, most: number): OrbitalScale {
  if (most - least.unit <= UNIT_PRECISION) {
    return least;
  }
  const middle = (least.unit + most) / 2;
  const scale = fitUnit(middle);
  return scale === null ? searchUnit(fitUnit, least, middle) : searchUnit(fitUnit, scale, most);
}

/** When even `MIN_RADIUS` can't clear them, the drawing is centred at that unit. */
export function layOrbitalArea(
  size: AreaSize,
  spokes: readonly LabelledSpoke[],
  legend: ViewBox,
): OrbitalScale {
  const fitUnit = (unit: number) => findClearCentre(size, spokes, legend, unit);
  const least = fitUnit(MIN_RADIUS);
  if (least === null) {
    return { cx: size.width / 2, cy: size.height / 2, unit: MIN_RADIUS };
  }
  return searchUnit(fitUnit, least, Math.max(size.width, size.height, MIN_RADIUS));
}
