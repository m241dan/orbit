/**
 * Trace's skyline in Three.js: a block per span, outlined on the path to the hold lifting, the
 * path's glowing wire across their roofs, the time ticks, the `now` plane, the task groups' labels,
 * their rows' and the `merges held` markers, from `layoutTrace3d`'s layout.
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
  type MeshStandardMaterial,
  type Object3D,
  PlaneGeometry,
  TubeGeometry,
} from "three";
import type { Point3 } from "../../../view/flow/space3d";
import type { Trace3d, Trace3dBlock, Trace3dNow, Trace3dTick } from "../../../view/flow/trace3d";
import { MERGES_HELD, NOW_LABEL } from "../../../view/flow/words";
import {
  type MaterialLook,
  makeMaterial,
  mapLabels,
  pinLabel,
  pinTaskLabel,
  placeVector,
} from "./parts";
import { makeWhole, type Palette, type SceneContent } from "./stage";

/** The radius of the path's wire. */
const WIRE_RADIUS = 0.05;

/** How see-through the `now` plane is. */
const NOW_OPACITY = 0.08;

/** How a skyline's material looks unless said otherwise: glowing a little, both its sides drawn. */
const LOOK: MaterialLook = { glow: 0.25, side: DoubleSide };

/** A material of `colour` in the skyline's look, but as `look` says. */
function makeSkylineMaterial(colour: Color, look: MaterialLook = {}): MeshStandardMaterial {
  return makeMaterial(colour, { ...LOOK, ...look });
}

/** The block of `block`, naming its task for picking, outlined in `outline` on the path. */
function drawBlock(block: Trace3dBlock, palette: Palette, outline: Color): Mesh {
  const mesh = new Mesh(new BoxGeometry(...block.size), makeSkylineMaterial(palette(block.token)));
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
    return new Mesh(
      new TubeGeometry(segment, 4, WIRE_RADIUS, 8),
      makeSkylineMaterial(colour, { glow: 0.9 }),
    );
  });
}

/** The line of a time tick at `tick`, between its ends across the rows, in `colour`. */
function drawTick(tick: Trace3dTick, colour: Color): Line {
  const line = new Line(undefined, new LineBasicMaterial({ color: colour }));
  line.geometry.setFromPoints(tick.ends.map(placeVector));
  return line;
}

/** The `now` plane of `now`, standing across the rows, in `colour`. */
function drawNow(now: Trace3dNow, colour: Color): Mesh {
  const plane = new Mesh(
    new PlaneGeometry(now.width, now.height),
    makeSkylineMaterial(colour, { glow: 0.4, opacity: NOW_OPACITY }),
  );
  plane.position.set(now.at[0], now.height / 2, now.at[2]);
  plane.rotation.y = Math.PI / 2;
  return plane;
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

/**
 * Trace's skyline of `skyline` in the colours of `palette`: a block per span, picked by
 * double-clicks, the path's wire, the ticks, the `now` plane, and the labels of each task group,
 * over its roof and at its row's left edge, tick and `merges held` marker.
 */
export function drawTraceScene(skyline: Trace3d, palette: Palette): SceneContent {
  const blocks = skyline.blocks.map((block) => drawBlock(block, palette, palette("--fg")));
  const labels = skyline.labels.map(pinTaskLabel);
  const tickColour = palette("--border-strong");
  const root = new Group().add(
    ...blocks,
    ...drawWire(skyline.path, palette("--accent")),
    ...skyline.ticks.map((tick) => drawTick(tick, tickColour)),
    ...skyline.ticks.map((tick) => pinLabel(tick.label, tick.at, "l3 plain tick")),
    ...skyline.rows.map((row) => pinLabel(row.text, row.at, "l3 plain row")),
    ...drawNowParts(skyline.now, palette("--accent")),
    ...labels,
    ...skyline.held.map((held) => pinLabel(MERGES_HELD, held.at, "l3 warn")),
  );
  return makeWhole(
    "trace",
    {
      root,
      picks: blocks,
      pulses: [],
      anchors: new Map(
        [...skyline.anchors].map(([id, anchor]) => [id, placeVector(anchor)] as const),
      ),
      labels: mapLabels(skyline.labels, labels),
    },
    skyline.outline,
  );
}
