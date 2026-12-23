// @vitest-environment node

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
