/**
 * Metro's tunnel in Three.js: the trunk, a tube per path, a marker per line's head, glowing where
 * work runs now, the time ticks' rings and the labels, from `layoutMetro3d`'s layout.
 */

import {
  BoxGeometry,
  type BufferGeometry,
  CatmullRomCurve3,
  type Color,
  Group,
  LineBasicMaterial,
  LineCurve3,
  LineLoop,
  Mesh,
  MeshStandardMaterial,
  type Object3D,
  OctahedronGeometry,
  SphereGeometry,
  Sprite,
  SpriteMaterial,
  type Texture,
  TubeGeometry,
  Vector3,
} from "three";
import { CSS2DObject } from "three/addons/renderers/CSS2DRenderer.js";
import {
  type Metro3d,
  type Metro3dLabel,
  type Metro3dMarker,
  type Metro3dMarkerKind,
  type Metro3dPath,
  type Point3,
  TICK_RADIUS,
} from "../../../view/flow/metro3d";
import type { Palette, SceneContent, StageAssets } from "./stage";

/** The radius of the trunk, of a work or fix tube, and of a review tube. */
const TRUNK_RADIUS = 0.14;
const WORK_RADIUS = 0.07;
const REVIEW_RADIUS = 0.05;

/** How many points round each ring is drawn with. */
const RING_POINTS = 96;

/** How wide a glow is. */
const GLOW_SIZE = 1.6;

/** The geometry of each kind of marker. */
const MARKER_GEOMETRY: Readonly<Record<Metro3dMarkerKind, () => BufferGeometry>> = {
  node: () => new SphereGeometry(0.16, 16, 12),
  head: () => new SphereGeometry(0.2, 16, 12),
  failed: () => new OctahedronGeometry(0.24),
  held: () => new BoxGeometry(0.32, 0.32, 0.32),
};

/** The class of a label's element by its tone. */
const TONE_CLASSES: Readonly<Record<Metro3dLabel["tone"], string>> = {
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

/**
 * What a scene's objects share, each made once however many objects use it: the material of each
 * token's tubes, `tubes`, and of its markers, `markers`, the glow of each token, `glows`, and the
 * geometry of each kind of marker, `shapes`.
 */
interface Shelf {
  readonly tubes: ReadonlyMap<string, MeshStandardMaterial>;
  readonly markers: ReadonlyMap<string, MeshStandardMaterial>;
  readonly glows: ReadonlyMap<string, SpriteMaterial>;
  readonly shapes: ReadonlyMap<Metro3dMarkerKind, BufferGeometry>;
}

/** What `make` makes of each of `keys`, once a key, by its key. */
function makeEach<K, V>(keys: readonly K[], make: (key: K) => V): ReadonlyMap<K, V> {
  return new Map([...new Set(keys)].map((key) => [key, make(key)]));
}

/** The shelf of `tunnel`'s objects in the colours of `palette`, its glows drawn with `glow`. */
function makeShelf(tunnel: Metro3d, palette: Palette, glow: Texture): Shelf {
  const heads = tunnel.markers.filter((marker) => marker.kind === "head");
  return {
    tubes: makeEach(
      tunnel.paths.map((path) => path.token),
      (token) => makeMaterial(palette(token)),
    ),
    markers: makeEach(
      tunnel.markers.map((marker) => marker.token),
      (token) => makeMaterial(palette(token), 0.7),
    ),
    glows: makeEach(
      heads.map((marker) => marker.token),
      (token) => new SpriteMaterial({ map: glow, color: palette(token), depthWrite: false }),
    ),
    shapes: makeEach(
      tunnel.markers.map((marker) => marker.kind),
      (kind) => MARKER_GEOMETRY[kind](),
    ),
  };
}

/** The tube of `path`, in its token's material from `shelf`. */
function drawPath(path: Metro3dPath, shelf: Shelf): Mesh {
  const curve = new CatmullRomCurve3(path.points.map(placeVector), false, "catmullrom", 0.2);
  const radius = path.kind === "review" ? REVIEW_RADIUS : WORK_RADIUS;
  const segments = Math.max(24, path.points.length * 24);
  return new Mesh(
    new TubeGeometry(curve, segments, radius, 10),
    shelf.tubes.get(path.token) as MeshStandardMaterial,
  );
}

/** The marker of `marker`, naming its item for picking, with a glow where work runs now. */
function drawMarker(marker: Metro3dMarker, shelf: Shelf): Object3D[] {
  const mesh = new Mesh(
    shelf.shapes.get(marker.kind) as BufferGeometry,
    shelf.markers.get(marker.token) as MeshStandardMaterial,
  );
  mesh.position.set(...marker.at);
  mesh.userData.item = marker.id;
  if (marker.kind !== "head") {
    return [mesh];
  }
  const sprite = new Sprite(shelf.glows.get(marker.token) as SpriteMaterial);
  sprite.position.set(...marker.at);
  sprite.scale.set(GLOW_SIZE, GLOW_SIZE, 1);
  return [mesh, sprite];
}

/** The ring of a time tick at `at`, around both lanes, in `material`. */
function drawTick(at: Point3, material: LineBasicMaterial): LineLoop {
  const points = Array.from({ length: RING_POINTS }, (_, step) => {
    const angle = (step / RING_POINTS) * 2 * Math.PI;
    return new Vector3(at[0], TICK_RADIUS * Math.cos(angle), TICK_RADIUS * Math.sin(angle));
  });
  const ring = new LineLoop(undefined, material);
  ring.geometry.setFromPoints(points);
  return ring;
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

/** The label of a line, `#7 token bucket`, in its tone, named for its item. */
function pinLineLabel(label: Metro3dLabel): CSS2DObject {
  const pinned = pinLabel(label.text, label.at, `l3${TONE_CLASSES[label.tone]}`, label.title);
  pinned.element.dataset.task = label.id;
  return pinned;
}

/** The trunk of `tunnel`, along the time axis, in the accent's colour from `palette`. */
function drawTrunk(tunnel: Metro3d, palette: Palette): Mesh {
  const curve = new LineCurve3(placeVector(tunnel.trunk.from), placeVector(tunnel.trunk.to));
  return new Mesh(
    new TubeGeometry(curve, 8, TRUNK_RADIUS, 12),
    makeMaterial(palette("--accent"), 0.5),
  );
}

/**
 * Metro's tunnel of `tunnel` in the colours of `palette`: the trunk, the ticks, a tube per path, a
 * marker per line, picked by double-clicks, and a label per line and tick, its glows drawn with
 * `assets`' texture. Each token's materials, and each kind of marker's geometry, are made once and
 * shared by every object using them.
 */
export function drawMetroScene(
  tunnel: Metro3d,
  palette: Palette,
  assets: StageAssets,
): SceneContent {
  const shelf = makeShelf(tunnel, palette, assets.glow);
  const markers = tunnel.markers.map((marker) => drawMarker(marker, shelf));
  const labels = tunnel.labels.map(pinLineLabel);
  const tickMaterial = new LineBasicMaterial({ color: palette("--border-strong") });
  const root = new Group().add(
    drawTrunk(tunnel, palette),
    ...tunnel.ticks.map((tick) => drawTick(tick.at, tickMaterial)),
    ...tunnel.ticks.map((tick) =>
      pinLabel(tick.label, [tick.at[0], TICK_RADIUS + 0.3, 0], "l3 plain"),
    ),
    ...tunnel.paths.map((path) => drawPath(path, shelf)),
    ...markers.flat(),
    ...labels,
  );
  const trunkLength = tunnel.trunk.to[0] - tunnel.trunk.from[0];
  return {
    root,
    picks: markers.map(([mesh]) => mesh as Object3D),
    pulses: [],
    anchors: new Map(tunnel.markers.map((marker) => [marker.id, placeVector(marker.at)])),
    labels: new Map(labels.map((label, at) => [tunnel.labels[at]?.id as string, label.element])),
    centre: placeVector(tunnel.centre),
    reach: trunkLength,
  };
}
