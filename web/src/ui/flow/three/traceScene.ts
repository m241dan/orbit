/**
 * Trace's skyline in Three.js: a block per span, outlined on the path to the hold lifting, the
 * path's glowing wire across their roofs, the time ticks, the `now` plane, the task groups' labels,
 * their rows' and the `merges held` markers, and Live's `landed earlier` summary, from
 * `layoutTrace3d`'s layout.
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
import type { CSS2DObject } from "three/addons/renderers/CSS2DRenderer.js";
import type { Point3 } from "../../../view/flow/space3d";
import type { Summary3d } from "../../../view/flow/summary3d";
import type { Trace3d, Trace3dBlock, Trace3dNow, Trace3dTick } from "../../../view/flow/trace3d";
import { MERGES_HELD, NOW_LABEL } from "../../../view/flow/words";
import {
  type MaterialLook,
  makeLazily,
  makeMaterial,
  makeOnce,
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

/**
 * What a skyline's objects share, each made once on first use however many objects use it: the
 * material of each token's blocks, `block`, of the path's wire, `wire`, of the path's outlines,
 * `outline`, and of the time ticks, `tick`.
 */
interface Shelf {
  readonly block: (token: string) => MeshStandardMaterial;
  readonly wire: () => MeshStandardMaterial;
  readonly outline: () => LineBasicMaterial;
  readonly tick: () => LineBasicMaterial;
}

/**
 * The shelf of a skyline's objects in the colours of `palette`, each made only once an object
 * uses it, so the stage frees each once and nothing is made unused.
 */
function makeShelf(palette: Palette): Shelf {
  return {
    block: makeOnce((token) => makeSkylineMaterial(palette(token))),
    wire: makeLazily(() => makeSkylineMaterial(palette("--accent"), { glow: 0.9 })),
    outline: makeLazily(() => new LineBasicMaterial({ color: palette("--fg") })),
    tick: makeLazily(() => new LineBasicMaterial({ color: palette("--border-strong") })),
  };
}

/** The block of `block`, in its token's material from `shelf`, naming its task for picking, outlined on the path. */
function drawBlock(block: Trace3dBlock, shelf: Shelf): Mesh {
  const mesh = new Mesh(new BoxGeometry(...block.size), shelf.block(block.token));
  mesh.position.set(...block.centre);
  mesh.userData.item = block.task;
  if (block.mark === "path") {
    mesh.add(new LineSegments(new EdgesGeometry(mesh.geometry), shelf.outline()));
  }
  return mesh;
}

/** The path's glowing wire through `points`, a straight tube between each and the next, in `shelf`'s wire material. */
function drawWire(points: readonly Point3[], shelf: Shelf): Mesh[] {
  return points.slice(1).map((point, at) => {
    const segment = new LineCurve3(placeVector(points[at] as Point3), placeVector(point));
    return new Mesh(new TubeGeometry(segment, 4, WIRE_RADIUS, 8), shelf.wire());
  });
}

/** The line of a time tick at `tick`, between its ends across the rows, in `shelf`'s tick material. */
function drawTick(tick: Trace3dTick, shelf: Shelf): Line {
  const line = new Line(undefined, shelf.tick());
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

/** The block of a summary's marker: a span's height of none, a head block's depth, a slab across. */
const SUMMARY_SIZE: Point3 = [0.6, 0.12, 0.9];

/** What a summary draws: the item it is, `id`, its `marker` and its `label`. */
interface DrawnSummary {
  readonly id: string;
  readonly marker: Mesh;
  readonly label: CSS2DObject;
}

/**
 * Live's `landed earlier` `summary`, if any: its marker, a low block in the landed colour from
 * `shelf`, picked as its item, and its row's label, selected with it.
 */
function drawSummary(summary: Summary3d | null, shelf: Shelf): readonly DrawnSummary[] {
  if (summary === null) {
    return [];
  }
  const marker = new Mesh(new BoxGeometry(...SUMMARY_SIZE), shelf.block("--ok"));
  marker.position.set(...summary.at);
  marker.userData.item = summary.id;
  const label = pinTaskLabel({
    id: summary.id,
    text: summary.text,
    title: summary.text,
    at: summary.label,
  });
  label.element.classList.add("row");
  return [{ id: summary.id, marker, label }];
}

/**
 * Trace's skyline of `skyline` in the colours of `palette`: a block per span, picked by
 * double-clicks, the path's wire, the ticks, the `now` plane, and the labels of each task group,
 * over its roof and at its row's left edge, tick and `merges held` marker, and Live's `landed
 * earlier` summary first, picked and selected as its item. Each token's block
 * material, and the wire's, the outlines' and the ticks', are made once and shared.
 */
export function drawTraceScene(skyline: Trace3d, palette: Palette): SceneContent {
  const shelf = makeShelf(palette);
  const blocks = skyline.blocks.map((block) => drawBlock(block, shelf));
  const labels = skyline.labels.map(pinTaskLabel);
  const summary = drawSummary(skyline.summary, shelf);
  const root = new Group().add(
    ...blocks,
    ...drawWire(skyline.path, shelf),
    ...skyline.ticks.map((tick) => drawTick(tick, shelf)),
    ...skyline.ticks.map((tick) => pinLabel(tick.label, tick.at, "l3 plain tick")),
    ...skyline.rows.map((row) => pinLabel(row.text, row.at, "l3 plain row")),
    ...drawNowParts(skyline.now, palette("--accent")),
    ...labels,
    ...(skyline.held === null ? [] : [pinLabel(MERGES_HELD, skyline.held.at, "l3 warn")]),
    ...summary.flatMap(({ marker, label }) => [marker, label]),
  );
  return makeWhole(
    "trace",
    {
      root,
      picks: [...blocks, ...summary.map(({ marker }) => marker)],
      pulses: [],
      anchors: new Map(
        [...skyline.anchors].map(([id, anchor]) => [id, placeVector(anchor)] as const),
      ),
      labels: new Map([
        ...mapLabels(skyline.labels, labels),
        ...summary.map(({ id, label }) => [id, label.element] as const),
      ]),
    },
    skyline.outline,
  );
}
