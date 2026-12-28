// @vitest-environment node

import type { TaskState } from "../src/protocol";
import { NO_FLOW } from "../src/state/flow";
import { drawFlow } from "../src/state/flow-view";
import {
  findLegendBox,
  type LabelledSpoke,
  layOrbitalArea,
  ORBITAL_RINGS,
} from "../src/view/flow/orbital";
import { makeScenarios } from "./scenarios";

const NOW = Date.parse("2026-12-01T09:00:00Z");
const SIZE = { width: 1200, height: 800 };
const LEGEND = findLegendBox(SIZE.height, ORBITAL_RINGS.length);
const COUNTS: readonly number[] = [15, 60, 150];

function makeTask(index: number): TaskState {
  const status = index % 2 === 0 ? "running" : "pending";
  return { id: `t${index}`, status, task: { prompt: `Change ${index}` } };
}

function listSpokes(count: number): readonly LabelledSpoke[] {
  const tasks = Array.from({ length: count }, (_, index) => makeTask(index));
  const source = {
    tasks,
    flow: { ...NO_FLOW, view: "flow", tab: "orbital" } as const,
    waitingToMerge: [],
    mergeHolds: [],
    held: [],
    scenarios: makeScenarios(tasks.map((task) => task.id)),
    agents: [],
  };
  const drawing = drawFlow(source, NOW);
  if (drawing.tab !== "orbital") {
    throw new Error("Orbital's tab drew another tab");
  }
  return drawing.orbital.spokes;
}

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
