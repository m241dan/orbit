/**
 * The Three.js code Flow's 3D loads on first use, in a chunk of its own: opening a stage that
 * draws each tab's scene.
 */

import { drawMetroScene } from "./metroScene";
import { drawOrbitalScene } from "./orbitalScene";
import type { Palette, SceneContent, StageAssets } from "./stage";
import { ThreeStage } from "./stage";
import { drawTraceScene } from "./traceScene";
import type { Motion, Scene3d, Stage, StageHooks, StageWiring, ThreeKit } from "./wiring";

/**
 * The content of `scene` in the colours of `palette`, with the stage's `assets`: Orbital's
 * orrery, Metro's tunnel, or Trace's skyline.
 */
function drawScene(scene: Scene3d, palette: Palette, assets: StageAssets): SceneContent {
  switch (scene.tab) {
    case "orbital":
      return drawOrbitalScene(scene.orrery, palette);
    case "metro":
      return drawMetroScene(scene.tunnel, palette, assets);
    case "trace":
      return drawTraceScene(scene.skyline, palette);
  }
}

/** A stage in `host`, built with `wiring`, telling `hooks`, moving as `motion` allows. */
function openStage(
  host: HTMLElement,
  wiring: StageWiring,
  hooks: StageHooks,
  motion: Motion,
): Stage {
  return new ThreeStage(host, wiring, hooks, { motion, build: drawScene });
}

/** The kit the loader hands Flow's 3D host. */
export const kit: ThreeKit = { openStage };
