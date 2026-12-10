/**
 * Orbital's orrery in Three.js: the core, the rings on the ground, a tube per spoke, the agents'
 * pulsing dots, the fixes' arcs, the lens towers and the labels, from `layoutOrbital3d`'s layout.
 */

import {
  BoxGeometry,
  CatmullRomCurve3,
  Group,
  LineBasicMaterial,
  LineCurve3,
  type LineLoop,
  Mesh,
  type MeshStandardMaterial,
  SphereGeometry,
  TorusGeometry,
  TubeGeometry,
} from "three";
import {
  BLOCK_SIZE,
  type Orbital3d,
  type Orbital3dRing,
  type Orbital3dSpoke,
} from "../../../view/flow/orbital3d";
import {
  drawRing,
  makeLazily,
  makeMaterial,
  makeOnce,
  mapLabels,
  pinLabel,
  pinTaskLabel,
  placeVector,
} from "./parts";
import { makeWhole, type Palette, type SceneContent } from "./stage";

/** The radius of a spoke's tube, and of a fix's arc. */
const SPOKE_RADIUS = 0.09;
const ARC_RADIUS = 0.05;

/** How thick the core's ring is, from its middle to its edge. */
const CORE_THICKNESS = 0.14;

/** The radius of an agent's dot. */
const DOT_RADIUS = 0.3;

/** How many points round each ring is drawn with. */
const RING_POINTS = 128;

/**
 * What an orrery's objects share, each made once on first use however many objects use it: the
 * material of each token's spokes and lens blocks, `solid`, of its spokes faded to an opacity,
 * `faded`, and of its rings, `line`.
 */
interface Shelf {
  readonly solid: (token: string) => MeshStandardMaterial;
  readonly faded: (token: string) => (fade: number) => MeshStandardMaterial;
  readonly line: (token: string) => LineBasicMaterial;
}

/**
 * The shelf of an orrery's objects in the colours of `palette`, each made only once an object
 * uses it, so the stage frees each once and nothing is made unused.
 */
function makeShelf(palette: Palette): Shelf {
  return {
    solid: makeOnce((token) => makeMaterial(palette(token))),
    faded: makeOnce((token) => makeOnce((fade) => makeMaterial(palette(token), { opacity: fade }))),
    line: makeOnce((token) => new LineBasicMaterial({ color: palette(token) })),
  };
}

/** The circle of `ring` on the ground, in its token's material from `shelf`. */
function drawGroundRing(ring: Orbital3dRing, shelf: Shelf): LineLoop {
  return drawRing(
    RING_POINTS,
    (angle) => [ring.radius * Math.sin(angle), 0, ring.radius * Math.cos(angle)],
    shelf.line(ring.token),
  );
}

/** The material of `spoke` from `shelf`: its token's, faded to its fade below full strength. */
function pickSpokeMaterial(spoke: Orbital3dSpoke, shelf: Shelf): MeshStandardMaterial {
  return spoke.fade === 1 ? shelf.solid(spoke.token) : shelf.faded(spoke.token)(spoke.fade);
}

/** The tube of `spoke`, in its material from `shelf`, naming its item for picking. */
function drawSpoke(spoke: Orbital3dSpoke, shelf: Shelf): Mesh {
  const curve = new LineCurve3(placeVector(spoke.from), placeVector(spoke.to));
  const mesh = new Mesh(
    new TubeGeometry(curve, 4, SPOKE_RADIUS, 8),
    pickSpokeMaterial(spoke, shelf),
  );
  mesh.userData.item = spoke.id;
  return mesh;
}

/** The lens blocks of `orrery`'s towers, each in its look's material from `shelf`, naming its spoke's item. */
function drawTowers(orrery: Orbital3d, shelf: Shelf): Mesh[] {
  const blocks = orrery.towers.flatMap((tower) =>
    tower.blocks.map((block) => ({ id: tower.id, block })),
  );
  const shape = makeLazily(() => new BoxGeometry(BLOCK_SIZE, BLOCK_SIZE, BLOCK_SIZE));
  return blocks.map(({ id, block }) => {
    const mesh = new Mesh(shape(), shelf.solid(block.token));
    mesh.position.set(...block.centre);
    mesh.userData.item = id;
    return mesh;
  });
}

/** The agents' dots of `orrery`, in the running colour of `palette`, each to pulse. */
function drawDots(orrery: Orbital3d, palette: Palette): Mesh[] {
  const shape = makeLazily(() => new SphereGeometry(DOT_RADIUS, 16, 12));
  const material = makeLazily(() => makeMaterial(palette("--running"), { glow: 0.8 }));
  return orrery.dots.map((dot) => {
    const mesh = new Mesh(shape(), material());
    mesh.position.set(...dot.at);
    return mesh;
  });
}

/** The fixes' arcs of `orrery`, amber tubes lifting off the ground. */
function drawArcs(orrery: Orbital3d, palette: Palette): Mesh[] {
  const material = makeLazily(() => makeMaterial(palette("--warn"), { glow: 0.5 }));
  return orrery.arcs.map((arc) => {
    const curve = new CatmullRomCurve3(arc.points.map(placeVector));
    return new Mesh(new TubeGeometry(curve, 32, ARC_RADIUS, 8), material());
  });
}

/** The core of `orrery`, a glowing ring lying flat round the origin, in the accent's colour of `palette`. */
function drawCore(orrery: Orbital3d, palette: Palette): Mesh {
  const ring = new Mesh(
    new TorusGeometry(orrery.core.radius, CORE_THICKNESS, 12, 48),
    makeMaterial(palette("--accent"), { glow: 0.6 }),
  );
  ring.rotation.x = Math.PI / 2;
  return ring;
}

/**
 * Orbital's orrery of `orrery` in the colours of `palette`: the core and its label, the rings and
 * theirs, a tube per spoke and the lens towers, picked by double-clicks, the agents' dots, which
 * pulse, the fixes' arcs, and a label per spoke. Each token's solid is made once and shared by the
 * spokes and lens blocks drawn in it, and its line once for the rings.
 */
export function drawOrbitalScene(orrery: Orbital3d, palette: Palette): SceneContent {
  const shelf = makeShelf(palette);
  const spokes = orrery.spokes.map((spoke) => drawSpoke(spoke, shelf));
  const towers = drawTowers(orrery, shelf);
  const dots = drawDots(orrery, palette);
  const labels = orrery.labels.map(pinTaskLabel);
  const root = new Group().add(
    drawCore(orrery, palette),
    pinLabel(orrery.core.label, orrery.core.at, "l3 core"),
    ...orrery.rings.map((ring) => drawGroundRing(ring, shelf)),
    ...orrery.rings.map((ring) => pinLabel(ring.label, ring.at, "l3 plain")),
    ...spokes,
    ...towers,
    ...dots,
    ...drawArcs(orrery, palette),
    ...labels,
  );
  return makeWhole(
    "orbital",
    {
      root,
      picks: [...spokes, ...towers],
      pulses: dots,
      anchors: new Map([...orrery.anchors].map(([id, anchor]) => [id, placeVector(anchor)])),
      labels: mapLabels(orrery.labels, labels),
    },
    orrery.outline,
  );
}
