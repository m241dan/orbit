/** Flow's 3D stage over the real Three.js code, drawing through a fake renderer on frames run by hand. */

import {
  BoxGeometry,
  type BufferGeometry,
  DataTexture,
  Group,
  Material,
  Mesh,
  MeshBasicMaterial,
  MeshStandardMaterial,
  type Object3D,
  type PerspectiveCamera,
  Sprite,
  SpriteMaterial,
  type Texture,
  Vector3,
} from "three";
import { CSS2DObject } from "three/addons/renderers/CSS2DRenderer.js";
import type { TaskState } from "../../../protocol";
import { FakeFrames, FakeRenderer, listMeshColours } from "../../../testing/three";
import { type FlowContext, selectFlowTasks } from "../../../view/flow/filters";
import { fitScene, measureMargin, VIEW_ANGLES } from "../../../view/flow/framing";
import { buildMetro } from "../../../view/flow/metro";
import { layoutMetro3d } from "../../../view/flow/metro3d";
import { LANDED_SPOKE } from "../../../view/flow/orbital";
import type { Point3 } from "../../../view/flow/space3d";
import { buildTrace } from "../../../view/flow/trace";
import { layoutTrace3d, type Trace3d } from "../../../view/flow/trace3d";
import { kit } from "./kit";
import { FLY_MS, makeWhole, readPalette, type SceneContent, ThreeStage } from "./stage";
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
  window: "session",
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

test("a card over the scene, measured as the camera fits, shifts the target towards its side", () => {
  const host = document.body.appendChild(document.createElement("figure"));
  const card = host.appendChild(document.createElement("aside"));
  card.className = "flow-legend";
  card.getBoundingClientRect = () => new DOMRect(700, 0, 260, 540);
  const renderer = new FakeRenderer();
  const wiring = { makeRenderer: () => renderer, frames: new FakeFrames(), readToken: () => "" };
  const stage = kit.openStage(host, wiring, { onPick: () => {}, onLost: () => {} }, "reduced");

  stage.show(SCENE);

  const fitted = fitScene(SCENE.tunnel.outline, {
    aspect: 960 / 540,
    fov: 40,
    angle: VIEW_ANGLES.metro,
    margin: measureMargin("metro", { width: 960, height: 540 }),
    cards: [{ corner: "top-right", width: 260 / 960, height: 1 }],
  });
  expect((stage as ThreeStage).target.distanceTo(new Vector3(...fitted.target))).toBeLessThan(1e-6);
});

test("a stage puts its canvas and labels in the host, and draws the scene", () => {
  const { host, renderer } = open();

  expect(host.querySelector("canvas.flow-canvas")).toBe(renderer.domElement);
  expect(host.querySelector('.l3[data-task="7"]')?.textContent).toBe("#7 token bucket");
  expect(host.querySelector('.l3[data-task="9"]')?.className).toBe("l3 err");
  expect(renderer.renders).toBeGreaterThan(0);
});

test("a skyline labels each task group's row at its left edge", () => {
  const { stage, host } = open();
  const nothingHeld: FlowContext = { ...CONTEXT, waitingToMerge: [] };
  const landed: TaskState = {
    id: "7",
    status: "completed",
    task: { prompt: "token bucket" },
    started_at: "2026-12-09T10:00:00Z",
    ended_at: "2026-12-09T10:20:00Z",
  };
  const trace = buildTrace(
    selectFlowTasks([landed], "all", nothingHeld),
    nothingHeld,
    Date.parse("2026-12-09T10:30:00Z"),
    "session",
    "UTC",
  );

  stage.show({ tab: "trace", skyline: layoutTrace3d(trace), window: "session" });

  const rows = [...host.querySelectorAll(".l3.row")];
  expect(rows.map((row) => [row.className, row.textContent])).toEqual([["l3 plain row", "#7"]]);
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
  expect(stage.target.distanceTo(target)).toBeLessThan(1e-9);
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

  const { tunnel } = SCENE;
  const first = <T extends { readonly id: string }>(each: readonly T[]) =>
    each.filter((one) => one.id === "7");
  stage.show({
    ...SCENE,
    tunnel: {
      ...tunnel,
      paths: first(tunnel.paths),
      markers: first(tunnel.markers),
      labels: first(tunnel.labels),
    },
  });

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
  const part = {
    root,
    picks: [],
    pulses: [],
    anchors: new Map(),
    labels: new Map([["1", element]]),
  };
  const content: SceneContent = makeWhole("tree", part, [
    [0, 0, 0],
    [1, 1, 1],
  ]);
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

/** The geometries and materials under `root`, each once. */
function listHeld(root: Object3D | null | undefined): Set<{ dispose(): void }> {
  const held = new Set<{ dispose(): void }>();
  root?.traverse((each) => {
    const { geometry, material } = each as Partial<Mesh>;
    for (const one of [geometry, material].flat()) {
      if (one !== undefined) {
        held.add(one);
      }
    }
  });
  return held;
}

test("a scene's shared materials and geometries are freed once as a recolour replaces it", () => {
  const { stage, renderer } = open("reduced");
  const disposals = [...listHeld(renderer.scene)].map((each) => vi.spyOn(each, "dispose"));

  stage.recolour();

  expect(disposals.map((each) => each.mock.calls.length)).toEqual(disposals.map(() => 1));
});

test("showing the same scene again keeps every object and frees nothing", () => {
  const { stage, renderer } = open("reduced");
  const disposals = [...listHeld(renderer.scene)].map((each) => vi.spyOn(each, "dispose"));
  const marker = findMarker(renderer, "7");

  stage.show({
    ...SCENE,
    tunnel: layoutMetro3d(buildMetro(selectFlowTasks(TASKS, "all", CONTEXT), CONTEXT)),
  });

  expect(findMarker(renderer, "7")).toBe(marker);
  expect(disposals.filter((each) => each.mock.calls.length > 0)).toEqual([]);
});

/** The marker of the line `id` in the scene `renderer` last rendered. */
function findMarker(renderer: FakeRenderer, id: string): Object3D | undefined {
  return renderer.scene
    ?.getObjectsByProperty("type", "Mesh")
    .find((each) => each.userData.item === id);
}

/** The geometry of the line `id`'s first tube, in its part beside its marker. */
function findTube(renderer: FakeRenderer, id: string): BufferGeometry {
  const line = findMarker(renderer, id)?.parent as Object3D;
  return (line.children[0] as Mesh).geometry;
}

/** Metro's tunnel of `TASKS` with the task `id` running. */
function startTask(id: string): Scene3d {
  const tasks = TASKS.map((task) =>
    task.id === id ? { ...task, status: "running" as const } : task,
  );
  return {
    tab: "metro",
    window: "session",
    tunnel: layoutMetro3d(buildMetro(selectFlowTasks(tasks, "all", CONTEXT), CONTEXT)),
  };
}

test("showing a scene with one line changed keeps the other lines' objects and frees only the changed line's", () => {
  const { stage, host, renderer } = open("reduced");
  const others = ["7", "8", "9", "10", "11"];
  const markers = others.map((id) => findMarker(renderer, id));
  const labels = others.map((id) => host.querySelector(`.l3[data-task="${id}"]`));
  const changed = listHeld(findMarker(renderer, "12")?.parent);
  const kept = new Set(others.flatMap((id) => [...listHeld(findMarker(renderer, id)?.parent)]));
  const tube = findTube(renderer, "12");
  const freed = [...changed].filter((one) => !kept.has(one)).map((one) => vi.spyOn(one, "dispose"));
  const untouched = [...kept].map((one) => vi.spyOn(one, "dispose"));
  const oldLabel = host.querySelector('.l3[data-task="12"]');

  stage.show(startTask("12"));

  expect(others.map((id) => findMarker(renderer, id))).toEqual(markers);
  expect(markers.every((marker, at) => marker === findMarker(renderer, others[at] as string))).toBe(
    true,
  );
  expect(others.map((id) => host.querySelector(`.l3[data-task="${id}"]`))).toEqual(labels);
  expect(
    labels.every((label, at) => label === host.querySelector(`.l3[data-task="${others[at]}"]`)),
  ).toBe(true);
  expect(freed.map((each) => each.mock.calls.length)).toEqual(freed.map(() => 1));
  expect(freed.length).toBeGreaterThan(0);
  expect(changed.has(tube)).toBe(true);
  expect(untouched.filter((each) => each.mock.calls.length > 0)).toEqual([]);
  expect(oldLabel?.isConnected).toBe(false);
  expect(host.querySelectorAll('.l3[data-task="12"]')).toHaveLength(1);
});

test("a line that left the scene is taken out and freed, its label off the page", () => {
  const { stage, host, renderer } = open("reduced");
  const tunnel = SCENE.tunnel;
  const marker = findMarker(renderer, "12");
  const tube = findTube(renderer, "12");
  const disposal = vi.spyOn(tube, "dispose");
  const kept = findMarker(renderer, "7");
  const without = <T extends { readonly id: string }>(each: readonly T[]) =>
    each.filter((one) => one.id !== "12");

  stage.show({
    tab: "metro",
    window: "session",
    tunnel: {
      ...tunnel,
      paths: without(tunnel.paths),
      markers: without(tunnel.markers),
      labels: without(tunnel.labels),
    },
  });

  expect(disposal).toHaveBeenCalledTimes(1);
  expect(findMarker(renderer, "12")).toBeUndefined();
  expect(marker?.parent?.parent).toBeNull();
  expect(findMarker(renderer, "7")).toBe(kept);
  expect(host.querySelector('.l3[data-task="12"]')).toBeNull();
});

test("a double-click picks a line drawn on a later show, the camera flown to it", () => {
  const { stage, renderer, picked } = open("reduced");
  stage.resize({ width: 800, height: 600 });
  const target = stage.target;

  stage.show(startTask("12"));
  stage.focus("12");
  renderer.domElement.dispatchEvent(
    new MouseEvent("dblclick", { clientX: 400, clientY: 300, bubbles: true }),
  );

  expect(picked).toEqual(["12"]);
  expect(stage.target).not.toEqual(target);
});

/** A skyline of two blocks of one token on the path and one of another, a wire and two ticks. */
const SKYLINE: Trace3d = {
  blocks: ["7", "8", "9"].map((task, at) => ({
    key: task,
    task,
    kind: "code",
    token: at < 2 ? "--role-1" : "--role-2",
    centre: [at, 0.5, 0],
    size: [1, 1, 1],
    mark: at < 2 ? "path" : "none",
  })),
  path: [
    [0, 1, 0],
    [1, 1, 0],
    [2, 1, 0],
  ],
  labels: [],
  rows: [],
  ticks: [0, 2].map((at) => ({
    label: `10:0${at}`,
    at: [at, 0, 2],
    ends: [
      [at, 0, -1],
      [at, 0, 1],
    ],
  })),
  now: null,
  held: null,
  shares: [],
  summary: null,
  anchors: new Map(),
  outline: [
    [0, 0, 0],
    [2, 1, 1],
  ],
  items: ["7", "8", "9"],
};

test("disposing a Trace scene frees each of its shared materials exactly once", () => {
  const { stage, renderer } = open("reduced");
  stage.show({ tab: "trace", skyline: SKYLINE, window: "session" });
  const held = listHeld(renderer.scene);
  const materials = [...held].filter((one) => one instanceof Material);
  const disposals = [...held].map((each) => vi.spyOn(each, "dispose"));

  stage.dispose();

  expect(materials).toHaveLength(5);
  expect(disposals.map((each) => each.mock.calls.length)).toEqual(disposals.map(() => 1));
});

/** Metro's tunnel of `TASKS` in Live, its now plane moved `by` along the time axis. */
function moveNow(by: number): Extract<Scene3d, { readonly tab: "metro" }> {
  const tunnel = layoutMetro3d(buildMetro(selectFlowTasks(TASKS, "all", CONTEXT), CONTEXT));
  const [x, y, z] = tunnel.now.at;
  return {
    tab: "metro",
    window: "live",
    tunnel: { ...tunnel, now: { ...tunnel.now, at: [x + by, y, z] } },
  };
}

/** Where `point` lands on the view of the camera `renderer` last drew with, from -1 to 1 across and up. */
function findOnView(renderer: FakeRenderer, point: Point3): Vector3 {
  const camera = renderer.camera as PerspectiveCamera;
  camera.updateMatrixWorld();
  return new Vector3(...point).project(camera);
}

test("in Live, showing Metro again with its now plane moved by a tick moves the camera to keep it in view", () => {
  const { stage, renderer } = open("reduced");
  stage.show(moveNow(0));
  const target = stage.target;
  const moved = moveNow(2);

  stage.show(moved);

  const { x, y } = findOnView(renderer, moved.tunnel.now.at);
  expect(stage.target).not.toEqual(target);
  expect(Math.abs(x)).toBeLessThan(1);
  expect(Math.abs(y)).toBeLessThan(1);
});

test("in Live, once the pointer moves the camera, Metro's now plane moving leaves it where it is", () => {
  const { stage, renderer } = open("reduced");
  stage.show(moveNow(0));
  renderer.domElement.dispatchEvent(new Event("pointerdown"));
  const target = stage.target;
  const position = (renderer.camera as PerspectiveCamera).position.clone();

  stage.show(moveNow(40));

  expect(stage.target).toEqual(target);
  expect((renderer.camera as PerspectiveCamera).position).toEqual(position);
});

test("in Session, Metro's now plane moving leaves the fitted camera where it is", () => {
  const { stage } = open("reduced");
  const target = stage.target;

  stage.show({ ...moveNow(40), window: "session" });

  expect(stage.target).toEqual(target);
});

test("in Live, the camera fits a skyline's now plane along with its outline", () => {
  const { stage, renderer } = open("reduced");
  const now: Point3 = [30, 0, 0];

  stage.show({
    tab: "trace",
    skyline: { ...SKYLINE, now: { at: now, width: 2, height: 1 } },
    window: "live",
  });

  const { x, y } = findOnView(renderer, now);
  expect(Math.abs(x)).toBeLessThan(1);
  expect(Math.abs(y)).toBeLessThan(1);
});

/** The camera's azimuth around its target, in degrees, as `VIEW_ANGLES` counts it. */
function readAzimuth(stage: ThreeStage, renderer: FakeRenderer): number {
  const offset = (renderer.camera as PerspectiveCamera).position.clone().sub(stage.target);
  return (Math.atan2(offset.x, offset.z) * 180) / Math.PI;
}

/** Run `count` frames of `frames`, one every 16ms. */
function runFrames(frames: FakeFrames, count: number): void {
  for (const at of Array.from({ length: count }, (_, index) => index)) {
    frames.run(at * 16);
  }
}

test("in Live, Metro's camera following now keeps the angle it has turned to", () => {
  const { stage, renderer, frames } = open();
  stage.show(moveNow(0));
  runFrames(frames, 300);
  const turned = readAzimuth(stage, renderer);
  const moved = moveNow(2);

  stage.show(moved);

  const { x, y } = findOnView(renderer, moved.tunnel.now.at);
  expect(Math.abs(turned - VIEW_ANGLES.metro.azimuth)).toBeGreaterThan(5);
  expect(readAzimuth(stage, renderer)).toBeCloseTo(turned, 0);
  expect(Math.abs(x)).toBeLessThan(1);
  expect(Math.abs(y)).toBeLessThan(1);
});

/** A Live skyline whose now plane stands at `now`. */
function showSkyline(now: Point3): Scene3d {
  return {
    tab: "trace",
    skyline: { ...SKYLINE, now: { at: now, width: 2, height: 1 } },
    window: "live",
  };
}

test("in Live, Trace's camera following now keeps the angle it has turned to", () => {
  const { stage, renderer, frames } = open();
  stage.show(showSkyline([3, 0, 0]));
  runFrames(frames, 300);
  const turned = readAzimuth(stage, renderer);
  const now: Point3 = [3.2, 0, 0];

  stage.show(showSkyline(now));

  const { x, y } = findOnView(renderer, now);
  expect(Math.abs(turned - VIEW_ANGLES.trace.azimuth)).toBeGreaterThan(5);
  expect(readAzimuth(stage, renderer)).toBeCloseTo(turned, 0);
  expect(Math.abs(x)).toBeLessThan(1);
  expect(Math.abs(y)).toBeLessThan(1);
});

/** Two tasks at 12:00 on the day, one landed long before Live's window, one landed within it. */
const LIVE_NOW = Date.parse("2026-12-09T12:00:00Z");
const LIVE_TASKS: TaskState[] = [
  {
    id: "7",
    status: "completed",
    task: { prompt: "token bucket" },
    started_at: "2026-12-09T10:00:00Z",
    ended_at: "2026-12-09T10:20:00Z",
  },
  {
    id: "8",
    status: "completed",
    task: { prompt: "wire limiter" },
    started_at: "2026-12-09T11:40:00Z",
    ended_at: "2026-12-09T11:50:00Z",
  },
];
const LIVE_HELD: FlowContext = { ...CONTEXT, waitingToMerge: [] };

test.each<[string, () => Scene3d]>([
  [
    "Metro",
    () => ({
      tab: "metro",
      window: "live",
      tunnel: layoutMetro3d(
        buildMetro(selectFlowTasks(LIVE_TASKS, "all", LIVE_HELD), LIVE_HELD, "live", LIVE_NOW),
      ),
    }),
  ],
  [
    "Trace",
    () => ({
      tab: "trace",
      window: "live",
      skyline: layoutTrace3d(
        buildTrace(selectFlowTasks(LIVE_TASKS, "all", LIVE_HELD), LIVE_HELD, LIVE_NOW, "live"),
      ),
    }),
  ],
])("in Live, %s draws its history's summary, selected as the landed item", (_, scene) => {
  const { stage, host } = open("reduced");
  stage.show(scene());

  stage.focus(LANDED_SPOKE);

  const summary = host.querySelector(`.l3[data-task="${LANDED_SPOKE}"]`);
  expect(summary?.textContent).toBe("1 landed earlier");
  expect(summary?.classList.contains("sel")).toBe(true);
  expect(host.querySelector('.l3[data-task="8"]')?.classList.contains("sel")).toBe(false);
});

test("a double-click on Live Metro's summary picks the landed item", () => {
  const { stage, renderer, picked } = open("reduced");
  stage.resize({ width: 800, height: 600 });
  stage.show({
    tab: "metro",
    window: "live",
    tunnel: layoutMetro3d(
      buildMetro(selectFlowTasks(LIVE_TASKS, "all", LIVE_HELD), LIVE_HELD, "live", LIVE_NOW),
    ),
  });
  stage.focus(LANDED_SPOKE);

  renderer.domElement.dispatchEvent(
    new MouseEvent("dblclick", { clientX: 400, clientY: 300, bubbles: true }),
  );

  expect(picked).toEqual([LANDED_SPOKE]);
});
