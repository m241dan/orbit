// @vitest-environment node
/**
 * Fitting the camera to a 3D scene, as `ThreeStage.show` does on every build, tab change and
 * skyline growth of more than a tenth: `fitScene` over a skyline-like outline of 5,000 points,
 * the corners of 625 blocks laid along time in rows, with no cards over it, and with a card
 * covering part of the band beside it, which makes the fit look for how much of it to keep clear.
 */

import {
  type CardArea,
  FRAME_MARGIN,
  type FrameView,
  fitScene,
  listCorners,
  VIEW_ANGLES,
} from "../src/view/flow/framing";
import type { Point3 } from "../src/view/flow/space3d";

const BLOCKS = 625;
const ROWS = 25;

/** The corners of `BLOCKS` blocks, `ROWS` to a step along time, of heights varying by row and step. */
function makeOutline(): readonly Point3[] {
  return Array.from({ length: BLOCKS }, (_, at) => {
    const [step, row] = [Math.floor(at / ROWS), at % ROWS];
    const height = 1 + ((step * 7 + row * 3) % 11);
    return listCorners({
      min: [step * 2, 0, row * 1.5],
      max: [step * 2 + 1.6, height, row * 1.5 + 1],
    });
  }).flat();
}

/** A view of 16:9, viewing the skyline's way, with `cards` over it. */
function makeView(cards: readonly CardArea[]): FrameView {
  return {
    aspect: 16 / 9,
    fov: 40,
    angle: VIEW_ANGLES.trace,
    margin: { x: FRAME_MARGIN, y: FRAME_MARGIN },
    cards,
  };
}

const OUTLINE = makeOutline();

// Vitest runs these only under `vitest bench`, in its own project, one benchmark at a time.
describe(`fitScene over a skyline outline of ${OUTLINE.length} points`, () => {
  test("with no cards", async ({ bench }) => {
    await bench("fit with no cards", () => {
      fitScene(OUTLINE, makeView([]));
    }).run();
  });

  test("with a card covering part of the band", async ({ bench }) => {
    await bench("fit clear of a card", () => {
      fitScene(OUTLINE, makeView([{ corner: "top-right", width: 0.3, height: 0.4 }]));
    }).run();
  });
});
