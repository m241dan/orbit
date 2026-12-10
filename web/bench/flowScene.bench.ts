/**
 * Flow's 3D stage on a task event, as `FlowScene` shows Metro's tunnel through it: over the
 * session of 1,800 tasks in `reviewedSession.ts`, Metro capped at its latest lines, showing a
 * tunnel with one line changed, which keeps every other line's objects, against recolouring it,
 * which draws every part afresh, as every show did before the stage kept its parts by key. It runs
 * in jsdom, unlike the other benchmarks, as the stage pins its labels to the page.
 */

import type { TaskState } from "../src/protocol";
import { FakeFrames, FakeRenderer } from "../src/testing/three";
import { kit } from "../src/ui/flow/three/kit";
import type { Scene3d } from "../src/ui/flow/three/wiring";
import { type FlowContext, selectFlowTasks } from "../src/view/flow/filters";
import { buildMetro } from "../src/view/flow/metro";
import { layoutMetro3d } from "../src/view/flow/metro3d";
import { makeReviewedSession } from "./reviewedSession";

const CONTEXT: FlowContext = {
  waitingToMerge: [],
  mergeHolds: [],
  heldAgents: [],
  agentTasks: new Map(),
};

const tasks = makeReviewedSession();

/** Where the session's last task, a fix drawn on the tunnel, sits. */
const LAST = tasks.length - 1;

/** Metro's tunnel of the session with its last task at `status`. */
function layTunnel(status: NonNullable<TaskState["status"]>): Scene3d {
  const changed = tasks.map((task, at) => (at === LAST ? { ...task, status } : task));
  const metro = buildMetro(selectFlowTasks(changed, "all", CONTEXT), CONTEXT);
  return { tab: "metro", tunnel: layoutMetro3d(metro), window: "session" };
}

const SCENES: readonly Scene3d[] = [layTunnel("running"), layTunnel("verifying")];

/** A stage in a host on the page, under reduced motion, showing the first scene. */
function openStage() {
  const host = document.body.appendChild(document.createElement("figure"));
  const wiring = {
    makeRenderer: () => new FakeRenderer(),
    frames: new FakeFrames(),
    readToken: () => "#336699",
  };
  const stage = kit.openStage(host, wiring, { onPick: () => {}, onLost: () => {} }, "reduced");
  stage.show(SCENES[0] as Scene3d);
  return stage;
}

// Vitest runs these only under `vitest bench`, in its own project, one benchmark at a time.
describe(`Metro's 3D stage on a task event in a session of ${tasks.length} tasks`, () => {
  test("showing a tunnel with one line changed", async ({ bench }) => {
    const stage = openStage();
    let shown = 0;
    await bench("show one line changed", () => {
      shown = 1 - shown;
      stage.show(SCENES[shown] as Scene3d);
    }).run();
    stage.dispose();
  });

  test("recolouring the tunnel, drawing every part afresh", async ({ bench }) => {
    const stage = openStage();
    await bench("recolour every part", () => {
      stage.recolour();
    }).run();
    stage.dispose();
  });
});
