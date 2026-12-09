/** Flow's 3D host: loading Three.js once, drawing, moving, picking and freeing what it made. */

import { act, render, screen } from "@testing-library/react";
import { FakeMedia } from "../../../testing/fakes";
import { makeFakeThree } from "../../../testing/three";
import { buildMetro } from "../../../view/flow/metro";
import { layoutMetro3d } from "../../../view/flow/metro3d";
import { buildTrace } from "../../../view/flow/trace";
import { layoutTrace3d } from "../../../view/flow/trace3d";
import { browserThree, readCssToken } from "./browser";
import { FlowScene } from "./FlowScene";
import { loadThreeKit, makeLoader } from "./load";
import { REDUCED_MOTION_QUERY, type Scene3d, type SceneWiring } from "./wiring";

const SCENE: Scene3d = {
  tab: "metro",
  tunnel: layoutMetro3d(
    buildMetro(
      [
        { id: "7", status: "completed", task: { prompt: "token bucket" } },
        { id: "8", status: "running", task: { prompt: "wire limiter" } },
      ],
      "all",
      { waitingToMerge: [], mergeHolds: [], heldAgents: [], agentTasks: new Map() },
    ),
  ),
};

/** Flow's 3D faked, its media as `media` says. */
function makeWiring(media = new FakeMedia()) {
  const fake = makeFakeThree();
  const wiring: SceneWiring = { ...fake.three, media };
  return { ...fake, wiring };
}

/** Settle `wiring`'s loading of Three.js and the stage opening. */
async function settle(wiring: SceneWiring): Promise<void> {
  await act(async () => {
    await wiring.load().catch(() => {});
  });
}

/** The host drawing `scene` through `wiring`, `chosen` marked, picks and losses recorded. */
function draw(wiring: SceneWiring, chosen: string | null = null, scene: Scene3d = SCENE) {
  const picked: string[] = [];
  const lost: number[] = [];
  const props = {
    scene,
    label: "Metro in 3D",
    wiring,
    onPick: (id: string) => picked.push(id),
    onLost: () => lost.push(1),
  };
  const view = render(<FlowScene {...props} chosen={chosen} />);
  return {
    ...view,
    picked,
    lost,
    choose: (id: string | null) => view.rerender(<FlowScene {...props} chosen={id} />),
  };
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
  const context = { waitingToMerge: [], mergeHolds: [], heldAgents: [], agentTasks: new Map() };
  const empty = buildTrace(
    [{ id: "7", status: "completed", task: { prompt: "old" } }],
    "all",
    context,
    0,
  );

  draw(wiring, null, { tab: "trace", skyline: layoutTrace3d(empty) });
  await settle(wiring);

  expect(renderers[0]?.renders).toBeGreaterThan(0);
  expect(document.querySelectorAll(".l3")).toHaveLength(0);
});
