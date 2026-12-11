// @vitest-environment node
/**
 * Flow's work on each task event, as `FlowBox` and the sidebar in `src/app/App.tsx` do it: over a
 * session of 200 reviewed tasks, each with its six lens tasks, a merge pass and a fix filed for a
 * finding, so 1,800 tasks, every one but the fixes timed. Each run hands Flow a fresh copy of the
 * tasks, as a task event does, so nothing built for the last one is reused: `drawFlow` on each
 * tab, Trace's moving state with its drawing, Orbital's drawing with its Landed card open, and
 * `layoutMetro3d` over Metro's map. Beside them, Live's quiet tick, as `useClockedDrawing` in
 * `src/ui/ticking.ts` redraws every `TRACE_TICK_MS`: the same source drawn again five seconds on,
 * on each tab, Metro in 2D and 3D.
 */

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

/** The `index`th `task`, started and ended a minute apart from the one before, unless queued. */
function stampTimes(task: TaskState, index: number): TaskState {
  if (task.status === "pending") {
    return task;
  }
  const started_at = new Date(T0 + index * 60_000).toISOString();
  const ended_at = new Date(T0 + (index + 1) * 60_000).toISOString();
  return { ...task, started_at, ended_at };
}

const tasks = makeReviewedSession().map(stampTimes);

/** Flow's source of a fresh copy of the session's tasks, on `flow`. */
function readSource(flow: Flow): FlowSource {
  return { tasks: [...tasks], flow, waitingToMerge: [], mergeHolds: [], held: [], agents: [] };
}

/** Flow shown on `tab`. */
function showTab(tab: FlowTab): Flow {
  return { ...NO_FLOW, view: "flow", tab };
}

const TABS: readonly FlowTab[] = ["orbital", "metro", "trace"];

/** Each tab Live's tick redraws, by name, with Metro in both its dimensions. */
const TICKED: readonly (readonly [string, Flow])[] = [
  ["orbital", showTab("orbital")],
  ["metro 2d", { ...showTab("metro"), dimension: "2d" }],
  ["metro 3d", { ...showTab("metro"), dimension: "3d" }],
  ["trace", showTab("trace")],
];

// Vitest runs these only under `vitest bench`, in its own project, one benchmark at a time.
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
      // One source throughout, drawn at each run five seconds from the last, so every run is a
      // tick: `rememberTimed`'s same-source path at a new time, never `keepFlowTasks`'s rebuild.
      const source = readSource({ ...flow, window: "live" });
      const times = [NOW, NOW + TICK];
      const ticks = { count: 0 };
      drawFlow(source, NOW);
      await bench(`tick ${name}`, () => {
        ticks.count += 1;
        drawFlow(source, times[ticks.count % 2] ?? NOW);
      }).run();
    });
  }
});
