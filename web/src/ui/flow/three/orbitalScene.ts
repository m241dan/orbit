/**
 * Orbital's orrery in Three.js: the core, the rings on the ground, a tube per spoke, the agents'
 * pulsing dots, the fixes' arcs, the lens towers and the labels, from `layoutOrbital3d`'s layout.
 */

import {
  BoxGeometry,
  CatmullRomCurve3,
  type Color,
  Group,
  LineBasicMaterial,
  LineCurve3,
  LineLoop,
  Mesh,
  MeshStandardMaterial,
  SphereGeometry,
  TorusGeometry,
  TubeGeometry,
  Vector3,
} from "three";
import { CSS2DObject } from "three/addons/renderers/CSS2DRenderer.js";
import type { Point3 } from "../../../view/flow/metro3d";
import {
  BLOCK_SIZE,
  type Orbital3d,
  type Orbital3dLabel,
  type Orbital3dRing,
  type Orbital3dSpoke,
} from "../../../view/flow/orbital3d";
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

/** The class of a label's element by its tone. */
const TONE_CLASSES: Readonly<Record<Orbital3dLabel["tone"], string>> = {
  plain: "",
  error: " err",
  warning: " warn",
};

/** The vector at `point`. */
function placeVector(point: Point3): Vector3 {
  return new Vector3(...point);
}

/** A material of `colour`, glowing a little as `glow` says. */
function makeMaterial(colour: Color, glow = 0.35): MeshStandardMaterial {
  return new MeshStandardMaterial({
    color: colour,
    emissive: colour,
    emissiveIntensity: glow,
    roughness: 0.5,
    metalness: 0.05,
  });
}

/** The material of each token of `tokens` in the colours of `palette`, made once a token. */
function makeMaterials(
  tokens: readonly string[],
  palette: Palette,
): ReadonlyMap<string, MeshStandardMaterial> {
  return new Map([...new Set(tokens)].map((token) => [token, makeMaterial(palette(token))]));
}

/** The circle of `ring` on the ground, in its colour from `palette`. */
function drawRing(ring: Orbital3dRing, palette: Palette): LineLoop {
  const points = Array.from({ length: RING_POINTS }, (_, step) => {
    const angle = (step / RING_POINTS) * 2 * Math.PI;
    return new Vector3(ring.radius * Math.sin(angle), 0, ring.radius * Math.cos(angle));
  });
  const loop = new LineLoop(undefined, new LineBasicMaterial({ color: palette(ring.token) }));
  loop.geometry.setFromPoints(points);
  return loop;
}

/** The tube of `spoke`, in its token's material of `materials`, naming its item for picking. */
function drawSpoke(
  spoke: Orbital3dSpoke,
  materials: ReadonlyMap<string, MeshStandardMaterial>,
): Mesh {
  const curve = new LineCurve3(placeVector(spoke.from), placeVector(spoke.to));
  const mesh = new Mesh(
    new TubeGeometry(curve, 4, SPOKE_RADIUS, 8),
    materials.get(spoke.token) as MeshStandardMaterial,
  );
  mesh.userData.item = spoke.id;
  return mesh;
}

/** A label reading `text`, its tooltip `title`, of `className`, pinned at `at`. */
function pinLabel(text: string, at: Point3, className: string, title = text): CSS2DObject {
  const element = document.createElement("div");
  element.className = className;
  element.textContent = text;
  element.title = title;
  const pinned = new CSS2DObject(element);
  pinned.position.set(...at);
  return pinned;
}

/** The label of a spoke, `#7 token bucket`, in its tone, named for its item. */
function pinSpokeLabel(label: Orbital3dLabel): CSS2DObject {
  const pinned = pinLabel(label.text, label.at, `l3${TONE_CLASSES[label.tone]}`, label.title);
  pinned.element.dataset.task = label.id;
  return pinned;
}

/** The lens blocks of `orrery`'s towers, each in its look's material, naming its spoke's item. */
function drawTowers(orrery: Orbital3d, palette: Palette): Mesh[] {
  const blocks = orrery.towers.flatMap((tower) =>
    tower.blocks.map((block) => ({ id: tower.id, block })),
  );
  const materials = makeMaterials(
    blocks.map(({ block }) => block.token),
    palette,
  );
  const shape = new BoxGeometry(BLOCK_SIZE, BLOCK_SIZE, BLOCK_SIZE);
  return blocks.map(({ id, block }) => {
    const mesh = new Mesh(shape, materials.get(block.token) as MeshStandardMaterial);
    mesh.position.set(...block.centre);
    mesh.userData.item = id;
    return mesh;
  });
}

/** The agents' dots of `orrery`, in the running colour of `palette`, each to pulse. */
function drawDots(orrery: Orbital3d, palette: Palette): Mesh[] {
  const shape = new SphereGeometry(DOT_RADIUS, 16, 12);
  const material = makeMaterial(palette("--running"), 0.8);
  return orrery.dots.map((dot) => {
    const mesh = new Mesh(shape, material);
    mesh.position.set(...dot.at);
    return mesh;
  });
}

/** The fixes' arcs of `orrery`, amber tubes lifting off the ground. */
function drawArcs(orrery: Orbital3d, palette: Palette): Mesh[] {
  const material = makeMaterial(palette("--warn"), 0.5);
  return orrery.arcs.map((arc) => {
    const curve = new CatmullRomCurve3(arc.points.map(placeVector));
    return new Mesh(new TubeGeometry(curve, 32, ARC_RADIUS, 8), material);
  });
}

/** The core of `orrery`, a glowing ring lying flat round the origin, in the accent's colour of `palette`. */
function drawCore(orrery: Orbital3d, palette: Palette): Mesh {
  const ring = new Mesh(
    new TorusGeometry(orrery.core.radius, CORE_THICKNESS, 12, 48),
    makeMaterial(palette("--accent"), 0.6),
  );
  ring.rotation.x = Math.PI / 2;
  return ring;
}

/**
 * Orbital's orrery of `orrery` in the colours of `palette`: the core and its label, the rings and
 * theirs, a tube per spoke and the lens towers, picked by double-clicks, the agents' dots, which
 * pulse, the fixes' arcs, and a label per spoke.
 */
export function drawOrbitalScene(orrery: Orbital3d, palette: Palette): SceneContent {
  const spokeMaterials = makeMaterials(
    orrery.spokes.map((spoke) => spoke.token),
    palette,
  );
  const spokes = orrery.spokes.map((spoke) => drawSpoke(spoke, spokeMaterials));
  const towers = drawTowers(orrery, palette);
  const dots = drawDots(orrery, palette);
  const labels = orrery.labels.map(pinSpokeLabel);
  const root = new Group().add(
    drawCore(orrery, palette),
    pinLabel(orrery.core.label, orrery.core.at, "l3 core"),
    ...orrery.rings.map((ring) => drawRing(ring, palette)),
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
      labels: new Map(labels.map((label, at) => [orrery.labels[at]?.id as string, label.element])),
    },
    orrery.outline,
  );
}
