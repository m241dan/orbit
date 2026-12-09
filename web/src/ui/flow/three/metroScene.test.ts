/** Metro's tunnel in Three.js: each tube and marker in its token's colour, of its kind's shape. */

import {
  BoxGeometry,
  Color,
  type Mesh,
  type MeshStandardMaterial,
  type Object3D,
  OctahedronGeometry,
  SphereGeometry,
  Sprite,
} from "three";
import {
  METRO_STATIONS,
  type Metro,
  type MetroLine,
  type MetroStation,
} from "../../../view/flow/metro";
import { layoutMetro3d } from "../../../view/flow/metro3d";
import { drawMetroScene } from "./metroScene";
import { makeGlowTexture, type Palette, type StageAssets } from "./stage";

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
    reason: null,
    lenses: null,
    mergeNote: null,
    branch: null,
    ...extra,
  };
}

const LINES = [
  makeLine("7", 0, "checks", "failed"),
  makeLine("8", 1, "merge", "held"),
  makeLine("9", 2, "code", "here"),
  makeLine("10", 3, "draft", "here"),
  makeLine("11", 4, "draft", "here", {
    branch: { from: "7", row: 0, column: 2, label: "fix of checks" },
  }),
];

const METRO: Metro = {
  columns: METRO_STATIONS.length,
  rows: LINES.length,
  lines: LINES,
  items: LINES.map((each) => each.id),
  chips: { checks: { text: "", column: 2 }, reviews: { text: "", column: 4 } },
};

const TUNNEL = layoutMetro3d(METRO);

const ASSETS: StageAssets = { glow: makeGlowTexture() };

const CONTENT = drawMetroScene(TUNNEL, PALETTE, ASSETS);

/** The hex colour of `object`'s material. */
function readColour(object: Object3D | undefined): string {
  return `#${((object as Mesh).material as MeshStandardMaterial).color.getHexString()}`;
}

/** The marker naming the item `id`. */
function findMarker(id: string): Mesh {
  return CONTENT.picks.find((pick) => pick.userData.item === id) as Mesh;
}

/** The tube of the path at `at` in the tunnel's paths, drawn after the trunk and the ticks. */
function findTube(at: number): Object3D | undefined {
  return CONTENT.root.children[1 + 2 * TUNNEL.ticks.length + at];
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
  const fix = TUNNEL.paths.findIndex((path) => path.kind === "fix");
  const work = TUNNEL.paths.findIndex((path) => path.id === "10");

  expect(readColour(findTube(fix))).toBe(COLOURS["--warn"]);
  expect(readColour(findTube(work))).toBe(COLOURS["--role-2"]);
});

test("the trunk is the accent's colour", () => {
  expect(readColour(CONTENT.root.children[0])).toBe(COLOURS["--accent"]);
});

test("only the running head glows, its sprite where its marker is", () => {
  const sprites = CONTENT.root.children.filter((child) => child instanceof Sprite);

  expect(sprites).toHaveLength(1);
  expect(sprites[0]?.position).toEqual(findMarker("9").position);
});

test("the glow is drawn with the stage's texture", () => {
  const sprite = CONTENT.root.children.find((child) => child instanceof Sprite) as Sprite;

  expect(sprite.material.map).toBe(ASSETS.glow);
});

test("lines of one token share one material, and markers of one kind one geometry", () => {
  const lines = ["20", "21", "22", "23"].map((id, row) => makeLine(id, row, "draft", "here"));
  const tunnel = layoutMetro3d({ ...METRO, rows: lines.length, lines, items: ["20"] });
  const content = drawMetroScene(tunnel, PALETTE, ASSETS);
  const markers = content.picks as Mesh[];
  const first = 1 + 2 * tunnel.ticks.length;
  const tubes = content.root.children.slice(first, first + tunnel.paths.length);

  expect(markers).toHaveLength(4);
  expect(new Set(markers.map((marker) => marker.material)).size).toBe(1);
  expect(new Set(markers.map((marker) => marker.geometry)).size).toBe(1);
  expect(tubes.length).toBeGreaterThan(1);
  expect(new Set(tubes.map((tube) => (tube as Mesh).material)).size).toBe(1);
});
