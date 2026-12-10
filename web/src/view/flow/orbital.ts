/**
 * The Orbital tab's view model: the plan at the core, a ring per stage, Code, Verify, Lenses and
 * Merge pass, a spoke per Work task reaching the ring its task reached, the agents as dots on
 * their tasks' spokes, and the arcs from a reviewed task to the fixes filed from its findings,
 * laid out in unit polar coordinates for its renderer to scale.
 */

import type { TaskState } from "../../protocol";
import {
  buildIndexedStrip,
  findIndexedFiledFrom,
  MERGE_PASS_ORIGIN,
  type ReviewIndex,
} from "../lensStrip";
import { extractTitle } from "../tasks";
import { filterTab } from "../taskTabs";
import { countNoun } from "../wording";
import type { FlowContext, FlowTasks } from "./filters";
import { type FlowPlace, type FlowStation, placeTask } from "./stages";
import { wordFlowItem } from "./words";

/** A ring of Orbital, a stage of its own. */
export type OrbitalRing = "code" | "verify" | "lenses" | "merge";

/** The rings from the core outward, each with its label and its radius, the drawing's 1. */
export const ORBITAL_RINGS: readonly {
  readonly ring: OrbitalRing;
  readonly label: string;
  readonly radius: number;
}[] = [
  { ring: "code", label: "Code", radius: 0.3 },
  { ring: "verify", label: "Verify", radius: 0.5 },
  { ring: "lenses", label: "Lenses", radius: 0.7 },
  { ring: "merge", label: "Merge pass", radius: 0.9 },
];

/** The radius of the core, where a spoke that reached no ring yet ends. */
export const CORE_RADIUS = 0.13;

/** The most spokes Orbital draws before folding the landed tasks into one. */
export const MAX_SPOKES = 15;

/** The item id of the spoke the landed tasks fold into. */
export const LANDED_SPOKE = "landed";

/** What the core reads above the count of tasks. */
export const CORE_LABEL = "Plan";

/** What a fix's spoke says under its label. */
export const FIX_NOTE = "fix";

/** What the legend says of the drawing, and of the dashed arcs. */
export const ORBITAL_LEGEND = "Spoke = task · ring = stage · dot = agent";
export const ARC_LEGEND = "- - - fix filed by a merge pass";

/** How far out past the rings it joins an arc's bend sits. */
export const ARC_BULGE = 0.1;

/** How a spoke's task ended up: still `open`, `failed`, or `landed`. */
export type OrbitalOutcome = "open" | "failed" | "landed";

/** A point of the drawing: its `angle` in degrees clockwise from the top, its `radius` from 0 to 1. */
export interface OrbitalPoint {
  readonly angle: number;
  readonly radius: number;
}

/**
 * The point an arc from `start` to `end` bends through: halfway round between them, the shorter
 * way, its angle from 0 up to 360, and past the midpoint of their rings by `ARC_BULGE`, so it
 * sweeps around the core rather than through it.
 */
export function findBend(start: OrbitalPoint, end: OrbitalPoint): OrbitalPoint {
  const turn = ((end.angle - start.angle + 540) % 360) - 180;
  return {
    angle: (start.angle + turn / 2 + 360) % 360,
    radius: (start.radius + end.radius) / 2 + ARC_BULGE,
  };
}

/** Which side a label hangs from its point: `start` its left, `end` its right, `middle` centred. */
export type OrbitalAlign = "start" | "end" | "middle";

/**
 * Which way a label at `angle` runs from its point: right of the top and bottom, left of them,
 * or centred near them.
 */
export function anchorLabel(angle: number): OrbitalAlign {
  const across = Math.sin((angle * Math.PI) / 180);
  if (Math.abs(across) < 0.2) {
    return "middle";
  }
  return across > 0 ? "start" : "end";
}

/** How many degrees either side of a spoke a ring's label keeps clear of. */
export const SPOKE_MARGIN = 8;

/** The stretch of the rings between two angles in degrees, `start` and `end`, such as an arc's. */
export interface OrbitalSector {
  readonly start: number;
  readonly end: number;
}

/** A stretch of the circle: from `start`, `length` degrees clockwise. */
interface Span {
  readonly start: number;
  readonly length: number;
}

/** How near two gaps' widths may be and still tie. */
const TIE = 1e-6;

/** `angle` brought into 0 up to 360. */
function turnAround(angle: number): number {
  return ((angle % 360) + 360) % 360;
}

/** The span `sector` covers, the shorter way between its ends. */
function findSpan({ start, end }: OrbitalSector): Span {
  const turn = ((end - start + 540) % 360) - 180;
  return { start: turnAround(turn < 0 ? end : start), length: Math.abs(turn) };
}

/** Whether `angle` lies inside `span`, its end not included. */
function isInside(angle: number, span: Span): boolean {
  return turnAround(angle - span.start) < span.length;
}

/**
 * The gaps between `blocked` spans: one from each span's end clear of every span, running to
 * the nearest start clockwise.
 */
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

/** How far `angle` is from the top, either way round. */
function measureFromTop(angle: number): number {
  return Math.min(angle, 360 - angle);
}

/** A gap's middle: its `angle` and the gap's `width`, both in degrees. */
interface Middle {
  readonly width: number;
  readonly angle: number;
}

/** Whether `middle` beats the `best` so far: its gap wider, else nearer the top, else smaller. */
function isBetter(middle: Middle, best: Middle): boolean {
  if (Math.abs(middle.width - best.width) > TIE) {
    return middle.width > best.width;
  }
  const nearer = measureFromTop(middle.angle) - measureFromTop(best.angle);
  return Math.abs(nearer) > TIE ? 0 > nearer : best.angle > middle.angle;
}

/**
 * The angle the rings' labels sit at: the middle of the widest gap clear of every spoke, by
 * `SPOKE_MARGIN` either side of each of `spokeAngles`, and of every one of `arcSectors`, the
 * gap nearest the top on a tie, then the smaller angle; the top with no spokes or no clear gap.
 */
export function findClearAngle(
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

/** The size in pixels of a ring label's font, and each of its characters' width in ems, as
 * `.orbital-ring-label` draws them, uppercase and letter-spaced. */
export const RING_LABEL_FONT_SIZE = 11;
export const RING_LABEL_CHAR_EMS = 0.8;

/** How many pixels either end of a ring's label keeps clear of a spoke or an arc. */
export const RING_LABEL_PAD = 4;

/** The width in pixels `label` takes as a ring's label, estimated from its characters. */
export function measureRingLabel(label: string): number {
  return label.length * RING_LABEL_CHAR_EMS * RING_LABEL_FONT_SIZE;
}

/**
 * How many degrees either side of its middle a ring's `label` reaches, padded by
 * `RING_LABEL_PAD`, drawn straight along a ring `radius` pixels from the core.
 */
export function measureRingLabelAngle(label: string, radius: number): number {
  return (Math.atan2(measureRingLabel(label) / 2 + RING_LABEL_PAD, radius) * 180) / Math.PI;
}

/** How many degrees `angle` is from `span`, 0 inside it. */
function measureFromSpan(angle: number, span: Span): number {
  return isInside(angle, span)
    ? 0
    : Math.min(turnAround(span.start - angle), turnAround(angle - span.start - span.length));
}

/**
 * The rings whose labels fit at `angle` on a drawing whose unit is `unit` pixels: those whose
 * label, its width estimated by `measureRingLabel`, crosses none of `spokeAngles` and none of
 * `arcSectors` on its ring, the rings from the core outward. A label that doesn't fit isn't
 * drawn, so none crosses a spoke when no gap is wide enough; the legend still names its ring.
 */
export function fitRingLabels(
  angle: number,
  spokeAngles: readonly number[],
  arcSectors: readonly OrbitalSector[],
  unit: number,
): OrbitalRing[] {
  const blocked = [
    ...spokeAngles.map((spoke) => ({ start: turnAround(spoke), length: 0 })),
    ...arcSectors.map(findSpan),
  ];
  const clearance = Math.min(Infinity, ...blocked.map((span) => measureFromSpan(angle, span)));
  return ORBITAL_RINGS.filter(
    ({ label, radius }) => measureRingLabelAngle(label, radius * unit) <= clearance,
  ).map(({ ring }) => ring);
}

/** A task as the Landed card lists it: its `id` and its `title`. */
export interface OrbitalTask {
  readonly id: string;
  readonly title: string;
}

/**
 * A spoke: its item `id`, its task's or `LANDED_SPOKE`, its `angle`, its `label`, `#7 token
 * bucket` or `10 landed`, its `note`, `fix` under a fix, the `ring` its task reached, none before
 * Code, the `radius` it reaches, and its task's `outcome`.
 */
export interface OrbitalSpoke {
  readonly id: string;
  readonly angle: number;
  readonly label: string;
  readonly note: string | null;
  readonly ring: OrbitalRing | null;
  readonly radius: number;
  readonly outcome: OrbitalOutcome;
}

/** A running `agent`, on the `spoke` of its task, at its stage's `ring`, at the point `at`. */
export interface OrbitalAgent {
  readonly agent: string;
  readonly spoke: string;
  readonly ring: OrbitalRing;
  readonly at: OrbitalPoint;
}

/**
 * A fix's arc: the `fix`'s task id, from the spoke of the task whose finding it was filed from,
 * `from`, at its Merge pass ring, `start`, to the fix's own spoke, `to`, at its Code ring, `end`.
 */
export interface OrbitalArc {
  readonly fix: string;
  readonly from: string;
  readonly to: string;
  readonly start: OrbitalPoint;
  readonly end: OrbitalPoint;
}

/**
 * The Orbital drawing: the `count` of tasks shown, its `spokes` clockwise from the top, the
 * `agents` on them, the fixes' `arcs`, the tasks `folded` into the landed spoke, in task order,
 * the `items` `j`/`k` step through, the spokes' ids clockwise from the top, and the
 * `ringLabelAngle` the rings' labels sit at, clear of the spokes and arcs.
 */
export interface Orbital {
  readonly count: number;
  readonly spokes: readonly OrbitalSpoke[];
  readonly agents: readonly OrbitalAgent[];
  readonly arcs: readonly OrbitalArc[];
  readonly folded: readonly OrbitalTask[];
  readonly items: readonly string[];
  readonly ringLabelAngle: number;
}

/** The ring each stage reaches: none before Code, Merge pass once done. */
const STATION_RINGS: Readonly<Record<FlowStation, OrbitalRing | null>> = {
  draft: null,
  code: "code",
  checks: "verify",
  land: "verify",
  lenses: "lenses",
  merge: "merge",
  done: "merge",
};

/** The radius of each ring. */
const RADII: Readonly<Record<OrbitalRing, number>> = Object.fromEntries(
  ORBITAL_RINGS.map(({ ring, radius }) => [ring, radius]),
) as Record<OrbitalRing, number>;

/** A shown task and where it stands. */
interface Placed {
  readonly task: TaskState;
  readonly place: FlowPlace;
}

/** A spoke before it's given its angle. */
type Unplaced = Omit<OrbitalSpoke, "angle">;

/** How a task standing at `place` ended up: failed there, landed at Done, else open. */
function findOutcome(place: FlowPlace): OrbitalOutcome {
  if (place.reach === "failed") {
    return "failed";
  }
  return place.station === "done" ? "landed" : "open";
}

/** The radius of `ring`, or the core's before Code. */
function findRadius(ring: OrbitalRing | null): number {
  return ring === null ? CORE_RADIUS : RADII[ring];
}

/** Whether `task` is a fix: of failed checks, or filed from a finding, as `index` has it. */
function isFix(task: TaskState, index: ReviewIndex): boolean {
  return Boolean(task.fixes) || index.filed.has(task.id);
}

/** The spoke of `placed`'s task, as the session's review `index` has it. */
function buildTaskSpoke({ task, place }: Placed, index: ReviewIndex): Unplaced {
  const ring = STATION_RINGS[place.station];
  return {
    id: task.id,
    label: wordFlowItem(task.id, extractTitle(task.task.prompt)),
    note: isFix(task, index) ? FIX_NOTE : null,
    ring,
    radius: findRadius(ring),
    outcome: findOutcome(place),
  };
}

/** The spoke `count` landed tasks fold into, at Merge pass. */
function buildLandedSpoke(count: number): Unplaced {
  return {
    id: LANDED_SPOKE,
    label: `${count} landed`,
    note: null,
    ring: "merge",
    radius: RADII.merge,
    outcome: "landed",
  };
}

/** Whether `placed`'s task landed. */
function isLanded(placed: Placed): boolean {
  return findOutcome(placed.place) === "landed";
}

/**
 * The tasks of `placed` folded into the landed spoke: the landed ones, once there are more than
 * `MAX_SPOKES` and any landed; none otherwise.
 */
function listFolded(placed: readonly Placed[]): readonly Placed[] {
  return placed.length > MAX_SPOKES ? placed.filter(isLanded) : [];
}

/** `spokes` given their angles, evenly around clockwise from the top. */
function placeAround(spokes: readonly Unplaced[]): OrbitalSpoke[] {
  return spokes.map((spoke, at) => ({ ...spoke, angle: (at * 360) / spokes.length }));
}

/** The spokes of `placed`: the landed spoke first, if any `folded`, then a spoke per other task. */
function buildSpokes(
  placed: readonly Placed[],
  folded: ReadonlySet<Placed>,
  index: ReviewIndex,
): OrbitalSpoke[] {
  const kept = placed.filter((each) => !folded.has(each));
  const landed = folded.size > 0 ? [buildLandedSpoke(folded.size)] : [];
  return placeAround([...landed, ...kept.map((each) => buildTaskSpoke(each, index))]);
}

/** The spoke a task is drawn on, by its id: its own, the landed spoke if folded, or none. */
type SpokeOf = (id: string | undefined) => OrbitalSpoke | undefined;

/** Where each task of `placed` is drawn among `spokes`: its own, or the landed spoke if `folded`. */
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

/** The point on `spoke` at `ring`. */
function findPoint(spoke: OrbitalSpoke, ring: OrbitalRing): OrbitalPoint {
  return { angle: spoke.angle, radius: RADII[ring] };
}

/**
 * Where an agent on `task` stands: on the spoke of the task it works on, at the ring that task
 * reached, Code before then; or, on a review task, on the spoke of the task it reviews, at Merge
 * pass for a merge pass and Lenses for a lens; none when that spoke isn't drawn.
 */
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
  return { spoke: reviewed, ring: task.origin === MERGE_PASS_ORIGIN ? "merge" : "lenses" };
}

/** The dots of the agents running on the tasks of `tasks` that `context` names, on their spokes. */
function buildAgents(
  tasks: readonly TaskState[],
  context: FlowContext,
  spokeOf: SpokeOf,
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
            at: findPoint(placed.spoke, placed.ring),
          },
        ];
  });
}

/**
 * The arc of the fix `task`, from the spoke of the task whose finding it was filed from at Merge
 * pass to its own at Code; none when it wasn't filed from a finding, either spoke isn't drawn, or
 * both ends are drawn on the same spoke, as when both folded into the landed spoke.
 */
function buildArc(task: TaskState, index: ReviewIndex, spokeOf: SpokeOf): OrbitalArc | null {
  const from = spokeOf(findIndexedFiledFrom(task.id, index)?.reviewed[0]);
  const to = spokeOf(task.id);
  if (from === undefined || to === undefined || from.id === to.id) {
    return null;
  }
  return {
    fix: task.id,
    from: from.id,
    to: to.id,
    start: findPoint(from, "merge"),
    end: findPoint(to, "code"),
  };
}

/** The stretch of the rings `arc` spans, from its start's angle to its end's. */
export function findArcSector(arc: OrbitalArc): OrbitalSector {
  return { start: arc.start.angle, end: arc.end.angle };
}

/**
 * The Orbital drawing of `flow`'s tasks, the session's: a spoke per Work task its filter kept, in
 * task order evenly around, review tasks drawing none, each reaching the ring of the stage its
 * task reached, as Metro places it from `flow`'s review index and `context`; past `MAX_SPOKES`,
 * the landed ones folded into one spoke at the top; a dot per running agent on its task's spoke;
 * and an arc per fix filed from a finding.
 */
export function buildOrbital({ tasks, kept, index }: FlowTasks, context: FlowContext): Orbital {
  const shown = filterTab(kept, "work");
  const placed = shown.map((task) => ({
    task,
    place: placeTask(task, buildIndexedStrip(task.id, index), context.waitingToMerge),
  }));
  const folded = listFolded(placed);
  // A set, so telling kept from folded stays linear past MAX_SPOKES with most tasks landed.
  const foldedSet = new Set(folded);
  const spokes = buildSpokes(placed, foldedSet, index);
  const spokeOf = mapSpokes(placed, foldedSet, spokes);
  const arcs = shown.flatMap((task) => buildArc(task, index, spokeOf) ?? []);
  return {
    count: shown.length,
    spokes,
    agents: buildAgents(tasks, context, spokeOf),
    arcs,
    folded: folded.map(({ task }) => ({ id: task.id, title: extractTitle(task.task.prompt) })),
    items: spokes.map((spoke) => spoke.id),
    ringLabelAngle: findClearAngle(
      spokes.map((spoke) => spoke.angle),
      arcs.map(findArcSector),
    ),
  };
}

/** What the core reads under `Plan`: the count of tasks shown, `3 tasks`. */
export function wordCoreCount(count: number): string {
  return countNoun(count, "task");
}
