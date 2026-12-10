/**
 * Orbital in 3D, the orrery: Orbital's drawing laid flat on the ground plane in scene units, the
 * plan at the origin, its rings as circles around it, each spoke a tube out to the ring its task
 * reached, the agents as dots on them, fixes' arcs lifting off the ground, and on each reviewed
 * task's spoke end a tower of its lens blocks. Colours are CSS variables, named, for the renderer
 * to read.
 */

import {
  buildIndexedStrip,
  type LensLook,
  type LensSquare,
  type LensStrip,
  type ReviewIndex,
} from "../lensStrip";
import { sampleCircle } from "./framing";
import { cutLabel } from "./metro";
import {
  anchorLabel,
  CORE_LABEL,
  CORE_RADIUS,
  findBend,
  LANDED_SPOKE,
  ORBITAL_RINGS,
  type Orbital,
  type OrbitalAlign,
  type OrbitalPoint,
  type OrbitalRing,
  type OrbitalSpoke,
  wordCoreCount,
} from "./orbital";
import type { Point3 } from "./space3d";
import { ORBITAL_LEGEND_STATES } from "./words";

/** How many scene units Orbital's unit radius is. */
export const ORRERY_SCALE = 10;

/** How tall and wide a lens block of a tower is, and the gap between two. */
export const BLOCK_SIZE = 0.42;
const BLOCK_GAP = 0.06;

/** How high a fix's arc lifts off the ground at its bend. */
export const ARC_LIFT = 1.6;

/** How far above a spoke's end, or its tower's top, its label sits. */
const LABEL_RISE = 0.5;

/** How far past a spoke's end, outward from the core, its label sits, clear of the spokes inside. */
const LABEL_PUSH = 1.2;

/** How far past the Lenses ring the labels of spokes ending inside it sit, clear of the core. */
const LABEL_FLOOR_SPACE = 0.4;

/** How far above the core its label sits, the core a flat ring on the ground. */
const CORE_RISE = 0.3;

/** How far outside its circle a ring's label sits, clear of the core and the ring inside. */
const RING_LABEL_SPACE = 0.4;

/** How many characters of a spoke's label, its `#id` among them, show before it's cut with an ellipsis. */
export const LABEL_CHARS = 26;

/**
 * A spoke label's size as `.l3` draws it: its font's size in pixels, each character's width in
 * ems, and the pixels its padding and border add across, both sides together.
 */
export const LABEL_FONT_SIZE = 11;
export const LABEL_CHAR_EMS = 0.62;
export const LABEL_INSET = 14;

/**
 * The width in pixels of the widest a spoke's label is drawn, cut to `LABEL_CHARS`: how far a
 * label hung from its side reaches past its anchor.
 */
export function measureWidestLabel(): number {
  return LABEL_CHARS * LABEL_CHAR_EMS * LABEL_FONT_SIZE + LABEL_INSET;
}

/**
 * How a spoke's task stands: `waiting` for its first stage, `running` through them, `landed`,
 * `failed` a gate, or `held` by a blocking finding.
 */
export type Orbital3dState = "waiting" | "running" | "landed" | "failed" | "held";

/** The colour variable each state's spoke is drawn in. */
export const STATE_TOKENS: Readonly<Record<Orbital3dState, string>> = {
  waiting: "--fg-faint",
  running: "--running",
  landed: "--ok",
  failed: "--error",
  held: "--warn",
};

/**
 * A state Orbital's legend in 3D lists: the spokes' `state`, its `label`, and the colour variable
 * `token` its spokes are drawn in.
 */
export interface Orbital3dLegendKind {
  readonly state: Orbital3dState;
  readonly token: string;
  readonly label: string;
}

/** The states Orbital's legend in 3D lists, in order, each in its spokes' colour. */
export function listLegendKinds(): readonly Orbital3dLegendKind[] {
  return ORBITAL_LEGEND_STATES.map(({ state, label }) => ({
    state,
    token: STATE_TOKENS[state],
    label,
  }));
}

/** The colour variable each ring is drawn in, as in 2D. */
const RING_TOKENS: Readonly<Record<OrbitalRing, string>> = {
  code: "--role-2",
  verify: "--role-3",
  lenses: "--role-4",
  merge: "--role-1",
};

/** The colour variable a lens block of each look is drawn in, as the strip's squares are. */
const LOOK_TOKENS: Readonly<Record<LensLook, string>> = {
  ok: "--ok",
  find: "--warn",
  block: "--error",
  run: "--running",
  wait: "--border-strong",
  fail: "--error",
};

/**
 * The core, a flat ring on the ground: its label, `Plan · 3 tasks`, pinned `at` above it, and its
 * `radius`, at most half the Code ring's.
 */
export interface Orbital3dCore {
  readonly label: string;
  readonly at: Point3;
  readonly radius: number;
}

/** A ring: a circle on the ground of `radius`, coloured by `token`, its `label` pinned `at`. */
export interface Orbital3dRing {
  readonly ring: OrbitalRing;
  readonly label: string;
  readonly radius: number;
  readonly token: string;
  readonly at: Point3;
}

/**
 * A spoke: its item `id`, its `angle` as in 2D, a tube `from` the core `to` the ring its task
 * reached, its task's `state`, coloured by `token`.
 */
export interface Orbital3dSpoke {
  readonly id: string;
  readonly angle: number;
  readonly from: Point3;
  readonly to: Point3;
  readonly state: Orbital3dState;
  readonly token: string;
}

/** How a label reads: `plain`, an `error`'s, or a `warning`'s. */
export type Orbital3dTone = "plain" | "error" | "warning";

/**
 * The label of the spoke `id`, `#7 token bucket`, its full `title`, pinned `at`, in its `tone`,
 * hung from the side `align` names, the side its spoke's angle faces.
 */
export interface Orbital3dLabel {
  readonly id: string;
  readonly text: string;
  readonly title: string;
  readonly at: Point3;
  readonly tone: Orbital3dTone;
  readonly align: OrbitalAlign;
}

/** A running `agent`'s dot, which pulses, on the `spoke` of its task, `at` its stage's ring. */
export interface Orbital3dDot {
  readonly agent: string;
  readonly spoke: string;
  readonly at: Point3;
}

/** A fix's arc for the task `fix`, through `points`, lifting off the ground between its ends. */
export interface Orbital3dArc {
  readonly fix: string;
  readonly points: readonly Point3[];
}

/** A lens block of a tower: its `letter`, how it `look`s, coloured by `token`, its `centre`. */
export interface Orbital3dBlock {
  readonly letter: string;
  readonly look: LensLook;
  readonly token: string;
  readonly centre: Point3;
}

/** The tower of lens blocks on the end of the spoke `id`, bottom to top in the strip's order. */
export interface Orbital3dTower {
  readonly id: string;
  readonly blocks: readonly Orbital3dBlock[];
}

/** The card of a selected task: its `label`, `#7 token bucket`, its `state` and its `strip`. */
export interface Orbital3dCard {
  readonly label: string;
  readonly state: Orbital3dState;
  readonly strip: LensStrip | null;
}

/**
 * Orbital's orrery: the `core`, the `rings`, a tube per spoke, a `label` per spoke, the agents'
 * `dots`, the fixes' `arcs`, the reviewed tasks' `towers`, each task spoke's `cards`, where a
 * selection of each spoke flies, its `anchors`, the points outlining its content, `outline`,
 * and the `items` `j`/`k` step through, Orbital's own.
 */
export interface Orbital3d {
  readonly core: Orbital3dCore;
  readonly rings: readonly Orbital3dRing[];
  readonly spokes: readonly Orbital3dSpoke[];
  readonly labels: readonly Orbital3dLabel[];
  readonly dots: readonly Orbital3dDot[];
  readonly arcs: readonly Orbital3dArc[];
  readonly towers: readonly Orbital3dTower[];
  readonly cards: ReadonlyMap<string, Orbital3dCard>;
  readonly anchors: ReadonlyMap<string, Point3>;
  readonly outline: readonly Point3[];
  readonly items: readonly string[];
}

/** Each spoke's lens strip, by its task's id. */
export type OrbitalStrips = ReadonlyMap<string, LensStrip>;

/** The radius of the outer ring, and of the Code ring. */
const OUTER_RADIUS = Math.max(...ORBITAL_RINGS.map(({ radius }) => radius));
const CODE_RADIUS = Math.min(...ORBITAL_RINGS.map(({ radius }) => radius));

/** The radius no spoke's label sits inside: just past the Lenses ring. */
const LABEL_FLOOR =
  Math.max(...ORBITAL_RINGS.filter(({ ring }) => ring === "lenses").map(({ radius }) => radius)) +
  LABEL_FLOOR_SPACE / ORRERY_SCALE;

/** Where `point` lands on the ground, `height` above it: angle 0 away from the viewer. */
function placePoint(point: OrbitalPoint, height = 0): Point3 {
  const turn = (point.angle * Math.PI) / 180;
  const radius = point.radius * ORRERY_SCALE;
  return [Math.sin(turn) * radius, height, -Math.cos(turn) * radius];
}

/**
 * How the task of `spoke` stands, its lens `strip` read: failed or landed as it ended, else held
 * while a finding blocks it, else waiting before its first ring and running after.
 */
function findState(spoke: OrbitalSpoke, strip: LensStrip | null): Orbital3dState {
  if (spoke.outcome !== "open") {
    return spoke.outcome;
  }
  if (strip?.blocking === true) {
    return "held";
  }
  return spoke.ring === null ? "waiting" : "running";
}

/** The tone of a label of a spoke in `state`. */
function findTone(state: Orbital3dState): Orbital3dTone {
  if (state === "failed") {
    return "error";
  }
  return state === "held" ? "warning" : "plain";
}

/** The tube of `spoke`, its task in `state`. */
function laySpoke(spoke: OrbitalSpoke, state: Orbital3dState): Orbital3dSpoke {
  return {
    id: spoke.id,
    angle: spoke.angle,
    from: [0, 0, 0],
    to: placePoint(spoke),
    state,
    token: STATE_TOKENS[state],
  };
}

/** The squares of `strip`, bottom to top: its lenses in order, then the merge pass's, if any. */
function listSquares(strip: LensStrip): readonly LensSquare[] {
  return strip.merge === null ? strip.squares : [...strip.squares, strip.merge];
}

/** The top of a tower of `count` blocks. */
function measureTower(count: number): number {
  return count * (BLOCK_SIZE + BLOCK_GAP);
}

/** The tower on `spoke`'s end of `strip`'s squares; none without a strip. */
function layTower(spoke: OrbitalSpoke, strip: LensStrip | null): Orbital3dTower | null {
  if (strip === null) {
    return null;
  }
  return {
    id: spoke.id,
    blocks: listSquares(strip).map((square, at) => ({
      letter: square.letter,
      look: square.look,
      token: LOOK_TOKENS[square.look],
      centre: placePoint(spoke, measureTower(at) + BLOCK_SIZE / 2),
    })),
  };
}

/**
 * The label of `spoke`, in `state`, just past its end, outward along it, but at least past the
 * Lenses ring, so short spokes' labels don't pile round the core; level with the top of the
 * `blocks` of its tower, and hung from the side its angle faces.
 */
function layLabel(spoke: OrbitalSpoke, state: Orbital3dState, blocks: number): Orbital3dLabel {
  const beyond = {
    angle: spoke.angle,
    radius: Math.max(spoke.radius + LABEL_PUSH / ORRERY_SCALE, LABEL_FLOOR),
  };
  return {
    id: spoke.id,
    text: cutLabel(spoke.label, LABEL_CHARS),
    title: spoke.label,
    at: placePoint(beyond, measureTower(blocks) + LABEL_RISE),
    tone: findTone(state),
    align: anchorLabel(spoke.angle),
  };
}

/** The arc from `start` to `end`, through their bend lifted `ARC_LIFT` off the ground. */
function layArc(fix: string, start: OrbitalPoint, end: OrbitalPoint): Orbital3dArc {
  return {
    fix,
    points: [placePoint(start), placePoint(findBend(start, end), ARC_LIFT), placePoint(end)],
  };
}

/**
 * The ring `ring`, labelled just outside it at `angle`, the gap clear of every spoke and fix arc
 * that `findClearAngle` found.
 */
function layRing(
  { ring, label, radius }: (typeof ORBITAL_RINGS)[number],
  angle: number,
): Orbital3dRing {
  return {
    ring,
    label,
    radius: radius * ORRERY_SCALE,
    token: RING_TOKENS[ring],
    at: placePoint({ angle, radius: radius + RING_LABEL_SPACE / ORRERY_SCALE }),
  };
}

/**
 * The points outlining what `orrery` draws: the outer ring and every tower, dot and arc, its
 * labels left out.
 */
export function traceOrrery(orrery: Omit<Orbital3d, "outline">): readonly Point3[] {
  const tops = orrery.towers.flatMap((tower) =>
    tower.blocks.map(({ centre }) => [centre[0], centre[1] + BLOCK_SIZE / 2, centre[2]] as Point3),
  );
  return [
    ...sampleCircle([0, 0, 0], OUTER_RADIUS * ORRERY_SCALE, 1),
    ...orrery.dots.map((dot) => dot.at),
    ...orrery.arcs.flatMap((arc) => arc.points),
    ...tops,
  ];
}

/** A spoke of `orbital` with its task's strip of `strips` and the state they make. */
interface Read {
  readonly spoke: OrbitalSpoke;
  readonly strip: LensStrip | null;
  readonly state: Orbital3dState;
}

/** The spokes of `orbital` read with their strips of `strips`. */
function readSpokes(orbital: Orbital, strips: OrbitalStrips): readonly Read[] {
  return orbital.spokes.map((spoke) => {
    const strip = strips.get(spoke.id) ?? null;
    return { spoke, strip, state: findState(spoke, strip) };
  });
}

/** The card of each spoke of `read` drawn for a task, by its id; the landed spoke has none. */
function listCards(read: readonly Read[]): ReadonlyMap<string, Orbital3dCard> {
  return new Map(
    read
      .filter(({ spoke }) => spoke.id !== LANDED_SPOKE)
      .map(({ spoke, strip, state }) => [spoke.id, { label: spoke.label, state, strip }]),
  );
}

/**
 * Orbital's orrery of `orbital`, Orbital's model, with each spoke's lens strip of `strips`: the
 * core at the origin, a flat ring at most half the Code ring's size, labelled `Plan` and its
 * count; the rings flat on the ground at the 2D radii, labelled just outside them at the model's
 * `ringLabelAngle`, clear of the spokes and arcs; a tube per spoke from the core to the ring its task reached, at its 2D angle,
 * coloured by its task's state; a pulsing dot per agent; each fix's arc lifting off the ground
 * from Merge pass to the fix's Code; a tower of lens blocks, bottom to top in the strip's order,
 * on each reviewed task's spoke end; a label per spoke, at least past the Lenses ring and hung
 * from the side its angle faces; an anchor per spoke; and Orbital's own item
 * order.
 */
export function layoutOrbital3d(orbital: Orbital, strips: OrbitalStrips): Orbital3d {
  const read = readSpokes(orbital, strips);
  const towers = read.flatMap(({ spoke, strip }) => layTower(spoke, strip) ?? []);
  const heights = new Map(towers.map((tower) => [tower.id, tower.blocks.length]));
  const orrery: Omit<Orbital3d, "outline"> = {
    core: {
      label: `${CORE_LABEL} · ${wordCoreCount(orbital.count)}`,
      at: [0, CORE_RISE, 0],
      radius: Math.min(CORE_RADIUS, CODE_RADIUS / 2) * ORRERY_SCALE,
    },
    rings: ORBITAL_RINGS.map((ring) => layRing(ring, orbital.ringLabelAngle)),
    spokes: read.map(({ spoke, state }) => laySpoke(spoke, state)),
    labels: read.map(({ spoke, state }) => layLabel(spoke, state, heights.get(spoke.id) ?? 0)),
    dots: orbital.agents.map(({ agent, spoke, at }) => ({ agent, spoke, at: placePoint(at) })),
    arcs: orbital.arcs.map(({ fix, start, end }) => layArc(fix, start, end)),
    towers,
    cards: listCards(read),
    anchors: new Map(read.map(({ spoke }) => [spoke.id, placePoint(spoke)])),
    items: orbital.items,
  };
  return { ...orrery, outline: traceOrrery(orrery) };
}

/** The lens strip of each spoke of `orbital` drawn for a task reviewed in `index`, by its id. */
export function listOrbitalStrips(orbital: Orbital, index: ReviewIndex): OrbitalStrips {
  return new Map(
    orbital.spokes.flatMap((spoke) => {
      const strip = buildIndexedStrip(spoke.id, index);
      return strip === null ? [] : [[spoke.id, strip] as const];
    }),
  );
}
