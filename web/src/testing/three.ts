import { fireEvent } from "@testing-library/react";
import { type Camera, Mesh, type MeshStandardMaterial, type Scene, Vector3 } from "three";
import type { Timer } from "../link/clock";
import type { Frames } from "../link/frames";
import { makeLoader } from "../ui/flow/three/load";
import type { SceneRenderer, ThreeKit, ThreeWiring } from "../ui/flow/three/wiring";
import { readViewAngle, type ViewAngle } from "../view/flow/framing";

export class FakeRenderer implements SceneRenderer {
  readonly domElement = document.createElement("canvas");
  readonly sizes: { width: number; height: number }[] = [];
  renders = 0;
  scene: Scene | null = null;
  camera: Camera | null = null;
  disposed = false;

  constructor() {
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

export function listMeshColours(renderer: FakeRenderer | undefined): string[] {
  const meshes: Mesh[] = [];
  renderer?.scene?.traverse((each) => {
    if (each instanceof Mesh) {
      meshes.push(each);
    }
  });
  return meshes.map((mesh) => (mesh.material as MeshStandardMaterial).color.getHexString());
}

export function readCameraPosition(renderer: FakeRenderer | undefined): Vector3 {
  return findCamera(renderer).position.clone();
}

export function readCameraAngle(renderer: FakeRenderer | undefined): ViewAngle {
  const looking = findCamera(renderer).getWorldDirection(new Vector3());
  return readViewAngle([-looking.x, -looking.y, -looking.z]);
}

function findCamera(renderer: FakeRenderer | undefined): Camera {
  const camera = renderer?.camera;
  if (camera === null || camera === undefined) {
    throw new Error("Nothing was rendered.");
  }
  return camera;
}

export function turnByDrag(renderer: FakeRenderer | undefined): void {
  const canvas = renderer?.domElement as HTMLCanvasElement;
  const pointer = { pointerId: 1, pointerType: "mouse", button: 0 };
  fireEvent.pointerDown(canvas, { ...pointer, clientX: 100, clientY: 100 });
  fireEvent.pointerMove(canvas, { ...pointer, clientX: 300, clientY: 160 });
  fireEvent.pointerUp(canvas, { ...pointer, clientX: 300, clientY: 160 });
}

export class FakeFrames implements Frames {
  readonly waiting = new Map<number, (time: number) => void>();
  #made = 0;

  next(call: (time: number) => void): Timer {
    this.#made += 1;
    const id = this.#made;
    this.waiting.set(id, call);
    return { cancel: () => this.waiting.delete(id) };
  }

  run(time: number): void {
    const calls = [...this.waiting.values()];
    this.waiting.clear();
    for (const call of calls) {
      call(time);
    }
  }
}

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
