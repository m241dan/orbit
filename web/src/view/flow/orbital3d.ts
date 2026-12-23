import {
  buildIndexedStrip,
  type LensLook,
  type LensSquare,
  type LensStrip,
  type ReviewIndex,
} from "../lensStrip";
import { cutText } from "../wording";
import { sampleCircle } from "./framing";
import { ORRERY_LABEL_CHARS } from "./labels";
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

/** Scene units per Orbital unit radius. */
export const ORRERY_SCALE = 10;

export const BLOCK_SIZE = 0.42;
const BLOCK_GAP = 0.06;

export const ARC_LIFT = 1.6;

const LABEL_RISE = 0.5;

const LABEL_PUSH = 1.2;

const LABEL_FLOOR_SPACE = 0.4;

const CORE_RISE = 0.3;

const RING_LABEL_SPACE = 0.4;

export type Orbital3dState = "waiting" | "running" | "landed" | "failed" | "held";

export const STATE_TOKENS: Readonly<Record<Orbital3dState, string>> = {
  waiting: "--fg-faint",
  running: "--running",
  landed: "--ok",
  failed: "--error",
  held: "--warn",
};

export interface Orbital3dLegendKind {
  readonly state: Orbital3dState;
  readonly token: string;
  readonly label: string;
}

export function listLegendKinds(): readonly Orbital3dLegendKind[] {
  return ORBITAL_LEGEND_STATES.map(({ state, label }) => ({
    state,
    token: STATE_TOKENS[state],
    label,
  }));
}

const RING_TOKENS: Readonly<Record<OrbitalRing, string>> = {
  code: "--role-2",
  verify: "--role-3",
  lenses: "--role-4",
  merge: "--role-1",
};

const LOOK_TOKENS: Readonly<Record<LensLook, string>> = {
  ok: "--ok",
  find: "--warn",
  block: "--error",
  run: "--running",
  wait: "--border-strong",
  fail: "--error",
};

export interface Orbital3dCore {
  readonly label: string;
  readonly at: Point3;
  readonly radius: number;
}

export interface Orbital3dRing {
  readonly ring: OrbitalRing;
  readonly label: string;
  readonly radius: number;
  readonly token: string;
  readonly at: Point3;
}

export interface Orbital3dSpoke {
  readonly id: string;
  readonly angle: number;
  readonly from: Point3;
  readonly to: Point3;
  readonly state: Orbital3dState;
  readonly token: string;
  readonly fade: number;
}

export type Orbital3dTone = "plain" | "error" | "warning";

export interface Orbital3dLabel {
  readonly id: string;
  readonly text: string;
  readonly title: string;
  readonly at: Point3;
  readonly tone: Orbital3dTone;
  readonly align: OrbitalAlign;
}

export interface Orbital3dDot {
  readonly agent: string;
  readonly spoke: string;
  readonly at: Point3;
}

export interface Orbital3dArc {
  readonly fix: string;
  readonly points: readonly Point3[];
}

export interface Orbital3dBlock {
  readonly letter: string;
  readonly look: LensLook;
  readonly token: string;
  readonly centre: Point3;
}

export interface Orbital3dTower {
  readonly id: string;
  readonly blocks: readonly Orbital3dBlock[];
}

export interface Orbital3dCard {
  readonly label: string;
  readonly state: Orbital3dState;
  readonly strip: LensStrip | null;
}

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

export type OrbitalStrips = ReadonlyMap<string, LensStrip>;

const OUTER_RADIUS = Math.max(...ORBITAL_RINGS.map(({ radius }) => radius));
const CODE_RADIUS = Math.min(...ORBITAL_RINGS.map(({ radius }) => radius));

const LABEL_FLOOR =
  Math.max(...ORBITAL_RINGS.filter(({ ring }) => ring === "lenses").map(({ radius }) => radius)) +
  LABEL_FLOOR_SPACE / ORRERY_SCALE;

/** Angle 0 points away from the viewer. */
function placePoint(point: OrbitalPoint, height = 0): Point3 {
  const turn = (point.angle * Math.PI) / 180;
  const radius = point.radius * ORRERY_SCALE;
  return [Math.sin(turn) * radius, height, -Math.cos(turn) * radius];
}

function findState(spoke: OrbitalSpoke, strip: LensStrip | null): Orbital3dState {
  if (spoke.outcome !== "open") {
    return spoke.outcome;
  }
  if (strip?.blocking === true) {
    return "held";
  }
  return spoke.ring === null ? "waiting" : "running";
}

function findTone(state: Orbital3dState): Orbital3dTone {
  if (state === "failed") {
    return "error";
  }
  return state === "held" ? "warning" : "plain";
}

function laySpoke(spoke: OrbitalSpoke, state: Orbital3dState): Orbital3dSpoke {
  return {
    id: spoke.id,
    angle: spoke.angle,
    from: [0, 0, 0],
    to: placePoint(spoke),
    state,
    token: STATE_TOKENS[state],
    fade: spoke.fade,
  };
}

function listSquares(strip: LensStrip): readonly LensSquare[] {
  return strip.merge === null ? strip.squares : [...strip.squares, strip.merge];
}

function measureTower(count: number): number {
  return count * (BLOCK_SIZE + BLOCK_GAP);
}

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

function layLabel(spoke: OrbitalSpoke, state: Orbital3dState, blocks: number): Orbital3dLabel {
  const beyond = {
    angle: spoke.angle,
    radius: Math.max(spoke.radius + LABEL_PUSH / ORRERY_SCALE, LABEL_FLOOR),
  };
  return {
    id: spoke.id,
    text: cutText(spoke.label, ORRERY_LABEL_CHARS),
    title: spoke.label,
    at: placePoint(beyond, measureTower(blocks) + LABEL_RISE),
    tone: findTone(state),
    align: anchorLabel(spoke.angle),
  };
}

function layArc(fix: string, start: OrbitalPoint, end: OrbitalPoint): Orbital3dArc {
  return {
    fix,
    points: [placePoint(start), placePoint(findBend(start, end), ARC_LIFT), placePoint(end)],
  };
}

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

interface Read {
  readonly spoke: OrbitalSpoke;
  readonly strip: LensStrip | null;
  readonly state: Orbital3dState;
}

function readSpokes(orbital: Orbital, strips: OrbitalStrips): readonly Read[] {
  return orbital.spokes.map((spoke) => {
    const strip = strips.get(spoke.id) ?? null;
    return { spoke, strip, state: findState(spoke, strip) };
  });
}

function listCards(read: readonly Read[]): ReadonlyMap<string, Orbital3dCard> {
  return new Map(
    read
      .filter(({ spoke }) => spoke.id !== LANDED_SPOKE)
      .map(({ spoke, strip, state }) => [spoke.id, { label: spoke.label, state, strip }]),
  );
}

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

export function listOrbitalStrips(orbital: Orbital, index: ReviewIndex): OrbitalStrips {
  return new Map(
    orbital.spokes.flatMap((spoke) => {
      const strip = buildIndexedStrip(spoke.id, index);
      return strip === null ? [] : [[spoke.id, strip] as const];
    }),
  );
}
