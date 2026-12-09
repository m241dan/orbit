/**
 * Trace's skyline in Three.js: a block per span, outlined on the path to the hold lifting, the
 * path's glowing wire across their roofs, the time ticks, the `now` plane, the task groups' labels
 * and the `merges held` markers, from `layoutTrace3d`'s layout.
 */

import {
  BoxGeometry,
  type Color,
  DoubleSide,
  EdgesGeometry,
  Group,
  Line,
  LineBasicMaterial,
  LineCurve3,
  LineSegments,
  Mesh,
  MeshStandardMaterial,
  type Object3D,
  PlaneGeometry,
  TubeGeometry,
  Vector3,
} from "three";
import { CSS2DObject } from "three/addons/renderers/CSS2DRenderer.js";
import type { Point3 } from "../../../view/flow/metro3d";
import type {
  Trace3d,
  Trace3dBlock,
  Trace3dLabel,
  Trace3dNow,
  Trace3dTick,
} from "../../../view/flow/trace3d";
import { MERGES_HELD, NOW_LABEL } from "../../../view/flow/words";
import type { Palette, SceneContent } from "./stage";

/** The radius of the path's wire. */
const WIRE_RADIUS = 0.05;

/** How far past the first and last rows a tick's line runs. */
const TICK_OVERHANG = 0.75;

/** How see-through the `now` plane is. */
const NOW_OPACITY = 0.08;

/** The vector at `point`. */
function placeVector(point: Point3): Vector3 {
  return new Vector3(...point);
}

/** A material of `colour`, glowing as `glow` says, see-through as `opacity` says. */
function makeMaterial(colour: Color, glow = 0.25, opacity = 1): MeshStandardMaterial {
  return new MeshStandardMaterial({
    color: colour,
    emissive: colour,
    emissiveIntensity: glow,
    roughness: 0.5,
    metalness: 0.05,
    transparent: opacity !== 1,
    opacity,
    side: DoubleSide,
  });
}

/** The block of `block`, naming its task for picking, outlined in `outline` on the path. */
function drawBlock(block: Trace3dBlock, palette: Palette, outline: Color): Mesh {
  const mesh = new Mesh(new BoxGeometry(...block.size), makeMaterial(palette(block.token)));
  mesh.position.set(...block.centre);
  mesh.userData.item = block.task;
  if (block.mark === "path") {
    mesh.add(
      new LineSegments(new EdgesGeometry(mesh.geometry), new LineBasicMaterial({ color: outline })),
    );
  }
  return mesh;
}

/** The path's glowing wire through `points`, a straight tube between each and the next. */
function drawWire(points: readonly Point3[], colour: Color): Mesh[] {
  return points.slice(1).map((point, at) => {
    const segment = new LineCurve3(placeVector(points[at] as Point3), placeVector(point));
    return new Mesh(new TubeGeometry(segment, 4, WIRE_RADIUS, 8), makeMaterial(colour, 0.9));
  });
}

/** The line of a time tick at `tick`, across the rows back to `depth`, in `colour`. */
function drawTick(tick: Trace3dTick, depth: number, colour: Color): Line {
  const line = new Line(undefined, new LineBasicMaterial({ color: colour }));
  line.geometry.setFromPoints([
    new Vector3(tick.at[0], 0, -TICK_OVERHANG),
    new Vector3(tick.at[0], 0, depth + TICK_OVERHANG),
  ]);
  return line;
}

/** The `now` plane of `now`, standing across the rows, in `colour`. */
function drawNow(now: Trace3dNow, colour: Color): Mesh {
  const plane = new Mesh(
    new PlaneGeometry(now.width, now.height),
    makeMaterial(colour, 0.4, NOW_OPACITY),
  );
  plane.position.set(now.at[0], now.height / 2, now.at[2]);
  plane.rotation.y = Math.PI / 2;
  return plane;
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

/** The label of a task group, `#7`, named for its item. */
function pinGroupLabel(label: Trace3dLabel): CSS2DObject {
  const pinned = pinLabel(label.text, label.at, "l3", label.title);
  pinned.element.dataset.task = label.id;
  return pinned;
}

/** The `now` plane and its label, of `now`, if any, in `colour`. */
function drawNowParts(now: Trace3dNow | null, colour: Color): Object3D[] {
  if (now === null) {
    return [];
  }
  return [
    drawNow(now, colour),
    pinLabel(NOW_LABEL, [now.at[0], now.height, now.at[2]], "l3 plain"),
  ];
}

/** Where each block's task first sits in `skyline`, by its id. */
function placeAnchors(skyline: Trace3d): ReadonlyMap<string, Vector3> {
  return new Map(
    [...skyline.blocks].reverse().map((block) => [block.task, placeVector(block.centre)]),
  );
}

/**
 * Trace's skyline of `skyline` in the colours of `palette`: a block per span, picked by
 * double-clicks, the path's wire, the ticks, the `now` plane, and the labels of each task group,
 * tick and `merges held` marker.
 */
export function drawTraceScene(skyline: Trace3d, palette: Palette): SceneContent {
  const blocks = skyline.blocks.map((block) => drawBlock(block, palette, palette("--fg")));
  const labels = skyline.labels.map(pinGroupLabel);
  const tickColour = palette("--border-strong");
  const depth = Math.max(0, ...skyline.blocks.map((block) => block.centre[2]));
  const root = new Group().add(
    ...blocks,
    ...drawWire(skyline.path, palette("--accent")),
    ...skyline.ticks.map((tick) => drawTick(tick, depth, tickColour)),
    ...skyline.ticks.map((tick) => pinLabel(tick.label, tick.at, "l3 plain")),
    ...drawNowParts(skyline.now, palette("--accent")),
    ...labels,
    ...skyline.held.map((held) => pinLabel(MERGES_HELD, held.at, "l3 warn")),
  );
  return {
    root,
    picks: blocks,
    anchors: placeAnchors(skyline),
    labels: new Map(labels.map((label, at) => [skyline.labels[at]?.id as string, label.element])),
    centre: placeVector(skyline.centre),
    reach: skyline.reach,
  };
}
