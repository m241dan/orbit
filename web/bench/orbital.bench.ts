// @vitest-environment node
/**
 * Orbital's layout search on each task event, as `OrbitalDrawing` does it: `layOrbitalArea` over
 * the spokes of sessions of 15, 60 and 150 unlanded tasks, half running and half queued, each
 * keeping a spoke of its own, in an area of 1200×800 with the legend's box beside it. The spokes
 * come from Orbital's drawing of the session, as `drawFlow` builds it.
 */

import type { TaskState } from "../src/protocol";
import { NO_FLOW } from "../src/state/flow";
import { drawFlow } from "../src/state/flow-view";
import { findLegendBox, type LabelledSpoke, layOrbitalArea } from "../src/view/flow/orbital";

const NOW = Date.parse("2026-12-01T09:00:00Z");
const SIZE = { width: 1200, height: 800 };
const LEGEND = findLegendBox(SIZE.height);
const COUNTS: readonly number[] = [15, 60, 150];

/** The `index`th unlanded task: running on even indices, queued on odd ones. */
function makeTask(index: number): TaskState {
  const status = index % 2 === 0 ? "running" : "pending";
  return { id: `t${index}`, status, task: { prompt: `Change ${index}` } };
}

/** The spokes Orbital draws of a session of `count` unlanded tasks. */
function listSpokes(count: number): readonly LabelledSpoke[] {
  const tasks = Array.from({ length: count }, (_, index) => makeTask(index));
  const source = {
    tasks,
    flow: { ...NO_FLOW, view: "flow", tab: "orbital" } as const,
    waitingToMerge: [],
    mergeHolds: [],
    held: [],
    agents: [],
  };
  const drawing = drawFlow(source, NOW);
  if (drawing.tab !== "orbital") {
    throw new Error("Orbital's tab drew another tab");
  }
  return drawing.orbital.spokes;
}

// Vitest runs these only under `vitest bench`, in its own project, one benchmark at a time.
describe(`layOrbitalArea in an area of ${SIZE.width}×${SIZE.height}`, () => {
  for (const count of COUNTS) {
    test(`over the spokes of ${count} unlanded tasks`, async ({ bench }) => {
      const spokes = listSpokes(count);
      await bench(`lay ${count} unlanded tasks' spokes`, () => {
        layOrbitalArea(SIZE, spokes, LEGEND);
      }).run();
    });
  }
});
