/** Orbital's orrery in Three.js: what it picks, what pulses, its labels' tones and its colours. */

import {
  BoxGeometry,
  Color,
  LineLoop,
  Mesh,
  type MeshStandardMaterial,
  type Object3D,
  TubeGeometry,
} from "three";
import type {
  Orbital3d,
  Orbital3dLabel,
  Orbital3dSpoke,
  Orbital3dState,
} from "../../../view/flow/orbital3d";
import type { Point3 } from "../../../view/flow/space3d";
import { drawOrbitalScene } from "./orbitalScene";
import type { Palette, SceneContent, ScenePart } from "./stage";

/** Each token's own colour; any other grey. */
const COLOURS: Readonly<Record<string, string>> = {
  "--accent": "#111111",
  "--warn": "#222222",
  "--error": "#333333",
  "--running": "#444444",
  "--ok": "#555555",
  "--role-2": "#666666",
  "--fg-faint": "#777777",
};

const PALETTE: Palette = (token) => new Color(COLOURS[token] ?? "#888888");

/** The spoke `id` at `angle`, its task in `state`, coloured by `token`, as strong as `fade`. */
function makeSpoke(
  id: string,
  angle: number,
  state: Orbital3dState,
  token: string,
  fade = 1,
): Orbital3dSpoke {
  const turn = (angle * Math.PI) / 180;
  return {
    id,
    angle,
    from: [0, 0, 0],
    to: [Math.sin(turn) * 5, 0, -Math.cos(turn) * 5],
    state,
    token,
    fade,
  };
}

/** The label of the spoke `id`, in `tone`. */
function makeLabel(id: string, tone: Orbital3dLabel["tone"]): Orbital3dLabel {
  return {
    id,
    text: `#${id} Task ${id}`,
    title: `#${id} Task ${id}`,
    at: [0, 1, 0],
    tone,
    align: "end",
  };
}

const SPOKES = [
  makeSpoke("1", 0, "failed", "--error"),
  makeSpoke("2", 60, "held", "--warn"),
  makeSpoke("3", 120, "landed", "--ok"),
  makeSpoke("4", 180, "running", "--running"),
  makeSpoke("5", 240, "running", "--running"),
  makeSpoke("6", 300, "waiting", "--fg-faint"),
];

const DOT_AT: Point3 = [1, 0, 2];

const ORRERY: Orbital3d = {
  core: { label: "Plan · 6 tasks", at: [0, 1.9, 0], radius: 1 },
  rings: [{ ring: "code", label: "code", radius: 3, token: "--role-2", at: [0, 0, -3] }],
  spokes: SPOKES,
  labels: [
    makeLabel("1", "error"),
    makeLabel("2", "warning"),
    makeLabel("3", "plain"),
    makeLabel("4", "plain"),
  ],
  dots: [
    { agent: "agent-1", spoke: "4", at: DOT_AT },
    { agent: "agent-2", spoke: "5", at: [-1, 0, 2] },
  ],
  arcs: [
    {
      fix: "6",
      points: [
        [0, 0, -5],
        [2, 1.6, -3],
        [4, 0, 2],
      ],
    },
  ],
  towers: [
    {
      id: "3",
      blocks: [
        { letter: "C", look: "ok", token: "--ok", centre: [4, 0.21, 2] },
        { letter: "S", look: "find", token: "--warn", centre: [4, 0.69, 2] },
        { letter: "T", look: "block", token: "--error", centre: [4, 1.17, 2] },
      ],
    },
  ],
  cards: new Map(),
  anchors: new Map([["3", [4, 0, 2] as Point3]]),
  outline: [
    [-10, 0, -10],
    [10, 2, 10],
  ],
  items: SPOKES.map((spoke) => spoke.id),
};

const CONTENT = drawOrbitalScene(ORRERY, PALETTE);

/** The first part of `content`, drawn. */
function drawFirstPart(content: SceneContent): ScenePart {
  return content.parts[0]?.draw() as ScenePart;
}

const PART = drawFirstPart(CONTENT);

/** The hex colour of `object`'s material. */
function readColour(object: Object3D | undefined): string {
  return `#${((object as Mesh).material as MeshStandardMaterial).color.getHexString()}`;
}

/** The meshes under the scene's root whose geometry is of `kind`. */
function listMeshes(kind: typeof BoxGeometry | typeof TubeGeometry): Mesh[] {
  return PART.root.children.filter(
    (each): each is Mesh => each instanceof Mesh && each.geometry instanceof kind,
  );
}

/** The tube of the spoke `id`. */
function findSpoke(id: string): Mesh {
  return PART.picks.find(
    (each) => each.userData.item === id && (each as Mesh).geometry instanceof TubeGeometry,
  ) as Mesh;
}

test("the orrery is one part, drawn afresh on every show", () => {
  expect(CONTENT.parts.map((part) => [part.key, part.sign])).toEqual([["orbital", null]]);
});

test("every lens block is picked, naming its spoke's item", () => {
  const blocks = listMeshes(BoxGeometry);

  expect(blocks).toHaveLength(3);
  for (const block of blocks) {
    expect(PART.picks).toContain(block);
    expect(block.userData.item).toBe("3");
  }
});

test("every spoke is picked, naming its own item", () => {
  expect(SPOKES.map((spoke) => findSpoke(spoke.id)?.userData.item)).toEqual(
    SPOKES.map((spoke) => spoke.id),
  );
  expect(PART.picks).toHaveLength(SPOKES.length + 3);
});

test("exactly the agents' dots pulse, each where its dot is", () => {
  expect(PART.pulses).toHaveLength(ORRERY.dots.length);
  expect(PART.pulses.map((pulse) => pulse.position.toArray())).toEqual(
    ORRERY.dots.map((dot) => dot.at),
  );
  expect(PART.pulses.map(readColour)).toEqual([COLOURS["--running"], COLOURS["--running"]]);
  expect(PART.pulses.every((pulse) => !PART.picks.includes(pulse))).toBe(true);
});

test("a failed spoke's label reads as an error, a held one's as a warning, a plain one plain", () => {
  expect(PART.labels.get("1")?.className).toBe("l3 err");
  expect(PART.labels.get("2")?.className).toBe("l3 warn");
  expect(PART.labels.get("3")?.className).toBe("l3");
  expect(PART.labels.get("1")?.dataset.task).toBe("1");
});

test("each spoke is drawn in its token's colour", () => {
  expect(SPOKES.map((spoke) => readColour(findSpoke(spoke.id)))).toEqual(
    SPOKES.map((spoke) => COLOURS[spoke.token]),
  );
  expect(readColour(findSpoke("1"))).toBe(COLOURS["--error"]);
  expect(readColour(findSpoke("2"))).toBe(COLOURS["--warn"]);
});

test("spokes of one token share one material", () => {
  expect(findSpoke("4").material).toBe(findSpoke("5").material);
  expect(findSpoke("4").material).not.toBe(findSpoke("3").material);
});

test("each lens block is drawn in its look's colour", () => {
  expect(listMeshes(BoxGeometry).map(readColour)).toEqual([
    COLOURS["--ok"],
    COLOURS["--warn"],
    COLOURS["--error"],
  ]);
});

test("a fix's arc is drawn in the warning's colour and isn't picked", () => {
  const arcs = listMeshes(TubeGeometry).filter((tube) => !PART.picks.includes(tube));

  expect(arcs).toHaveLength(ORRERY.arcs.length);
  expect(arcs.map(readColour)).toEqual([COLOURS["--warn"]]);
});

test("a lens block shares its token's material with the spokes of that token", () => {
  const blocks = listMeshes(BoxGeometry);
  const failed = blocks.find((block) => readColour(block) === COLOURS["--error"]);
  expect(failed?.material).toBe(findSpoke("1").material);
  expect(blocks[0]?.geometry).toBe(blocks[1]?.geometry);
});

test("the agents' dots share one material and one geometry", () => {
  const [first, second] = PART.pulses as Mesh[];
  expect(first?.material).toBe(second?.material);
  expect(first?.geometry).toBe(second?.geometry);
});

/** The scene of `orrery`, drawn in `palette`. */
function drawPart(orrery: Orbital3d, palette: Palette): ScenePart {
  return drawFirstPart(drawOrbitalScene(orrery, palette));
}

test("faded spokes are see-through as their fade, sharing a material per token and fade", () => {
  const part = drawPart(
    {
      ...ORRERY,
      spokes: [
        makeSpoke("7", 0, "landed", "--ok", 0.6),
        makeSpoke("8", 30, "landed", "--ok", 0.6),
        makeSpoke("9", 60, "landed", "--ok"),
      ],
    },
    PALETTE,
  );
  const [first, second, full] = ["7", "8", "9"].map(
    (id) => part.picks.find((each) => each.userData.item === id) as Mesh,
  ) as [Mesh, Mesh, Mesh];
  const material = first.material as MeshStandardMaterial;

  expect(material.opacity).toBe(0.6);
  expect(material.transparent).toBe(true);
  expect(readColour(first)).toBe(COLOURS["--ok"]);
  expect(second.material).toBe(material);
  expect((full.material as MeshStandardMaterial).opacity).toBe(1);
});

/** `PALETTE`, and the tokens it has been asked for. */
function recordPalette(): { readonly palette: Palette; readonly asked: Set<string> } {
  const asked = new Set<string>();
  return {
    palette: (token) => {
      asked.add(token);
      return PALETTE(token);
    },
    asked,
  };
}

test("rings of one token share one material, and a ring of another token has its own", () => {
  const part = drawPart(
    {
      ...ORRERY,
      rings: [
        { ring: "code", label: "code", radius: 3, token: "--role-2", at: [0, 0, -3] },
        { ring: "verify", label: "verify", radius: 5, token: "--role-2", at: [0, 0, -5] },
        { ring: "merge", label: "merge", radius: 7, token: "--ok", at: [0, 0, -7] },
      ],
    },
    PALETTE,
  );
  const [code, verify, merge] = part.root.children.filter(
    (each): each is LineLoop => each instanceof LineLoop,
  );

  expect(code?.material).toBe(verify?.material);
  expect(merge?.material).not.toBe(code?.material);
});

/** `ORRERY` without its towers or the spokes drawn in the dots' or arcs' colours. */
const PLAIN_ORRERY: Orbital3d = {
  ...ORRERY,
  spokes: SPOKES.filter((spoke) => !["--running", "--warn"].includes(spoke.token)),
  towers: [],
};

test("an orrery with no dots and no arcs never asks for their colours", () => {
  const { palette, asked } = recordPalette();
  drawPart({ ...PLAIN_ORRERY, dots: [], arcs: [] }, palette);

  expect(asked.has("--running")).toBe(false);
  expect(asked.has("--warn")).toBe(false);
});

test("an orrery with dots and arcs asks for their colours", () => {
  const { palette, asked } = recordPalette();
  drawPart(PLAIN_ORRERY, palette);

  expect(asked.has("--running")).toBe(true);
  expect(asked.has("--warn")).toBe(true);
});
