/** Metro's tunnel in Three.js: each tube and marker in its token's colour, of its kind's shape. */

import {
  BoxGeometry,
  Color,
  Mesh,
  type MeshStandardMaterial,
  type Object3D,
  OctahedronGeometry,
  SphereGeometry,
  Sprite,
} from "three";
import type { CSS2DObject } from "three/addons/renderers/CSS2DRenderer.js";
import {
  METRO_STATIONS,
  type Metro,
  type MetroLine,
  type MetroStation,
} from "../../../view/flow/metro";
import { layoutMetro3d } from "../../../view/flow/metro3d";
import { drawMetroScene } from "./metroScene";
import {
  makeGlowTexture,
  type Palette,
  type SceneContent,
  type ScenePart,
  type StageAssets,
} from "./stage";

/** Each token's own colour; any other grey. */
const COLOURS: Readonly<Record<string, string>> = {
  "--accent": "#111111",
  "--warn": "#222222",
  "--error": "#333333",
  "--running": "#444444",
  "--role-2": "#555555",
  "--role-4": "#666666",
  "--border-strong": "#777777",
};

const PALETTE: Palette = (token) => new Color(COLOURS[token] ?? "#888888");

/** The line `id` at `row`, standing at `station` as `reach` says, with `extra` fields. */
function makeLine(
  id: string,
  row: number,
  station: MetroStation,
  reach: MetroLine["reach"],
  extra: Partial<MetroLine> = {},
): MetroLine {
  return {
    id,
    title: `Task ${id}`,
    row,
    hue: 2,
    station,
    reach,
    column: METRO_STATIONS.findIndex((each) => each.station === station),
    reached: METRO_STATIONS.findIndex((each) => each.station === station),
    reason: null,
    lenses: null,
    mergeNote: null,
    start: 0,
    branch: null,
    fade: 1,
    started: null,
    ended: null,
    ...extra,
  };
}

const LINES = [
  makeLine("7", 0, "checks", "failed"),
  makeLine("8", 1, "merge", "held"),
  makeLine("9", 2, "code", "here"),
  makeLine("10", 3, "draft", "here"),
  makeLine("11", 4, "draft", "here", {
    branch: { from: "7", row: 0, column: 2, label: "fix of checks", lane: 0 },
  }),
];

const METRO: Metro = {
  columns: METRO_STATIONS.length,
  rows: LINES.length,
  lines: LINES,
  items: LINES.map((each) => each.id),
  chips: { checks: { text: "", column: 2 }, reviews: { text: "", column: 4 } },
  earlier: null,
  stub: null,
  folded: [],
  window: "session",
  axisEnd: 0,
};

const TUNNEL = layoutMetro3d(METRO);

const ASSETS: StageAssets = { glow: makeGlowTexture() };

/** The parts `content` plans, each drawn, by key. */
function drawParts(content: SceneContent): ReadonlyMap<string, ScenePart> {
  return new Map(content.parts.map((part) => [part.key, part.draw()]));
}

const CONTENT = drawMetroScene(TUNNEL, PALETTE, ASSETS);

const PARTS = drawParts(CONTENT);

/** The hex colour of `object`'s material. */
function readColour(object: Object3D | undefined): string {
  return `#${((object as Mesh).material as MeshStandardMaterial).color.getHexString()}`;
}

/** The marker naming the item `id`. */
function findMarker(id: string): Mesh {
  return PARTS.get(`line:${id}`)?.picks[0] as Mesh;
}

/** The tube of the line `id`'s work, drawn first in its part. */
function findTube(id: string): Object3D | undefined {
  return PARTS.get(`line:${id}`)?.root.children[0];
}

/** The glows among `parts`. */
function listGlows(parts: ReadonlyMap<string, ScenePart>): Sprite[] {
  const sprites: Sprite[] = [];
  for (const part of parts.values()) {
    part.root.traverse((each) => {
      if (each instanceof Sprite) {
        sprites.push(each);
      }
    });
  }
  return sprites;
}

test("a failed marker is an octahedron in the error's colour", () => {
  const marker = findMarker("7");

  expect(marker.geometry).toBeInstanceOf(OctahedronGeometry);
  expect(readColour(marker)).toBe(COLOURS["--error"]);
});

test("a held marker is a box in the warning's colour", () => {
  const marker = findMarker("8");

  expect(marker.geometry).toBeInstanceOf(BoxGeometry);
  expect(readColour(marker)).toBe(COLOURS["--warn"]);
});

test("a running head and a plain node are spheres, the head in the running colour", () => {
  expect(findMarker("9").geometry).toBeInstanceOf(SphereGeometry);
  expect(readColour(findMarker("9"))).toBe(COLOURS["--running"]);
  expect(findMarker("10").geometry).toBeInstanceOf(SphereGeometry);
  expect(readColour(findMarker("10"))).toBe(COLOURS["--role-2"]);
});

test("a fix tube is the warning's colour, a work tube its line's hue", () => {
  expect(TUNNEL.paths.find((path) => path.id === "11")?.kind).toBe("fix");
  expect(readColour(findTube("11"))).toBe(COLOURS["--warn"]);
  expect(readColour(findTube("10"))).toBe(COLOURS["--role-2"]);
});

test("the trunk is the accent's colour", () => {
  expect(readColour(PARTS.get("trunk")?.root)).toBe(COLOURS["--accent"]);
});

test("only the running head glows, its sprite where its marker is", () => {
  const sprites = listGlows(PARTS);

  expect(sprites).toHaveLength(1);
  expect(sprites[0]?.position).toEqual(findMarker("9").position);
});

test("the glow is drawn with the stage's texture", () => {
  expect(listGlows(PARTS)[0]?.material.map).toBe(ASSETS.glow);
});

test("lines of one token share one material, and markers of one kind one geometry", () => {
  const lines = ["20", "21", "22", "23"].map((id, row) => makeLine(id, row, "draft", "here"));
  const tunnel = layoutMetro3d({ ...METRO, rows: lines.length, lines, items: ["20"] });
  const parts = [...drawParts(drawMetroScene(tunnel, PALETTE, ASSETS)).values()];
  const markers = parts.flatMap((part) => part.picks) as Mesh[];
  const tubes = parts.slice(3).map((part) => part.root.children[0]);

  expect(markers).toHaveLength(4);
  expect(new Set(markers.map((marker) => marker.material)).size).toBe(1);
  expect(new Set(markers.map((marker) => marker.geometry)).size).toBe(1);
  expect(tubes.length).toBeGreaterThan(1);
  expect(new Set(tubes.map((tube) => (tube as Mesh).material)).size).toBe(1);
});

test("the trunk, the ticks, the now plane and each line are parts of their own, a line keyed by its id", () => {
  expect(CONTENT.parts.map((part) => part.key)).toEqual([
    "trunk",
    "ticks",
    "now",
    ...TUNNEL.markers.map((marker) => `line:${marker.id}`),
  ]);
  const ticks = PARTS.get("ticks") as ScenePart;
  const line = PARTS.get("line:9") as ScenePart;
  expect(ticks.root.children).toHaveLength(2 * TUNNEL.ticks.length);
  expect([...line.anchors.keys()]).toEqual(["9"]);
  expect((line.labels.get("9") as HTMLElement).textContent).toBe("#9 Task 9");
});

test("a line's sign changes with what it draws, and another line's stays the same", () => {
  const moved = LINES.map((line) => (line.id === "10" ? makeLine("10", 3, "code", "here") : line));
  const after = drawMetroScene(layoutMetro3d({ ...METRO, lines: moved }), PALETTE, ASSETS);
  const sign = (content: SceneContent, key: string) =>
    content.parts.find((part) => part.key === key)?.sign;

  expect(sign(after, "line:10")).not.toBe(sign(CONTENT, "line:10"));
  expect(sign(after, "line:9")).toBe(sign(CONTENT, "line:9"));
  expect(sign(after, "trunk")).toBe(sign(CONTENT, "trunk"));
});

test("each station a line passes is a small dot in its line's colour, sharing one geometry", () => {
  const line = PARTS.get("line:9") as ScenePart;
  const dots = line.root.children.filter(
    (each) => each instanceof Mesh && each !== findMarker("9") && each !== findTube("9"),
  ) as Mesh[];
  const stations = TUNNEL.stations.filter((each) => each.id === "9");

  expect(dots.map((dot) => dot.position.toArray())).toEqual(stations.map((each) => each.at));
  expect(new Set(dots.map((dot) => dot.geometry)).size).toBe(1);
  expect(readColour(dots[0])).toBe(COLOURS["--role-2"]);
});

test("the now plane stands see-through across the trunk at its end, labelled now", () => {
  const now = PARTS.get("now") as ScenePart;
  const plane = now.root.children[0] as Mesh;

  expect(plane.position.toArray()).toEqual(TUNNEL.now.at);
  expect(plane.rotation.y).toBeCloseTo(Math.PI / 2);
  expect((plane.material as MeshStandardMaterial).transparent).toBe(true);
  expect(readColour(plane)).toBe(COLOURS["--accent"]);
  expect((now.root.children[1] as CSS2DObject).element.textContent).toBe("now");
});
