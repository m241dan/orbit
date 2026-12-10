/**
 * What Flow's 3D host and the Three.js code it loads share: types only, so importing them loads
 * none of Three.js, which stays in its own chunk until a tab is first drawn in 3D.
 */

import type { Camera, Scene } from "three";
import type { Frames } from "../../../link/frames";
import type { Media } from "../../../link/media";
import type { AreaSize } from "../../../view/flow/framing";
import type { Metro3d } from "../../../view/flow/metro3d";
import type { Orbital3d } from "../../../view/flow/orbital3d";
import type { Trace3d } from "../../../view/flow/trace3d";
import type { FlowWindow } from "../../../view/flow/window";

/** What the scene draws through: Three.js's WebGL renderer, or a test's fake recording renders. */
export interface SceneRenderer {
  readonly domElement: HTMLCanvasElement;
  setPixelRatio(ratio: number): void;
  setSize(width: number, height: number): void;
  render(scene: Scene, camera: Camera): void;
  dispose(): void;
}

/** Makes the renderer a scene draws through. */
export type RendererFactory = () => SceneRenderer;

/** Whether the scene may move: `full`, or `reduced`, as `prefers-reduced-motion` asks. */
export type Motion = "full" | "reduced";

/**
 * What a scene draws: Orbital's orrery, Metro's tunnel, or Trace's skyline, and the `window` it
 * was built in, Live's camera following now on Metro and Trace.
 */
export type Scene3d = (
  | { readonly tab: "orbital"; readonly orrery: Orbital3d }
  | { readonly tab: "metro"; readonly tunnel: Metro3d }
  | { readonly tab: "trace"; readonly skyline: Trace3d }
) & { readonly window: FlowWindow };

/** What the scene tells its host: an item double-clicked, `onPick`, or WebGL lost, `onLost`. */
export interface StageHooks {
  readonly onPick: (id: string) => void;
  readonly onLost: () => void;
}

/**
 * What a stage is built with: the renderer `makeRenderer` makes, Three.js's WebGL renderer when
 * left out, the animation `frames` it moves on, and `readToken`, reading a CSS variable's value.
 */
export interface StageWiring {
  readonly makeRenderer?: RendererFactory;
  readonly frames: Frames;
  readonly readToken: (name: string) => string;
}

/** A scene drawn in a host element, as the host tells it to change. */
export interface Stage {
  /** Draw `scene`, in place of what it drew. */
  show(scene: Scene3d): void;
  /** Draw what it shows again, in the colours read now, keeping the camera; nothing if nothing. */
  recolour(): void;
  /** Mark the item `id`, if any, and fly the camera to it. */
  focus(id: string | null): void;
  /** Draw at `size`, keeping the camera's target. */
  resize(size: AreaSize): void;
  /** Move as `motion` allows. */
  setMotion(motion: Motion): void;
  /** Stop, and free everything it made. */
  dispose(): void;
}

/** The Three.js code, loaded on first use: opening a stage in a host element. */
export interface ThreeKit {
  openStage(host: HTMLElement, wiring: StageWiring, hooks: StageHooks, motion: Motion): Stage;
}

/**
 * What Flow's 3D needs from the page: loading the Three.js code, `load`, and what each stage is
 * built with, `stage`.
 */
export interface ThreeWiring {
  readonly load: () => Promise<ThreeKit>;
  readonly stage: StageWiring;
}

/** What Flow's 3D host is wired with: the Three.js code and, through `media`, reduced motion. */
export interface SceneWiring extends ThreeWiring {
  readonly media: Media;
}

/** The media query matching while the user asks for reduced motion. */
export const REDUCED_MOTION_QUERY = "(prefers-reduced-motion: reduce)";
