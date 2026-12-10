/** Hand-written fakes of Flow's 3D: a renderer recording what it's told, and frames run by hand. */

import { fireEvent } from "@testing-library/react";
import { type Camera, Mesh, type MeshStandardMaterial, type Scene, Vector3 } from "three";
import type { Timer } from "../link/clock";
import type { Frames } from "../link/frames";
import { makeLoader } from "../ui/flow/three/load";
import type { SceneRenderer, ThreeKit, ThreeWiring } from "../ui/flow/three/wiring";
import { readViewAngle, type ViewAngle } from "../view/flow/framing";

/**
 * A renderer drawing nothing, counting its renders and keeping its sizes and the scene and camera
 * it last rendered, its canvas a real one.
 */
export class FakeRenderer implements SceneRenderer {
  readonly domElement = document.createElement("canvas");
  readonly sizes: { width: number; height: number }[] = [];
  renders = 0;
  scene: Scene | null = null;
  camera: Camera | null = null;
  disposed = false;

  constructor() {
    // jsdom's elements capture no pointers, which Three.js's controls ask of the canvas.
    this.domElement.setPointerCapture = () => {};
    this.domElement.releasePointerCapture = () => {};
  }

  setPixelRatio(): void {}

  setSize(width: number, height: number): void {
    this.sizes.push({ width, height });
  }

  render(scene: Scene, camera: Camera): void {
    this.renders += 1;
    this.scene = scene;
    this.camera = camera;
  }

  dispose(): void {
    this.disposed = true;
  }
}

/** The colours of the meshes in the scene `renderer`, if any, last rendered, as hex. */
export function listMeshColours(renderer: FakeRenderer | undefined): string[] {
  const meshes: Mesh[] = [];
  renderer?.scene?.traverse((each) => {
    if (each instanceof Mesh) {
      meshes.push(each);
    }
  });
  return meshes.map((mesh) => (mesh.material as MeshStandardMaterial).color.getHexString());
}

/** Where the camera `renderer` last drew with stood. */
export function readCameraPosition(renderer: FakeRenderer | undefined): Vector3 {
  return findCamera(renderer).position.clone();
}

/** The angle the camera `renderer` last drew with views its target from. */
export function readCameraAngle(renderer: FakeRenderer | undefined): ViewAngle {
  const looking = findCamera(renderer).getWorldDirection(new Vector3());
  return readViewAngle([-looking.x, -looking.y, -looking.z]);
}

/** The camera `renderer` last drew with; an error while it drew nothing. */
function findCamera(renderer: FakeRenderer | undefined): Camera {
  const camera = renderer?.camera;
  if (camera === null || camera === undefined) {
    throw new Error("Nothing was rendered.");
  }
  return camera;
}

/** Turn the camera of `renderer` by dragging the mouse across its canvas. */
export function turnByDrag(renderer: FakeRenderer | undefined): void {
  const canvas = renderer?.domElement as HTMLCanvasElement;
  const pointer = { pointerId: 1, pointerType: "mouse", button: 0 };
  fireEvent.pointerDown(canvas, { ...pointer, clientX: 100, clientY: 100 });
  fireEvent.pointerMove(canvas, { ...pointer, clientX: 300, clientY: 160 });
  fireEvent.pointerUp(canvas, { ...pointer, clientX: 300, clientY: 160 });
}

/** Animation frames the test runs by hand, each at the time it says. */
export class FakeFrames implements Frames {
  readonly waiting = new Map<number, (time: number) => void>();
  #made = 0;

  next(call: (time: number) => void): Timer {
    this.#made += 1;
    const id = this.#made;
    this.waiting.set(id, call);
    return { cancel: () => this.waiting.delete(id) };
  }

  /** Run the frames waiting now at `time`. */
  run(time: number): void {
    const calls = [...this.waiting.values()];
    this.waiting.clear();
    for (const call of calls) {
      call(time);
    }
  }
}

/**
 * Flow's 3D over the real Three.js code, imported through a loader counting its imports in
 * `imports`, drawing through `renderers`, made one per stage, on `frames`, each colour read
 * through `readToken`, every colour grey when it's left out.
 */
export function makeFakeThree(readToken: (name: string) => string = () => ""): {
  three: ThreeWiring;
  renderers: FakeRenderer[];
  frames: FakeFrames;
  imports: { count: number };
} {
  const renderers: FakeRenderer[] = [];
  const frames = new FakeFrames();
  const imports = { count: 0 };
  const load = makeLoader<ThreeKit>(() => {
    imports.count += 1;
    return import("../ui/flow/three/kit").then((module) => module.kit);
  });
  const makeRenderer = () => {
    const renderer = new FakeRenderer();
    renderers.push(renderer);
    return renderer;
  };
  return {
    three: { load, stage: { makeRenderer, frames, readToken } },
    renderers,
    frames,
    imports,
  };
}
