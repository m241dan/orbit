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

const SPOKE_RADIUS = 0.09;
const ARC_RADIUS = 0.05;

const CORE_THICKNESS = 0.14;

const DOT_RADIUS = 0.3;

const RING_POINTS = 128;

interface Shelf {
  readonly solid: (token: string) => MeshStandardMaterial;
  readonly faded: (token: string) => (fade: number) => MeshStandardMaterial;
  readonly line: (token: string) => LineBasicMaterial;
}

function makeShelf(palette: Palette): Shelf {
  return {
    solid: makeOnce((token) => makeMaterial(palette(token))),
    faded: makeOnce((token) => makeOnce((fade) => makeMaterial(palette(token), { opacity: fade }))),
    line: makeOnce((token) => new LineBasicMaterial({ color: palette(token) })),
  };
}

function drawGroundRing(ring: Orbital3dRing, shelf: Shelf): LineLoop {
  return drawRing(
    RING_POINTS,
    (angle) => [ring.radius * Math.sin(angle), 0, ring.radius * Math.cos(angle)],
    shelf.line(ring.token),
  );
}

function pickSpokeMaterial(spoke: Orbital3dSpoke, shelf: Shelf): MeshStandardMaterial {
  return spoke.fade === 1 ? shelf.solid(spoke.token) : shelf.faded(spoke.token)(spoke.fade);
}

function drawSpoke(spoke: Orbital3dSpoke, shelf: Shelf): Mesh {
  const curve = new LineCurve3(placeVector(spoke.from), placeVector(spoke.to));
  const mesh = new Mesh(
    new TubeGeometry(curve, 4, SPOKE_RADIUS, 8),
    pickSpokeMaterial(spoke, shelf),
  );
  mesh.userData.item = spoke.id;
  return mesh;
}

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

function drawDots(orrery: Orbital3d, palette: Palette): Mesh[] {
  const shape = makeLazily(() => new SphereGeometry(DOT_RADIUS, 16, 12));
  const material = makeLazily(() => makeMaterial(palette("--running"), { glow: 0.8 }));
  return orrery.dots.map((dot) => {
    const mesh = new Mesh(shape(), material());
    mesh.position.set(...dot.at);
    return mesh;
  });
}

function drawArcs(orrery: Orbital3d, palette: Palette): Mesh[] {
  const material = makeLazily(() => makeMaterial(palette("--warn"), { glow: 0.5 }));
  return orrery.arcs.map((arc) => {
    const curve = new CatmullRomCurve3(arc.points.map(placeVector));
    return new Mesh(new TubeGeometry(curve, 32, ARC_RADIUS, 8), material());
  });
}

function drawCore(orrery: Orbital3d, palette: Palette): Mesh {
  const ring = new Mesh(
    new TorusGeometry(orrery.core.radius, CORE_THICKNESS, 12, 48),
    makeMaterial(palette("--accent"), { glow: 0.6 }),
  );
  ring.rotation.x = Math.PI / 2;
  return ring;
}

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
