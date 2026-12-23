import {
  BoxGeometry,
  type BufferGeometry,
  CatmullRomCurve3,
  DoubleSide,
  Group,
  LineBasicMaterial,
  LineCurve3,
  type LineLoop,
  Mesh,
  type MeshStandardMaterial,
  type Object3D,
  OctahedronGeometry,
  PlaneGeometry,
  SphereGeometry,
  Sprite,
  SpriteMaterial,
  type Texture,
  TubeGeometry,
} from "three";
import {
  type Metro3d,
  type Metro3dLabel,
  type Metro3dMarker,
  type Metro3dMarkerKind,
  type Metro3dNow,
  type Metro3dPath,
  type Metro3dStation,
  TICK_LABEL_RISE,
  TICK_RADIUS,
} from "../../../view/flow/metro3d";
import type { Point3 } from "../../../view/flow/space3d";
import type { Summary3d } from "../../../view/flow/summary3d";
import { NOW_LABEL } from "../../../view/flow/words";
import {
  drawRing,
  makeLazily,
  makeMaterial,
  makeOnce,
  pinLabel,
  pinTaskLabel,
  placeVector,
} from "./parts";
import type { Palette, SceneContent, ScenePart, StageAssets } from "./stage";

const TRUNK_RADIUS = 0.14;
const WORK_RADIUS = 0.07;
const REVIEW_RADIUS = 0.05;

const RING_POINTS = 96;

const GLOW_SIZE = 1.6;

const STATION_RADIUS = 0.09;

const NOW_OPACITY = 0.08;

const MARKER_GEOMETRY: Readonly<Record<Metro3dMarkerKind, () => BufferGeometry>> = {
  node: () => new SphereGeometry(0.16, 16, 12),
  head: () => new SphereGeometry(0.2, 16, 12),
  failed: () => new OctahedronGeometry(0.24),
  held: () => new BoxGeometry(0.32, 0.32, 0.32),
};

interface Shelf {
  readonly tube: (token: string) => MeshStandardMaterial;
  readonly marker: (token: string) => MeshStandardMaterial;
  readonly glow: (token: string) => SpriteMaterial;
  readonly shape: (kind: Metro3dMarkerKind) => BufferGeometry;
  readonly dot: () => BufferGeometry;
}

function makeShelf(palette: Palette, glow: Texture): Shelf {
  return {
    tube: makeOnce((token) => makeMaterial(palette(token))),
    marker: makeOnce((token) => makeMaterial(palette(token), { glow: 0.7 })),
    glow: makeOnce(
      (token) => new SpriteMaterial({ map: glow, color: palette(token), depthWrite: false }),
    ),
    shape: makeOnce((kind) => MARKER_GEOMETRY[kind]()),
    dot: makeLazily(() => new SphereGeometry(STATION_RADIUS, 12, 8)),
  };
}

function drawPath(path: Metro3dPath, shelf: Shelf): Mesh {
  const curve = new CatmullRomCurve3(path.points.map(placeVector), false, "catmullrom", 0.2);
  const radius = path.kind === "review" ? REVIEW_RADIUS : WORK_RADIUS;
  const segments = Math.max(24, path.points.length * 24);
  return new Mesh(new TubeGeometry(curve, segments, radius, 10), shelf.tube(path.token));
}

function drawStation(station: Metro3dStation, shelf: Shelf): Mesh {
  const mesh = new Mesh(shelf.dot(), shelf.tube(station.token));
  mesh.position.set(...station.at);
  return mesh;
}

function drawMarker(marker: Metro3dMarker, shelf: Shelf): Object3D[] {
  const mesh = new Mesh(shelf.shape(marker.kind), shelf.marker(marker.token));
  mesh.position.set(...marker.at);
  mesh.userData.item = marker.id;
  if (marker.kind !== "head") {
    return [mesh];
  }
  const sprite = new Sprite(shelf.glow(marker.token));
  sprite.position.set(...marker.at);
  sprite.scale.set(GLOW_SIZE, GLOW_SIZE, 1);
  return [mesh, sprite];
}

function drawTick(at: Point3, material: LineBasicMaterial): LineLoop {
  return drawRing(
    RING_POINTS,
    (angle) => [at[0], TICK_RADIUS * Math.cos(angle), TICK_RADIUS * Math.sin(angle)],
    material,
  );
}

function drawTrunk(tunnel: Metro3d, palette: Palette): ScenePart {
  const curve = new LineCurve3(placeVector(tunnel.trunk.from), placeVector(tunnel.trunk.to));
  const trunk = new Mesh(
    new TubeGeometry(curve, 8, TRUNK_RADIUS, 12),
    makeMaterial(palette("--accent"), { glow: 0.5 }),
  );
  return { root: trunk, picks: [], pulses: [], anchors: new Map(), labels: new Map() };
}

function drawTicks(tunnel: Metro3d, palette: Palette): ScenePart {
  const material = new LineBasicMaterial({ color: palette("--border-strong") });
  const root = new Group().add(
    ...tunnel.ticks.map((tick) => drawTick(tick.at, material)),
    ...tunnel.ticks.map((tick) =>
      pinLabel(tick.label, [tick.at[0], TICK_RADIUS + TICK_LABEL_RISE, 0], "l3 plain"),
    ),
  );
  return { root, picks: [], pulses: [], anchors: new Map(), labels: new Map() };
}

function drawNow(now: Metro3dNow, palette: Palette): ScenePart {
  const plane = new Mesh(
    new PlaneGeometry(now.size, now.size),
    makeMaterial(palette("--accent"), { glow: 0.4, opacity: NOW_OPACITY, side: DoubleSide }),
  );
  plane.position.set(...now.at);
  plane.rotation.y = Math.PI / 2;
  const label = pinLabel(NOW_LABEL, now.label, "l3 plain");
  const root = new Group().add(plane, label);
  return { root, picks: [], pulses: [], anchors: new Map(), labels: new Map() };
}

function drawSummary(summary: Summary3d, shelf: Shelf): ScenePart {
  const marker = new Mesh(shelf.shape("node"), shelf.marker("--ok"));
  marker.position.set(...summary.at);
  marker.userData.item = summary.id;
  const label = pinTaskLabel({
    id: summary.id,
    text: summary.text,
    title: summary.text,
    at: summary.label,
  });
  return {
    root: new Group().add(marker, label),
    picks: [marker],
    pulses: [],
    anchors: new Map([[summary.id, placeVector(summary.at)]]),
    labels: new Map([[summary.id, label.element]]),
  };
}

interface LaidLine {
  readonly paths: readonly Metro3dPath[];
  readonly stations: readonly Metro3dStation[];
  readonly marker: Metro3dMarker;
  readonly label: Metro3dLabel;
}

function collectLines(tunnel: Metro3d): readonly LaidLine[] {
  const labels = new Map(tunnel.labels.map((label) => [label.id, label]));
  return tunnel.markers.map((marker) => ({
    paths: tunnel.paths.filter((path) => path.id === marker.id),
    stations: tunnel.stations.filter((station) => station.id === marker.id),
    marker,
    label: labels.get(marker.id) as Metro3dLabel,
  }));
}

function drawLine(line: LaidLine, shelf: Shelf): ScenePart {
  const marker = drawMarker(line.marker, shelf);
  const label = pinTaskLabel(line.label);
  const root = new Group().add(
    ...line.paths.map((path) => drawPath(path, shelf)),
    ...line.stations.map((station) => drawStation(station, shelf)),
    ...marker,
    label,
  );
  return {
    root,
    picks: marker.slice(0, 1),
    pulses: [],
    anchors: new Map([[line.marker.id, placeVector(line.marker.at)]]),
    labels: new Map([[line.label.id, label.element]]),
  };
}

/**
 * Each line is a part keyed by its id and signed by what it draws, so one line's change redraws
 * only that line.
 */
export function drawMetroScene(
  tunnel: Metro3d,
  palette: Palette,
  assets: StageAssets,
): SceneContent {
  const shelf = makeShelf(palette, assets.glow);
  const lines = collectLines(tunnel).map((line) => ({
    key: `line:${line.marker.id}`,
    sign: JSON.stringify(line),
    draw: () => drawLine(line, shelf),
  }));
  const summary = tunnel.summary;
  const summaries =
    summary === null
      ? []
      : [
          {
            key: "summary",
            sign: JSON.stringify(summary),
            draw: () => drawSummary(summary, shelf),
          },
        ];
  return {
    parts: [
      {
        key: "trunk",
        sign: JSON.stringify(tunnel.trunk),
        draw: () => drawTrunk(tunnel, palette),
      },
      { key: "ticks", sign: JSON.stringify(tunnel.ticks), draw: () => drawTicks(tunnel, palette) },
      { key: "now", sign: JSON.stringify(tunnel.now), draw: () => drawNow(tunnel.now, palette) },
      ...lines,
      ...summaries,
    ],
    outline: tunnel.outline,
  };
}
