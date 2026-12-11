/**
 * Trace's skyline in Three.js: the materials its blocks, wire, outlines and ticks share, and Live's
 * `landed earlier` summary picked as the landed item.
 */

import { Color, Line, LineSegments, Mesh, type Object3D, TubeGeometry } from "three";
import { LANDED_SPOKE } from "../../../view/flow/orbital";
import type { Point3 } from "../../../view/flow/space3d";
import type { Summary3d } from "../../../view/flow/summary3d";
import type { Trace3d, Trace3dBlock } from "../../../view/flow/trace3d";
import type { Palette, ScenePart } from "./stage";
import { drawTraceScene } from "./traceScene";

const PALETTE: Palette = () => new Color("#888888");

/** The block of the task `task`, coloured by `token`, `at` along the time axis, on the path if `mark` says. */
function makeBlock(
  task: string,
  token: string,
  at: number,
  mark: Trace3dBlock["mark"],
): Trace3dBlock {
  return {
    key: `${task}:${at}`,
    task,
    kind: "code",
    token,
    centre: [at, 0.5, 0],
    size: [1, 1, 1],
    mark,
  };
}

const PATH: readonly Point3[] = [
  [0, 1, 0],
  [1, 1, 0],
  [2, 1, 0],
  [3, 1, 0],
];

const SKYLINE: Trace3d = {
  blocks: [
    makeBlock("7", "--role-1", 0, "path"),
    makeBlock("8", "--role-1", 1, "path"),
    makeBlock("9", "--role-2", 2, "none"),
  ],
  path: PATH,
  labels: [],
  rows: [],
  ticks: [
    {
      label: "10:00",
      at: [0, 0, 2],
      ends: [
        [0, 0, -1],
        [0, 0, 1],
      ],
    },
    {
      label: "10:10",
      at: [2, 0, 2],
      ends: [
        [2, 0, -1],
        [2, 0, 1],
      ],
    },
  ],
  now: null,
  held: null,
  shares: [],
  summary: null,
  anchors: new Map(),
  outline: [
    [0, 0, 0],
    [3, 1, 1],
  ],
  items: ["7", "8", "9"],
};

const PART = drawTraceScene(SKYLINE, PALETTE).parts[0]?.draw() as ScenePart;

/** The objects under the skyline's root that `is` picks out. */
function listObjects<T extends Object3D>(is: (each: Object3D) => each is T): T[] {
  const found: T[] = [];
  PART.root.traverse((each) => {
    if (is(each)) {
      found.push(each);
    }
  });
  return found;
}

/** The block of the task `task`. */
function findBlock(task: string): Mesh {
  return PART.picks.find((each) => each.userData.item === task) as Mesh;
}

test("blocks of one token share one material, and blocks of another token don't", () => {
  expect(findBlock("7").material).toBe(findBlock("8").material);
  expect(findBlock("7").material).not.toBe(findBlock("9").material);
});

test("every segment of the wire shares one material", () => {
  const wire = listObjects(
    (each): each is Mesh => each instanceof Mesh && each.geometry instanceof TubeGeometry,
  );
  expect(wire).toHaveLength(PATH.length - 1);
  expect(new Set(wire.map((segment) => segment.material)).size).toBe(1);
});

test("the path's outlines share one material", () => {
  const outlines = listObjects((each): each is LineSegments => each instanceof LineSegments);
  expect(outlines).toHaveLength(2);
  expect(new Set(outlines.map((outline) => outline.material)).size).toBe(1);
});

test("the ticks share one material, not the outlines'", () => {
  const ticks = listObjects(
    (each): each is Line => each instanceof Line && !(each instanceof LineSegments),
  );
  const outline = listObjects((each): each is LineSegments => each instanceof LineSegments)[0];
  expect(ticks).toHaveLength(2);
  expect(new Set(ticks.map((tick) => tick.material))).toEqual(new Set([ticks[0]?.material]));
  expect(ticks[0]?.material).not.toBe(outline?.material);
});

const SUMMARY: Summary3d = {
  id: LANDED_SPOKE,
  count: 3,
  text: "3 landed earlier",
  at: [-1, 0, 0],
  label: [-2, 0, 0],
};

const SUMMARY_PART = drawTraceScene(
  { ...SKYLINE, summary: SUMMARY },
  PALETTE,
).parts[0]?.draw() as ScenePart;

test("a skyline's summary slab is picked as the landed item", () => {
  const landed = SUMMARY_PART.picks.filter((each) => each.userData.item === LANDED_SPOKE);
  expect(landed).toHaveLength(1);
  expect(landed[0]).toBeInstanceOf(Mesh);
});

test("a skyline without a summary has no landed pick", () => {
  expect(PART.picks.map((each) => each.userData.item)).toEqual(["7", "8", "9"]);
});
