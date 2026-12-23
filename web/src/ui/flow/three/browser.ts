import { browserFrames } from "../../../link/frames";
import { loadThreeKit } from "./load";
import type { ThreeWiring } from "./wiring";

export function readCssToken(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

export const browserThree: ThreeWiring = {
  load: loadThreeKit,
  stage: { frames: browserFrames, readToken: readCssToken },
};
