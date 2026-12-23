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

const LAST = tasks.length - 1;

function layTunnel(status: NonNullable<TaskState["status"]>): Scene3d {
  const changed = tasks.map((task, at) => (at === LAST ? { ...task, status } : task));
  const metro = buildMetro(selectFlowTasks(changed, "all", CONTEXT), CONTEXT);
  return { tab: "metro", tunnel: layoutMetro3d(metro), window: "session" };
}

const SCENES: readonly Scene3d[] = [layTunnel("running"), layTunnel("verifying")];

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
