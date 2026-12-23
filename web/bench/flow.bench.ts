// @vitest-environment node

import type { TaskState } from "../src/protocol";
import { type Flow, NO_FLOW } from "../src/state/flow";
import { drawFlow, type FlowSource, isFlowMoving, listLandedCard } from "../src/state/flow-view";
import { type FlowContext, type FlowTab, selectFlowTasks } from "../src/view/flow/filters";
import { buildMetro } from "../src/view/flow/metro";
import { layoutMetro3d } from "../src/view/flow/metro3d";
import { makeReviewedSession } from "./reviewedSession";

const T0 = Date.parse("2026-12-01T09:00:00Z");
const NOW = T0 + 1_800 * 60_000;
const TICK = 5_000;

function stampTimes(task: TaskState, index: number): TaskState {
  if (task.status === "pending") {
    return task;
  }
  const started_at = new Date(T0 + index * 60_000).toISOString();
  const ended_at = new Date(T0 + (index + 1) * 60_000).toISOString();
  return { ...task, started_at, ended_at };
}

const tasks = makeReviewedSession().map(stampTimes);

function readSource(flow: Flow): FlowSource {
  return { tasks: [...tasks], flow, waitingToMerge: [], mergeHolds: [], held: [], agents: [] };
}

function showTab(tab: FlowTab): Flow {
  return { ...NO_FLOW, view: "flow", tab };
}

const TABS: readonly FlowTab[] = ["orbital", "metro", "trace"];

const TICKED: readonly (readonly [string, Flow])[] = [
  ["orbital", showTab("orbital")],
  ["metro 2d", { ...showTab("metro"), dimension: "2d" }],
  ["metro 3d", { ...showTab("metro"), dimension: "3d" }],
  ["trace", showTab("trace")],
];

describe(`Flow on a task event in a session of ${tasks.length} tasks`, () => {
  for (const tab of TABS) {
    test(`drawing ${tab}`, async ({ bench }) => {
      await bench(`draw ${tab}`, () => {
        drawFlow(readSource(showTab(tab)), NOW);
      }).run();
    });
  }

  test("Trace's moving state and its drawing", async ({ bench }) => {
    await bench("trace moving and drawn", () => {
      isFlowMoving(drawFlow(readSource(showTab("trace")), NOW), "session", "2d");
    }).run();
  });

  test("Orbital's drawing and its open Landed card", async ({ bench }) => {
    const flow: Flow = { ...showTab("orbital"), fold: "open" };
    await bench("orbital and landed card", () => {
      const source = readSource(flow);
      drawFlow(source, NOW);
      listLandedCard(source);
    }).run();
  });

  test("Metro's time tunnel", async ({ bench }) => {
    const context: FlowContext = {
      waitingToMerge: [],
      mergeHolds: [],
      heldAgents: [],
      agentTasks: new Map(),
    };
    const metro = buildMetro(selectFlowTasks(tasks, "all", context), context);
    await bench("layout metro 3d", () => {
      layoutMetro3d(metro);
    }).run();
  });
});

describe(`Flow on Live's tick in a session of ${tasks.length} tasks`, () => {
  for (const [name, flow] of TICKED) {
    test(`redrawing ${name} five seconds on`, async ({ bench }) => {
      const source = readSource({ ...flow, window: "live" });
      const alternatingTickTimes = [NOW, NOW + TICK];
      const ticks = { count: 0 };
      drawFlow(source, NOW);
      await bench(`tick ${name}`, () => {
        ticks.count += 1;
        drawFlow(source, alternatingTickTimes[ticks.count % 2] ?? NOW);
      }).run();
    });
  }
});
