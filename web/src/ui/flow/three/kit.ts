import { drawMetroScene } from "./metroScene";
import { drawOrbitalScene } from "./orbitalScene";
import type { Palette, SceneContent, StageAssets } from "./stage";
import { ThreeStage } from "./stage";
import { drawTraceScene } from "./traceScene";
import type { Motion, Scene3d, Stage, StageHooks, StageWiring, ThreeKit } from "./wiring";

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

function openStage(
  host: HTMLElement,
  wiring: StageWiring,
  hooks: StageHooks,
  motion: Motion,
): Stage {
  return new ThreeStage(host, wiring, hooks, { motion, build: drawScene });
}

export const kit: ThreeKit = { openStage };
