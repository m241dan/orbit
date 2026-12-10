/** Flow's 3D host: loading Three.js once, drawing, moving, picking and freeing what it made. */

import { act, render, screen } from "@testing-library/react";
import { type Camera, Mesh, type Scene, Vector3 } from "three";
import type { TaskState } from "../../../protocol";
import { FakeMedia } from "../../../testing/fakes";
import { FakeRenderer, listMeshColours, makeFakeThree } from "../../../testing/three";
import { type FlowContext, selectFlowTasks } from "../../../view/flow/filters";
import { fitScene, measureMargin, type Tab3d, VIEW_ANGLES } from "../../../view/flow/framing";
import { buildMetro } from "../../../view/flow/metro";
import { layoutMetro3d } from "../../../view/flow/metro3d";
import { buildOrbital } from "../../../view/flow/orbital";
import { layoutOrbital3d, listOrbitalStrips } from "../../../view/flow/orbital3d";
import type { Point3 } from "../../../view/flow/space3d";
import { buildTrace } from "../../../view/flow/trace";
import { layoutTrace3d } from "../../../view/flow/trace3d";
import type { Theme } from "../../../view/theme";
import { browserThree, readCssToken } from "./browser";
import { FlowScene } from "./FlowScene";
import { loadThreeKit, makeLoader } from "./load";
import { REDUCED_MOTION_QUERY, type Scene3d, type SceneWiring, type StageWiring } from "./wiring";

const NOTHING_HELD: FlowContext = {
  waitingToMerge: [],
  mergeHolds: [],
  heldAgents: [],
  agentTasks: new Map(),
};

const SCENE: Scene3d = {
  tab: "metro",
  window: "session",
  tunnel: layoutMetro3d(
    buildMetro(
      selectFlowTasks(
        [
          { id: "7", status: "completed", task: { prompt: "token bucket" } },
          { id: "8", status: "running", task: { prompt: "wire limiter" } },
        ],
        "all",
        NOTHING_HELD,
      ),
      NOTHING_HELD,
    ),
  ),
};

/** Flow's 3D faked, its media as `media` says, each colour read through `readToken`. */
function makeWiring(media = new FakeMedia(), readToken?: StageWiring["readToken"]) {
  const fake = makeFakeThree(readToken);
  const wiring: SceneWiring = { ...fake.three, media };
  return { ...fake, wiring };
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

/** Settle `wiring`'s loading of Three.js and the stage opening. */
async function settle(wiring: SceneWiring): Promise<void> {
  await act(async () => {
    await wiring.load().catch(() => {});
  });
}

/**
 * The host drawing `scene` through `wiring` in the light theme, `chosen` marked, picks and losses
 * recorded.
 */
function draw(wiring: SceneWiring, chosen: string | null = null, scene: Scene3d = SCENE) {
  const picked: string[] = [];
  const lost: number[] = [];
  const props = {
    scene,
    chosen,
    label: "Metro in 3D",
    theme: "light" as Theme,
    wiring,
    onPick: (id: string) => picked.push(id),
    onLost: () => lost.push(1),
  };
  const view = render(<FlowScene {...props} />);
  const redraw = (changed: Partial<typeof props>) =>
    view.rerender(<FlowScene {...props} {...changed} />);
  return {
    ...view,
    picked,
    lost,
    choose: (id: string | null) => redraw({ chosen: id }),
    reshow: (shown: Scene3d) => redraw({ scene: shown }),
    retheme: (theme: Theme) => redraw({ theme }),
  };
}

/** Colours read as `theme` says: one for the dark theme, another for the light. */
function readThemed(theme: { readonly shown: Theme }): StageWiring["readToken"] {
  return () => (theme.shown === "dark" ? "#112233" : "#445566");
}

test("drawn, it loads Three.js, puts a canvas in the drawing area and renders the scene", async () => {
  const { wiring, renderers, imports } = makeWiring();

  draw(wiring);
  await settle(wiring);

  const figure = screen.getByRole("figure", { name: "Metro in 3D" });
  expect(figure.querySelector("canvas")).toBe(renderers[0]?.domElement);
  expect(figure.querySelector('[data-task="7"]')?.textContent).toBe("#7 token bucket");
  expect(renderers[0]?.renders).toBeGreaterThan(0);
  expect(imports.count).toBe(1);
});

test("it marks the drawing area drawn only once the stage has rendered the scene", async () => {
  const { wiring, renderers } = makeWiring();

  draw(wiring);
  const figure = screen.getByRole("figure", { name: "Metro in 3D" });
  expect(figure.hasAttribute("data-drawn")).toBe(false);
  await settle(wiring);

  expect(figure.getAttribute("data-drawn")).toBe("true");
  expect(renderers[0]?.renders).toBeGreaterThan(0);
});

test("drawn again after going, it doesn't import Three.js again", async () => {
  const { wiring, renderers, imports } = makeWiring();

  draw(wiring).unmount();
  await settle(wiring);
  draw(wiring);
  await settle(wiring);

  expect(imports.count).toBe(1);
  expect(renderers).toHaveLength(1);
});

test("a pointer event stops the auto-turn", async () => {
  const { wiring, renderers, frames } = makeWiring();
  draw(wiring);
  await settle(wiring);
  expect(frames.waiting.size).toBe(1);

  renderers[0]?.domElement.dispatchEvent(new Event("pointerdown"));

  expect(frames.waiting.size).toBe(0);
});

test("under reduced motion no turn is scheduled, and it turns once motion is allowed", async () => {
  const media = new FakeMedia({ [REDUCED_MOTION_QUERY]: true });
  const { wiring, frames } = makeWiring(media);
  draw(wiring);
  await settle(wiring);
  expect(frames.waiting.size).toBe(0);

  act(() => media.set(REDUCED_MOTION_QUERY, false));

  expect(frames.waiting.size).toBe(1);
});

test("choosing an item, as j and k do, flies the camera to it and marks its label", async () => {
  const media = new FakeMedia({ [REDUCED_MOTION_QUERY]: true });
  const { wiring, frames } = makeWiring(media);
  const { choose } = draw(wiring);
  await settle(wiring);

  choose("8");

  expect(document.querySelector('[data-task="8"]')?.classList.contains("sel")).toBe(true);
  expect(frames.waiting.size).toBe(0);
  act(() => media.set(REDUCED_MOTION_QUERY, false));
  choose("7");
  expect(frames.waiting.size).toBe(1);
});

test("a theme change draws the scene again in the new theme's colours", async () => {
  const theme = { shown: "light" as Theme };
  const reduced = new FakeMedia({ [REDUCED_MOTION_QUERY]: true });
  const { wiring, renderers } = makeWiring(reduced, readThemed(theme));
  const { retheme } = draw(wiring);
  await settle(wiring);
  expect(listMeshColours(renderers[0])).toContain("445566");

  theme.shown = "dark";
  retheme("dark");

  const colours = listMeshColours(renderers[0]);
  expect(colours).toContain("112233");
  expect(colours).not.toContain("445566");
});

test("a theme change before Three.js loads draws in the new theme once it has", async () => {
  const theme = { shown: "light" as Theme };
  const { wiring, renderers } = makeWiring(new FakeMedia(), readThemed(theme));
  const { retheme } = draw(wiring);

  theme.shown = "dark";
  retheme("dark");
  await settle(wiring);

  expect(listMeshColours(renderers[0])).toContain("112233");
});

/** Where the camera stands fitting `outline` of `tab` to the default drawing area, with no cards. */
function fitAt(tab: Tab3d, outline: readonly Point3[]): Vector3 {
  const framing = fitScene(outline, {
    aspect: 960 / 540,
    fov: 40,
    angle: VIEW_ANGLES[tab],
    margin: measureMargin(tab, { width: 960, height: 540 }),
    cards: [],
  });
  return new Vector3(...framing.position);
}

/** Where the camera `renderer` last rendered through stands. */
function findCamera(renderer: FakeRenderer | undefined): Vector3 {
  return renderer?.camera?.position.clone() ?? new Vector3(Number.NaN);
}

/** `SCENE` with its outline twice as long along time. */
const LONGER: Scene3d = {
  ...SCENE,
  tunnel: {
    ...SCENE.tunnel,
    outline: SCENE.tunnel.outline.map(([x, y, z]) => [2 * x, y, z] as const),
  },
};

test("building a scene fits the camera to its outline from its tab's angle", async () => {
  const { wiring, renderers } = makeWiring(new FakeMedia({ [REDUCED_MOTION_QUERY]: true }));
  draw(wiring);
  await settle(wiring);

  expect(findCamera(renderers[0]).distanceTo(fitAt("metro", SCENE.tunnel.outline))).toBeLessThan(
    1e-6,
  );
});

/** A `ResizeObserver` that never reports a resize, so only the area's first measure sizes it. */
class SilentResizeObserver {
  observe(): void {}

  disconnect(): void {}
}

/**
 * A renderer keeping the size it had, and where the camera stood, as it first rendered the meshes
 * of a scene.
 */
class FirstSceneRenderer extends FakeRenderer {
  first: {
    readonly size: FakeRenderer["sizes"][number] | undefined;
    readonly position: Vector3;
  } | null = null;

  override render(scene: Scene, camera: Camera): void {
    super.render(scene, camera);
    if (this.first === null && listMeshScales(this).length > 0) {
      this.first = { size: this.sizes.at(-1), position: camera.position.clone() };
    }
  }
}

test("the stage is sized to the area's first measure before the camera first fits", async () => {
  vi.stubGlobal("ResizeObserver", SilentResizeObserver);
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (
    this: HTMLElement,
  ) {
    return this.classList.contains("flow-scene")
      ? new DOMRect(0, 0, 600, 800)
      : new DOMRect(0, 0, 0, 0);
  });
  const { wiring } = makeWiring(new FakeMedia({ [REDUCED_MOTION_QUERY]: true }));
  const renderer = new FirstSceneRenderer();
  const sized: SceneWiring = {
    ...wiring,
    stage: { ...wiring.stage, makeRenderer: () => renderer },
  };

  draw(sized);
  await settle(sized);

  const fitted = fitScene(SCENE.tunnel.outline, {
    aspect: 600 / 800,
    fov: 40,
    angle: VIEW_ANGLES.metro,
    margin: measureMargin("metro", { width: 600, height: 800 }),
    cards: [],
  });
  expect(renderer.first?.size).toEqual({ width: 600, height: 800 });
  expect(
    renderer.first?.position.distanceTo(new Vector3(...fitted.position)) ?? Number.NaN,
  ).toBeLessThan(1e-6);
});

test("a layout much changed while the camera stays where fitted fits it again", async () => {
  const { wiring, renderers } = makeWiring(new FakeMedia({ [REDUCED_MOTION_QUERY]: true }));
  const { reshow } = draw(wiring);
  await settle(wiring);

  reshow(LONGER);

  expect(findCamera(renderers[0]).distanceTo(fitAt("metro", LONGER.tunnel.outline))).toBeLessThan(
    1e-6,
  );
});

test("after a pointer drag, a new layout leaves the camera where the user put it", async () => {
  const { wiring, renderers } = makeWiring(new FakeMedia({ [REDUCED_MOTION_QUERY]: true }));
  const { reshow } = draw(wiring);
  await settle(wiring);
  const fitted = findCamera(renderers[0]);

  renderers[0]?.domElement.dispatchEvent(new Event("pointerdown"));
  reshow(LONGER);

  expect(findCamera(renderers[0])).toEqual(fitted);
});

test("after a pointer drag, switching tabs fits the camera to the new tab's scene", async () => {
  const { wiring, renderers } = makeWiring(new FakeMedia({ [REDUCED_MOTION_QUERY]: true }));
  const { reshow } = draw(wiring);
  await settle(wiring);
  const skyline = layoutTrace3d(
    buildTrace(
      selectFlowTasks(
        [
          {
            id: "7",
            status: "completed",
            task: { prompt: "token bucket" },
            started_at: "2026-12-09T10:00:00Z",
            ended_at: "2026-12-09T10:20:00Z",
          },
        ],
        "all",
        NOTHING_HELD,
      ),
      NOTHING_HELD,
      Date.parse("2026-12-09T10:30:00Z"),
      "session",
      "UTC",
    ),
  );

  renderers[0]?.domElement.dispatchEvent(new Event("pointerdown"));
  reshow({ tab: "trace", skyline, window: "session" });

  expect(findCamera(renderers[0]).distanceTo(fitAt("trace", skyline.outline))).toBeLessThan(1e-6);
});

test("a webglcontextlost event tells the host", async () => {
  const { wiring, renderers } = makeWiring();
  const { lost } = draw(wiring);
  await settle(wiring);

  renderers[0]?.domElement.dispatchEvent(new Event("webglcontextlost", { cancelable: true }));

  expect(lost).toEqual([1]);
});

test("unmounting disposes the renderer and stops the frames", async () => {
  const { wiring, renderers, frames } = makeWiring();
  const { unmount } = draw(wiring);
  await settle(wiring);

  unmount();

  expect(renderers[0]?.disposed).toBe(true);
  expect(frames.waiting.size).toBe(0);
});

test("Three.js failing to load tells the host, as WebGL lost does", async () => {
  const { wiring } = makeWiring();
  const failing: SceneWiring = { ...wiring, load: () => Promise.reject(new Error("offline")) };

  const { lost } = draw(failing);
  await settle(failing);

  expect(lost).toEqual([1]);
});

test("gone before Three.js loads, it opens no stage and tells of no failure", async () => {
  const { wiring, renderers } = makeWiring();
  const failing: SceneWiring = { ...wiring, load: () => Promise.reject(new Error("offline")) };

  draw(wiring).unmount();
  const { lost, unmount } = draw(failing);
  unmount();
  await settle(wiring);
  await settle(failing);

  expect(renderers).toHaveLength(0);
  expect(lost).toEqual([]);
});

test("a loader imports once however often it's asked", async () => {
  const importer = vi.fn(() => Promise.resolve("kit"));
  const load = makeLoader(importer);

  expect(await load()).toBe("kit");
  expect(await load()).toBe("kit");
  expect(importer).toHaveBeenCalledTimes(1);
});

test("the browser's 3D loads the real Three.js code and reads the page's CSS variables", async () => {
  document.documentElement.style.setProperty("--warn", " #b45309 ");

  expect(readCssToken("--warn")).toBe("#b45309");
  expect(browserThree.load).toBe(loadThreeKit);
  expect(typeof (await loadThreeKit()).openStage).toBe("function");
  document.documentElement.style.removeProperty("--warn");
});

test("double-clicking an item tells the host to select it", async () => {
  const { wiring, renderers } = makeWiring(new FakeMedia({ [REDUCED_MOTION_QUERY]: true }));
  const { picked } = draw(wiring, "8");
  await settle(wiring);

  renderers[0]?.domElement.dispatchEvent(
    new MouseEvent("dblclick", { clientX: 480, clientY: 270 }),
  );

  expect(picked).toEqual(["8"]);
});

test("a skyline of no timed tasks draws no labels, and no now plane", async () => {
  const { wiring, renderers } = makeWiring();
  const tasks: TaskState[] = [{ id: "7", status: "completed", task: { prompt: "old" } }];
  const empty = buildTrace(selectFlowTasks(tasks, "all", NOTHING_HELD), NOTHING_HELD, 0);

  draw(wiring, null, { tab: "trace", skyline: layoutTrace3d(empty), window: "session" });
  await settle(wiring);

  expect(renderers[0]?.renders).toBeGreaterThan(0);
  expect(document.querySelectorAll(".l3")).toHaveLength(0);
});

/** #7 reviewed, its merge pass filing #9, and #8 and #9 running, an agent working on #8. */
const ORBITAL_TASKS: TaskState[] = [
  { id: "7", status: "completed", task: { prompt: "token bucket" } },
  { id: "8", status: "running", task: { prompt: "wire limiter" } },
  {
    id: "20",
    status: "completed",
    queued_as: "review",
    origin: "merge-pass",
    reviewed: ["7"],
    task: { prompt: "Merge" },
    findings: [{ id: "F1", lens: "bugs", title: "Off by one", task: "9" }],
  },
  { id: "9", status: "running", task: { prompt: "off by one" } },
];

const ORBITAL_CONTEXT: FlowContext = { ...NOTHING_HELD, agentTasks: new Map([["agent-1", "8"]]) };

const ORBITAL_FLOW = selectFlowTasks(ORBITAL_TASKS, "all", ORBITAL_CONTEXT);

const ORBITAL = buildOrbital(ORBITAL_FLOW, ORBITAL_CONTEXT);

const ORRERY: Scene3d = {
  tab: "orbital",
  window: "session",
  orrery: layoutOrbital3d(ORBITAL, listOrbitalStrips(ORBITAL, ORBITAL_FLOW.index)),
};

/** The scales of the meshes in the scene `renderer` last rendered, along `x`. */
function listMeshScales(renderer: FakeRenderer | undefined): number[] {
  const scales: number[] = [];
  renderer?.scene?.traverse((each) => {
    if (each instanceof Mesh) {
      scales.push(each.scale.x);
    }
  });
  return scales;
}

test("an orrery's agent dots pulse on each frame, even once a pointer stops the turn", async () => {
  const { wiring, renderers, frames } = makeWiring();
  draw(wiring, null, ORRERY);
  await settle(wiring);
  renderers[0]?.domElement.dispatchEvent(new Event("pointerdown"));
  expect(frames.waiting.size).toBe(1);

  act(() => frames.run(700));

  expect(listMeshScales(renderers[0]).some((scale) => scale > 1)).toBe(true);
  expect(frames.waiting.size).toBe(1);
  expect(document.querySelector(".l3.core")?.textContent).toBe("Plan · 3 tasks");
});

test("under reduced motion nothing pulses, and a pulse stops as motion is reduced", async () => {
  const media = new FakeMedia({ [REDUCED_MOTION_QUERY]: true });
  const { wiring, renderers, frames } = makeWiring(media);
  draw(wiring, null, ORRERY);
  await settle(wiring);

  expect(frames.waiting.size).toBe(0);
  expect(listMeshScales(renderers[0]).every((scale) => scale === 1)).toBe(true);
  act(() => media.set(REDUCED_MOTION_QUERY, false));
  renderers[0]?.domElement.dispatchEvent(new Event("pointerdown"));
  act(() => frames.run(700));
  expect(listMeshScales(renderers[0]).some((scale) => scale > 1)).toBe(true);
  act(() => media.set(REDUCED_MOTION_QUERY, true));

  expect(frames.waiting.size).toBe(0);
  expect(listMeshScales(renderers[0]).every((scale) => scale === 1)).toBe(true);
});
