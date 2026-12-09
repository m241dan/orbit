/** Flow's 3D wired to the browser: Three.js loaded on first use, its frames and the page's CSS. */

import { browserFrames } from "../../../link/frames";
import { loadThreeKit } from "./load";
import type { ThreeWiring } from "./wiring";

/** The value of the CSS variable `name` on the page's root, as the theme shown has it. */
export function readCssToken(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

/** Flow's 3D in the browser. */
export const browserThree: ThreeWiring = {
  load: loadThreeKit,
  stage: { frames: browserFrames, readToken: readCssToken },
};
