/** Flow's 3D stage over the real Three.js code, drawing through a fake renderer on frames run by hand. */

import {
  BoxGeometry,
  DataTexture,
  Group,
  Mesh,
  MeshBasicMaterial,
  MeshStandardMaterial,
  Sprite,
  SpriteMaterial,
  type Texture,
  Vector3,
} from "three";
import { CSS2DObject } from "three/addons/renderers/CSS2DRenderer.js";
import type { TaskState } from "../../../protocol";
import { FakeFrames, FakeRenderer, listMeshColours } from "../../../testing/three";
import { type FlowContext, selectFlowTasks } from "../../../view/flow/filters";
import { buildMetro } from "../../../view/flow/metro";
import { layoutMetro3d } from "../../../view/flow/metro3d";
import { kit } from "./kit";
import { FLY_MS, readPalette, type SceneContent, ThreeStage } from "./stage";
import type { Motion, Scene3d, StageHooks } from "./wiring";

const TASKS: TaskState[] = [
  { id: "7", status: "completed", task: { prompt: "token bucket" } },
  { id: "8", status: "running", task: { prompt: "wire limiter" } },
  { id: "9", status: "error", task: { prompt: "burst tests" } },
  { id: "10", status: "completed", task: { prompt: "lockout message" } },
  { id: "12", status: "pending", task: { prompt: "API guide" } },
  {
    id: "11",
    status: "running",
    queued_as: "review",
    reviewed: ["7"],
    task: { prompt: "Review", role: "bugs-reviewer" },
  },
];

const CONTEXT: FlowContext = {
  waitingToMerge: ["10"],
  mergeHolds: [],
  heldAgents: [],
  agentTasks: new Map(),
};

const SCENE: Scene3d = {
  tab: "metro",
  tunnel: layoutMetro3d(buildMetro(selectFlowTasks(TASKS, "all", CONTEXT), CONTEXT)),
};

/** What a stage told its host, and the renderer and frames it drew with. */
interface Opened {
  readonly stage: ThreeStage;
  readonly host: HTMLElement;
  readonly renderer: FakeRenderer;
  readonly frames: FakeFrames;
  readonly picked: string[];
  readonly lost: number[];
}

/** A stage in a host on the page, moving as `motion` allows, showing Metro's tunnel. */
function open(motion: Motion = "full"): Opened {
  const host = document.body.appendChild(document.createElement("figure"));
  const renderer = new FakeRenderer();
  const frames = new FakeFrames();
  const picked: string[] = [];
  const lost: number[] = [];
  const hooks: StageHooks = {
    onPick: (id) => picked.push(id),
    onLost: () => lost.push(1),
  };
  const wiring = { makeRenderer: () => renderer, frames, readToken: () => "#336699" };
  const stage = kit.openStage(host, wiring, hooks, motion) as ThreeStage;
  stage.show(SCENE);
  return { stage, host, renderer, frames, picked, lost };
}

afterEach(() => {
  document.body.replaceChildren();
});

test("a stage puts its canvas and labels in the host, and draws the scene", () => {
  const { host, renderer } = open();

  expect(host.querySelector("canvas.flow-canvas")).toBe(renderer.domElement);
  expect(host.querySelector('.l3[data-task="7"]')?.textContent).toBe("#7 token bucket");
  expect(host.querySelector('.l3[data-task="9"]')?.className).toBe("l3 err");
  expect(renderer.renders).toBeGreaterThan(0);
});

test("the scene turns on each frame until a pointer touches it, then stops for good", () => {
  const { stage, renderer, frames } = open();
  const target = stage.target;
  const before = renderer.renders;

  frames.run(16);
  expect(renderer.renders).toBeGreaterThan(before);
  expect(stage.turning).toBe(true);
  expect(frames.waiting.size).toBe(1);
  renderer.domElement.dispatchEvent(new Event("pointerdown"));
  stage.setMotion("full");

  expect(stage.turning).toBe(false);
  expect(frames.waiting.size).toBe(0);
  expect(stage.target).toEqual(target);
});

test("the wheel stops the turn too", () => {
  const { stage, renderer, frames } = open();

  renderer.domElement.dispatchEvent(new Event("wheel"));

  expect(stage.turning).toBe(false);
  expect(frames.waiting.size).toBe(0);
});

test("under reduced motion no turn is scheduled, and asking for it again turns", () => {
  const { stage, frames } = open("reduced");

  expect(stage.turning).toBe(false);
  expect(frames.waiting.size).toBe(0);
  stage.setMotion("full");
  expect(frames.waiting.size).toBe(1);
  stage.setMotion("reduced");
  expect(frames.waiting.size).toBe(0);
});

test("a resize draws at the new size, keeping the camera's target", () => {
  const { stage, renderer } = open();
  const target = stage.target;
  const before = renderer.renders;

  stage.resize({ width: 400, height: 300 });

  expect(renderer.sizes.at(-1)).toEqual({ width: 400, height: 300 });
  expect(renderer.renders).toBe(before + 1);
  expect(stage.target).toEqual(target);
});

test("focusing an item marks its label and flies the camera to it over 600ms", () => {
  const { stage, host, frames } = open();
  const anchor = new Vector3(...(SCENE.tunnel.markers[1]?.at ?? [0, 0, 0]));

  stage.focus("8");
  frames.run(1000);
  expect(stage.target.distanceTo(anchor)).toBeGreaterThan(0.01);
  frames.run(1000 + FLY_MS / 4);
  frames.run(1000 + (FLY_MS * 3) / 4);
  frames.run(1000 + FLY_MS);

  expect(stage.target.distanceTo(anchor)).toBeLessThan(0.01);
  expect(host.querySelector('.l3[data-task="8"]')?.classList.contains("sel")).toBe(true);
  expect(host.querySelector('.l3[data-task="7"]')?.classList.contains("sel")).toBe(false);
});

test("a flight goes on after the turn stops, then ends", () => {
  const { stage, renderer, frames } = open();

  stage.focus("8");
  renderer.domElement.dispatchEvent(new Event("pointerdown"));
  expect(frames.waiting.size).toBe(1);
  frames.run(0);
  frames.run(FLY_MS);

  expect(frames.waiting.size).toBe(0);
});

test("under reduced motion, focusing jumps to the item at once, scheduling nothing", () => {
  const { stage, frames } = open("reduced");
  const anchor = new Vector3(...(SCENE.tunnel.markers[2]?.at ?? [0, 0, 0]));

  stage.focus("9");

  expect(stage.target.distanceTo(anchor)).toBeLessThan(0.01);
  expect(frames.waiting.size).toBe(0);
});

test("focusing nothing, or an item the scene hasn't, marks no label and moves nothing", () => {
  const { stage, host } = open("reduced");
  const target = stage.target;

  stage.focus("8");
  stage.focus(null);
  const moved = stage.target;
  stage.focus("99");

  expect(host.querySelectorAll(".l3.sel")).toHaveLength(0);
  expect(stage.target).toEqual(moved);
  expect(moved).not.toEqual(target);
});

test("a double-click on an item picks it; on empty space, nothing", () => {
  const { stage, renderer, picked } = open("reduced");
  stage.resize({ width: 800, height: 600 });
  stage.focus("8");

  renderer.domElement.dispatchEvent(
    new MouseEvent("dblclick", { clientX: 400, clientY: 300, bubbles: true }),
  );
  renderer.domElement.dispatchEvent(
    new MouseEvent("dblclick", { clientX: 2, clientY: 2, bubbles: true }),
  );

  expect(picked).toEqual(["8"]);
});

test("WebGL lost tells the host, keeping the browser from restoring it", () => {
  const { renderer, lost } = open();
  const event = new Event("webglcontextlost", { cancelable: true });

  renderer.domElement.dispatchEvent(event);

  expect(lost).toEqual([1]);
  expect(event.defaultPrevented).toBe(true);
});

test("showing a scene again draws it in place of the last, keeping the camera", () => {
  const { stage, host } = open("reduced");
  stage.focus("8");
  const target = stage.target;

  stage.show({ ...SCENE, tunnel: { ...SCENE.tunnel, labels: SCENE.tunnel.labels.slice(0, 1) } });

  expect(host.querySelectorAll(".l3[data-task]")).toHaveLength(1);
  expect(stage.target).toEqual(target);
});

test("recolouring draws the scene again in the colours read now, keeping the camera", () => {
  const host = document.body.appendChild(document.createElement("figure"));
  const renderer = new FakeRenderer();
  const colour = { now: "#445566" };
  const wiring = {
    makeRenderer: () => renderer,
    frames: new FakeFrames(),
    readToken: () => colour.now,
  };
  const stage = kit.openStage(host, wiring, { onPick: () => {}, onLost: () => {} }, "reduced");
  stage.show(SCENE);
  stage.focus("8");
  const target = (stage as ThreeStage).target;

  colour.now = "#112233";
  stage.recolour();

  const colours = listMeshColours(renderer);
  expect(colours).toContain("112233");
  expect(colours).not.toContain("445566");
  expect((stage as ThreeStage).target).toEqual(target);
});

test("before anything is shown, a recolour, a focus or a double-click does nothing", () => {
  const host = document.body.appendChild(document.createElement("figure"));
  const renderer = new FakeRenderer();
  const wiring = { makeRenderer: () => renderer, frames: new FakeFrames(), readToken: () => "" };
  const picked: string[] = [];
  const hooks = { onPick: (id: string) => picked.push(id), onLost: () => {} };
  const stage = kit.openStage(host, wiring, hooks, "reduced");
  const before = renderer.renders;

  stage.focus("8");
  renderer.domElement.dispatchEvent(new MouseEvent("dblclick", { clientX: 480, clientY: 270 }));
  stage.recolour();

  expect(renderer.renders).toBe(before);
  expect(picked).toEqual([]);
});

test("disposing frees the renderer, stops the frames and takes the canvas and labels away", () => {
  const { stage, host, renderer, frames } = open();

  stage.dispose();
  renderer.domElement.dispatchEvent(new Event("pointerdown"));

  expect(renderer.disposed).toBe(true);
  expect(frames.waiting.size).toBe(0);
  expect(host.children).toHaveLength(0);
});

/** A known tree, each disposable in it listed in `held`, some shared, its label `element`. */
function makeTree() {
  const geometry = new BoxGeometry();
  const materials = [new MeshBasicMaterial(), new MeshStandardMaterial()];
  const map = new DataTexture();
  const spriteMaterial = new SpriteMaterial({ map });
  const element = document.createElement("div");
  element.className = "known";
  const root = new Group().add(
    new Mesh(geometry, materials),
    new Mesh(geometry, materials[1]),
    new Sprite(spriteMaterial),
    new Sprite(spriteMaterial),
    new CSS2DObject(element),
  );
  const held = [geometry, ...materials, map, spriteMaterial];
  const content: SceneContent = {
    root,
    picks: [],
    pulses: [],
    anchors: new Map(),
    labels: new Map([["1", element]]),
    centre: new Vector3(),
    reach: 1,
  };
  return { content, element, disposals: held.map((each) => vi.spyOn(each, "dispose")) };
}

test("showing a new scene, then disposing, frees each tree's geometries, materials, textures and labels once", () => {
  const host = document.body.appendChild(document.createElement("figure"));
  const trees = [makeTree(), makeTree()];
  const built = [...trees];
  const wiring = {
    makeRenderer: () => new FakeRenderer(),
    frames: new FakeFrames(),
    readToken: () => "",
  };
  const hooks = { onPick: () => {}, onLost: () => {} };
  const stage = new ThreeStage(host, wiring, hooks, {
    motion: "reduced",
    build: () => (built.shift() as ReturnType<typeof makeTree>).content,
  });
  const [first, second] = trees as [ReturnType<typeof makeTree>, ReturnType<typeof makeTree>];

  stage.show(SCENE);
  expect(document.body.contains(first.element)).toBe(true);
  stage.show(SCENE);
  expect(first.disposals.map((each) => each.mock.calls.length)).toEqual([1, 1, 1, 1, 1]);
  expect(document.body.contains(first.element)).toBe(false);
  expect(second.disposals.map((each) => each.mock.calls.length)).toEqual([0, 0, 0, 0, 0]);
  stage.dispose();

  expect(second.disposals.map((each) => each.mock.calls.length)).toEqual([1, 1, 1, 1, 1]);
  expect(second.element.isConnected).toBe(false);
});

test("a variable reading as nothing is grey, else its own colour", () => {
  const palette = readPalette((name) => (name === "--warn" ? "#b45309" : ""));

  expect(palette("--warn").getHexString()).toBe("b45309");
  expect(palette("--gone").getHexString()).toBe("888888");
});

test("left out, the renderer is Three.js's WebGL one, which jsdom can't give a context", () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  const host = document.body.appendChild(document.createElement("figure"));
  const wiring = { frames: new FakeFrames(), readToken: () => "" };

  expect(() =>
    kit.openStage(host, wiring, { onPick: () => {}, onLost: () => {} }, "full"),
  ).toThrow();
  vi.restoreAllMocks();
});

test("a held line's label reads as a warning", () => {
  const { host } = open();

  expect(host.querySelector('.l3[data-task="10"]')?.className).toBe("l3 warn");
});

/** The glow texture of the running head in the scene `renderer` last rendered. */
function findGlow(renderer: FakeRenderer): Texture | null | undefined {
  const sprites: Sprite[] = [];
  renderer.scene?.traverse((each) => {
    if (each instanceof Sprite) {
      sprites.push(each);
    }
  });
  return sprites[0]?.material.map;
}

test("the glow texture lasts across scenes and recolours, and goes with the stage", () => {
  const { stage, renderer } = open("reduced");
  const glow = findGlow(renderer) as Texture;
  const disposal = vi.spyOn(glow, "dispose");

  stage.show(SCENE);
  stage.recolour();
  expect(findGlow(renderer)).toBe(glow);
  expect(disposal).not.toHaveBeenCalled();
  stage.dispose();

  expect(disposal).toHaveBeenCalledTimes(1);
});

test("a scene's shared materials and geometries are freed once as it's replaced", () => {
  const { stage, renderer } = open("reduced");
  const held = new Set<{ dispose(): void }>();
  renderer.scene?.traverse((each) => {
    const { geometry, material } = each as Partial<Mesh>;
    for (const one of [geometry, material].flat()) {
      if (one !== undefined) {
        held.add(one);
      }
    }
  });
  const disposals = [...held].map((each) => vi.spyOn(each, "dispose"));

  stage.show(SCENE);

  expect(disposals.map((each) => each.mock.calls.length)).toEqual(disposals.map(() => 1));
});
