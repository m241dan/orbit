import type { Camera, Scene } from "three";
import type { Frames } from "../../../link/frames";
import type { Media } from "../../../link/media";
import type { AreaSize } from "../../../view/flow/framing";
import type { Metro3d } from "../../../view/flow/metro3d";
import type { Orbital3d } from "../../../view/flow/orbital3d";
import type { Trace3d } from "../../../view/flow/trace3d";
import type { FlowWindow } from "../../../view/flow/window";

export interface SceneRenderer {
  readonly domElement: HTMLCanvasElement;
  setPixelRatio(ratio: number): void;
  setSize(width: number, height: number): void;
  render(scene: Scene, camera: Camera): void;
  dispose(): void;
}

export type RendererFactory = () => SceneRenderer;

export type Motion = "full" | "reduced";

export type Scene3d = (
  | { readonly tab: "orbital"; readonly orrery: Orbital3d }
  | { readonly tab: "metro"; readonly tunnel: Metro3d }
  | { readonly tab: "trace"; readonly skyline: Trace3d }
) & { readonly window: FlowWindow };

export interface StageHooks {
  readonly onPick: (id: string) => void;
  readonly onLost: () => void;
}

/** Without `makeRenderer`, a stage draws through Three.js's WebGL renderer. */
export interface StageWiring {
  readonly makeRenderer?: RendererFactory;
  readonly frames: Frames;
  readonly readToken: (name: string) => string;
}

export interface Stage {
  show(scene: Scene3d): void;
  /** Keeps the camera, and does nothing while nothing is shown. */
  recolour(): void;
  focus(id: string | null): void;
  /** Keeps the camera's target. */
  resize(size: AreaSize): void;
  setMotion(motion: Motion): void;
  /** Frees every listener, frame, element and Three.js resource the stage made. */
  dispose(): void;
}

export interface ThreeKit {
  openStage(host: HTMLElement, wiring: StageWiring, hooks: StageHooks, motion: Motion): Stage;
}

export interface ThreeWiring {
  readonly load: () => Promise<ThreeKit>;
  readonly stage: StageWiring;
}

export interface SceneWiring extends ThreeWiring {
  readonly media: Media;
}

export const REDUCED_MOTION_QUERY = "(prefers-reduced-motion: reduce)";
