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
import { countNoun, cutText } from "../wording";
import type { FlowContext, FlowTasks } from "./filters";
import type { AreaSize, ViewBox } from "./framing";
import { FLAT_LABEL_FONT, measureLabelWidth, ORBITAL_LABEL_CHARS, RING_LABEL_FONT } from "./labels";
import { type FlowPlace, type FlowStation, placeTask } from "./stages";
import {
  type FlowWindow,
  fadeByAge,
  findTaskAge,
  LIVE_WINDOW,
  listHistory,
  readTime,
} from "./window";
import { wordFlowItem, wordLandedEarlier } from "./words";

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

/** How many pixels either end of a ring's label keeps clear of a spoke or an arc. */
export const RING_LABEL_PAD = 4;

/** The width in pixels `label` takes as a ring's label, estimated from its characters. */
export function measureRingLabel(label: string): number {
  return measureLabelWidth(label.length, RING_LABEL_FONT);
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
 * Code, the `radius` it reaches, its task's `outcome`, and its `fade`, how strongly it's drawn: 1
 * in flight and in Session, fainter as Live's recent work ages.
 */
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

/**
 * The least share of the Merge pass ring's radius a recent landed spoke shrinks to as it fades,
 * so its node stays clear of the core and still reads as landed.
 */
export const LANDED_LEAST_SHARE = 0.5;

/**
 * The radius a spoke reaching `ring` with `outcome` reaches, drawn as strongly as `fade`: a
 * landed spoke's shortened by its fade, never below `LANDED_LEAST_SHARE` of its ring's; any
 * other's its ring's.
 */
function measureReach(ring: OrbitalRing | null, outcome: OrbitalOutcome, fade: number): number {
  const radius = findRadius(ring);
  return outcome === "landed" ? radius * Math.max(fade, LANDED_LEAST_SHARE) : radius;
}

/** How strongly `placed`'s spoke is drawn in `window` at `now`: faded with age if it's Live's recent work. */
function fadeSpoke({ task, place }: Placed, window: FlowWindow, now: number): number {
  return window === "live" && findTaskAge(task, place, now) === "recent" ? fadeByAge(task, now) : 1;
}

/** The spoke of `placed`'s task, as the session's review `index` has it, drawn as strongly as `fade`. */
function buildTaskSpoke(placed: Placed, index: ReviewIndex, fade: number): Unplaced {
  const { task, place } = placed;
  const ring = STATION_RINGS[place.station];
  const outcome = findOutcome(place);
  return {
    id: task.id,
    label: wordFlowItem(task.id, extractTitle(task.task.prompt)),
    note: isFix(task, index) ? FIX_NOTE : null,
    ring,
    radius: measureReach(ring, outcome, fade),
    outcome,
    fade,
  };
}

/** The tasks folded into the landed spoke, and whether any landed before Live's window. */
interface Folded {
  readonly tasks: ReadonlySet<Placed>;
  readonly earlier: boolean;
}

/**
 * The spoke `folded`'s tasks fold into, at Merge pass: `10 landed`, or `10 landed earlier` once
 * any landed before Live's window.
 */
function buildLandedSpoke({ tasks, earlier }: Folded): Unplaced {
  return {
    id: LANDED_SPOKE,
    label: earlier ? wordLandedEarlier(tasks.size) : `${tasks.size} landed`,
    note: null,
    ring: "merge",
    radius: RADII.merge,
    outcome: "landed",
    fade: 1,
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

/**
 * The tasks of `placed` folded into the landed spoke in `window` at `now`: in Live, those that
 * landed and whose work is history, whatever their count, failed ones keeping their spokes; then,
 * of the rest, those `listFolded` folds; in Session, those `listFolded` folds.
 */
function foldPlaced(placed: readonly Placed[], window: FlowWindow, now: number): Folded {
  const history = new Set(window === "live" ? listHistory(placed, now) : []);
  // A set, so telling kept from folded stays linear past MAX_SPOKES with most tasks landed.
  const capped = new Set(listFolded(placed.filter((each) => !history.has(each))));
  return {
    tasks: new Set(placed.filter((each) => history.has(each) || capped.has(each))),
    earlier: history.size > 0,
  };
}

/** `spokes` given their angles, evenly around clockwise from the top. */
function placeAround(spokes: readonly Unplaced[]): OrbitalSpoke[] {
  return spokes.map((spoke, at) => ({ ...spoke, angle: (at * 360) / spokes.length }));
}

/** Where Live's dial ends, in degrees clockwise from the top: the landed spoke and the oldest starts sit there. */
export const DIAL_END = 330;

/** The least gap Live keeps between spokes, in degrees. */
export const LEAST_GAP = 8;

/** How far before the top Live's unstarted tasks reach at most, in degrees. */
const UNSTARTED_SPAN = 90;

/** A spoke before it's given its angle, and when its task started, none before it has. */
interface Timed {
  readonly spoke: Unplaced;
  readonly started: number | null;
}

/**
 * `spokes`, the unstarted tasks' in task order, given their angles just before the top, a least
 * gap apart, the newest nearest the top, the gap narrowed so they stay within `UNSTARTED_SPAN`.
 */
function placeUnstarted(spokes: readonly Unplaced[]): OrbitalSpoke[] {
  const step = Math.min(LEAST_GAP, UNSTARTED_SPAN / (spokes.length + 1));
  return spokes.map((spoke, at) => ({ ...spoke, angle: 360 - step * (spokes.length - at) }));
}

/**
 * `ideals`, angles in order clockwise, each pushed clockwise to keep a least gap from the one
 * before, and none past `limit`: those the push would carry past it stack back from it, the gap
 * narrowed evenly when even that can't fit them all.
 */
function keepApart(ideals: readonly number[], limit: number): number[] {
  const gap = Math.min(LEAST_GAP, limit / Math.max(1, ideals.length - 1));
  // Each pushed angle is the farthest any earlier ideal reaches with a gap per step since it.
  const lifted = ideals.map((ideal, at) => ideal - gap * at);
  return lifted.map((_, at) =>
    Math.min(
      gap * at + Math.max(...lifted.slice(0, at + 1)),
      limit - gap * (ideals.length - 1 - at),
    ),
  );
}

/** The angle a start at `started` takes at `now`: its age over `LIVE_WINDOW` of the way to `DIAL_END`, none past `limit`. */
function placeStart(started: number, limit: number, now: number): number {
  return Math.min(keepBetween((now - started) / LIVE_WINDOW, 0, 1) * DIAL_END, limit);
}

/**
 * `timed`'s started spokes given their angles at `now`, up to `limit`: each its start's age over
 * `LIVE_WINDOW` of the way round to `DIAL_END`, a start older than the window at the end, ordered
 * by start, the newest at the top, the newer task first on a tie, then spaced apart.
 */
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

/**
 * `timed`'s spokes and the `landed` spoke, if any, given their angles in Live at `now`, clockwise
 * from the top: the started ones by start, the landed spoke at the dial's end, short of the
 * unstarted ones, which sit just before the top. A new task starts at the top, so the others
 * keep their angles.
 */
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

/**
 * The spokes of `placed` in `window` at `now`: in Session, the landed spoke first, if any
 * `folded`, then a spoke per other task, evenly around; in Live, placed by start, each spoke
 * faded with its work's age.
 */
function buildSpokes(
  placed: readonly Placed[],
  folded: Folded,
  index: ReviewIndex,
  { window, now }: { readonly window: FlowWindow; readonly now: number },
): OrbitalSpoke[] {
  const timed = placed
    .filter((each) => !folded.tasks.has(each))
    .map((each) => ({
      spoke: buildTaskSpoke(each, index, fadeSpoke(each, window, now)),
      started: readTime(each.task.started_at),
    }));
  const landed = folded.tasks.size > 0 ? buildLandedSpoke(folded) : null;
  if (window === "live") {
    return placeByStart(timed, landed, now);
  }
  return placeAround([...(landed === null ? [] : [landed]), ...timed.map(({ spoke }) => spoke)]);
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

/**
 * The point on `spoke` at `ring`, along its own reach: at its node for the ring it reached, and
 * otherwise at the ring's radius shortened as the spoke is, so a recent landed spoke's stations
 * shrink with its line while a full-length spoke's sit on their rings.
 */
function findPoint(spoke: OrbitalSpoke, ring: OrbitalRing): OrbitalPoint {
  if (ring === spoke.ring) {
    return { angle: spoke.angle, radius: spoke.radius };
  }
  const share = spoke.radius / findRadius(spoke.ring);
  return { angle: spoke.angle, radius: RADII[ring] * share };
}

/** A ring a spoke has passed, `ring`, and the point `at` its station sits on the spoke. */
export interface OrbitalPass {
  readonly ring: OrbitalRing;
  readonly at: OrbitalPoint;
}

/**
 * The rings `spoke` has passed, from Code out to the ring it reached, each at its station along
 * the spoke's reach, the last at its node; none before Code.
 */
export function listPasses(spoke: OrbitalSpoke): OrbitalPass[] {
  const reached = ORBITAL_RINGS.findIndex((each) => each.ring === spoke.ring);
  return ORBITAL_RINGS.slice(0, reached + 1).map(({ ring }) => ({
    ring,
    at: findPoint(spoke, ring),
  }));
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
 * and an arc per fix filed from a finding. In Live, the `window`, the tasks whose work is history at
 * `now` fold into the landed spoke too, whatever their count, and it reads `<n> landed earlier`;
 * the spokes sit by start round the dial, the landed spoke at its end, and recent work fades, a
 * landed spoke shortening as it does.
 */
export function buildOrbital(
  { tasks, kept, index }: FlowTasks,
  context: FlowContext,
  window: FlowWindow = "session",
  now = 0,
): Orbital {
  const shown = filterTab(kept, "work");
  const placed = shown.map((task) => ({
    task,
    place: placeTask(task, buildIndexedStrip(task.id, index), context.waitingToMerge),
  }));
  const folded = foldPlaced(placed, window, now);
  const spokes = buildSpokes(placed, folded, index, { window, now });
  const spokeOf = mapSpokes(placed, folded.tasks, spokes);
  const arcs = shown.flatMap((task) => buildArc(task, index, spokeOf) ?? []);
  return {
    count: shown.length,
    spokes,
    agents: buildAgents(tasks, context, spokeOf),
    arcs,
    folded: [...folded.tasks].map(({ task }) => ({
      id: task.id,
      title: extractTitle(task.task.prompt),
    })),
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

/** The radius of the outer ring. */
export const OUTER_RADIUS = Math.max(...ORBITAL_RINGS.map(({ radius }) => radius));

/** How far past the outer ring a spoke's guide runs, as a share of the unit, and its label sits, in pixels. */
export const GUIDE_OVERRUN = 0.06;
export const LABEL_GAP = 14;

/** The smallest the outer ring's unit radius gets, however small the area. */
export const MIN_RADIUS = 80;

/**
 * A spoke label's estimated size in pixels: the line's height, how far its top sits above its
 * point and how much a note under it adds.
 */
const LABEL_HEIGHT = 12;
const LABEL_RISE = 8;
const NOTE_HEIGHT = 14;

/** The legend's inset from the area's left and bottom edges, its row height and its width. */
export const LEGEND_INSET = 24;
export const LEGEND_ROW = 18;
const LEGEND_WIDTH = 290;

/** How near two units may be before the search for the largest stops. */
const UNIT_PRECISION = 0.25;

/** How the drawing lands on its area: its centre, `cx` and `cy`, and its `unit` radius, in pixels. */
export interface OrbitalScale {
  readonly cx: number;
  readonly cy: number;
  readonly unit: number;
}

/** What a spoke's label box depends on: its angle, its label and its note. */
export type LabelledSpoke = Pick<OrbitalSpoke, "angle" | "label" | "note">;

/** The baseline of the legend's head in an area `height` tall: its rows and the arc's line above the inset. */
export function placeLegend(height: number): number {
  return height - LEGEND_INSET - (ORBITAL_RINGS.length + 2) * LEGEND_ROW;
}

/** The box the legend takes in an area `height` tall, from its head's top to the inset. */
export function findLegendBox(height: number): ViewBox {
  return {
    left: LEGEND_INSET,
    top: placeLegend(height) - LABEL_HEIGHT,
    right: LEGEND_INSET + LEGEND_WIDTH,
    bottom: height - LEGEND_INSET,
  };
}

/** How far left of its point a box `width` wide hung by `anchor` starts. */
function measureHang(width: number, anchor: OrbitalAlign): number {
  if (anchor === "start") {
    return 0;
  }
  return anchor === "end" ? width : width / 2;
}

/** Where a spoke's label is drawn: its point's `x`, its text's and its note's baselines, and its anchor. */
export interface SpokeLabelPlace {
  readonly x: number;
  readonly y: number;
  readonly noteY: number | null;
  readonly anchor: OrbitalAlign;
}

/** The point a label hangs from at `angle` with the drawing's centre at the origin and its unit `unit`. */
function placeLabelPoint(angle: number, unit: number): { readonly x: number; readonly y: number } {
  const turn = (angle * Math.PI) / 180;
  const reach = (OUTER_RADIUS + GUIDE_OVERRUN) * unit + LABEL_GAP;
  return { x: Math.sin(turn) * reach, y: -Math.cos(turn) * reach };
}

/**
 * Where `spoke`'s label is drawn under `scale`: `LABEL_GAP` past its guide, its text's baseline
 * `LABEL_RISE` short of its 12px line's foot, and its note's baseline a `NOTE_HEIGHT` line under
 * that, or none without a note.
 */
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

/**
 * The box `spoke`'s label takes with the drawing's centre at the origin and its unit `unit`: its
 * cut text, about 7px a character and 12px high, hung from its point by its anchor, and its note
 * under it, as `placeSpokeLabel` draws them.
 */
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

/** `box` moved `x` across and `y` down. */
function moveBox(box: ViewBox, x: number, y: number): ViewBox {
  return { left: box.left + x, top: box.top + y, right: box.right + x, bottom: box.bottom + y };
}

/** The boxes the labels of `spokes` take under `scale`, in the area's pixels. */
export function measureLabelBoxes(
  spokes: readonly LabelledSpoke[],
  scale: OrbitalScale,
): ViewBox[] {
  return spokes.map((spoke) => moveBox(measureLabelBox(spoke, scale.unit), scale.cx, scale.cy));
}

/** The box the spokes' guides take with the drawing's centre at the origin and its unit `unit`. */
function measureGuideBox(unit: number): ViewBox {
  const reach = (OUTER_RADIUS + GUIDE_OVERRUN) * unit;
  return { left: -reach, top: -reach, right: reach, bottom: reach };
}

/** Whether `box`, measured with its centre at the origin, lies inside an area of `size` from `cx`, `cy`. */
function isWithinAt(box: ViewBox, size: AreaSize, cx: number, cy: number): boolean {
  return (
    box.left + cx >= 0 &&
    box.top + cy >= 0 &&
    box.right + cx <= size.width &&
    box.bottom + cy <= size.height
  );
}

/** Whether `box`, measured with its centre at the origin, overlaps `legend`, more than touching, from `cx`, `cy`. */
function isOverlappingAt(box: ViewBox, legend: ViewBox, cx: number, cy: number): boolean {
  return (
    box.left + cx < legend.right &&
    legend.left < box.right + cx &&
    box.top + cy < legend.bottom &&
    legend.top < box.bottom + cy
  );
}

/**
 * Whether every box of `kept`, each measured with its centre at the origin, lies inside an area
 * of `size` from `cx`, `cy`, and every box of `labels` clear of `legend`. It sums as moving the
 * boxes would, so each stop the edges give is judged as the boxes drawn there are, without
 * building them.
 */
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

/** `value` brought between `least` and `most`. */
function keepBetween(value: number, least: number, most: number): number {
  return Math.min(most, Math.max(least, value));
}

/**
 * The positions along one axis worth trying for the centre, between `least` and `most`: those
 * ends, the area's middle `middle`, and every edge where a label's box would meet the legend.
 */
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

/**
 * Where the drawing's centre may go at unit `unit` so that its guides and every label of `spokes`
 * lie inside an area of `size`, the labels clear of `legend`: the clear spot nearest the area's
 * middle, the first across and then down among those equally near, or none when no spot is
 * clear. Each box keeps the centre within a band, none at all when the bands miss on an axis, and
 * the legend shuts a rectangle of centres per label, so a clear spot, if any, lies where those
 * bands' and rectangles' edges cross. The spots are tried nearest first, so the first clear one
 * ends the search, at once where the middle is clear.
 */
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

/** Where the drawing's centre may go at a unit, so that it fits its area; none where it can't. */
type UnitFit = (unit: number) => OrbitalScale | null;

/** The largest scale `fitUnit` clears, its unit from `least`'s, clear, up to `most`, not clear. */
function searchUnit(fitUnit: UnitFit, least: OrbitalScale, most: number): OrbitalScale {
  if (most - least.unit <= UNIT_PRECISION) {
    return least;
  }
  const middle = (least.unit + most) / 2;
  const scale = fitUnit(middle);
  return scale === null ? searchUnit(fitUnit, least, middle) : searchUnit(fitUnit, scale, most);
}

/**
 * How the drawing lands on an area of `size`: the largest unit, not below `MIN_RADIUS`, at
 * which its guides and every label of `spokes` lie inside the area, the labels clear of the
 * `legend`'s box, its centre moved off the middle only where that allows a larger unit. When
 * even the least unit can't clear them, the drawing is centred at that unit.
 */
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
