/** Flow in 3D in the app: the switch and `v`, the choice kept, WebGL missing and lost. */

import { act, fireEvent, render, screen } from "@testing-library/react";
import type { WebGLSupport } from "../link/webgl";
import type { TaskState } from "../protocol";
import { FLOW_3D_KEY } from "../state/flow";
import { FakePreferences, fakeDeps } from "../testing/fakes";
import { WORKSPACE_ROLES } from "../testing/tabs";
import { makeFakeThree } from "../testing/three";
import { App } from "./App";
import { startLink } from "./connect";

let seq = 0;

const TASKS: TaskState[] = [
  { id: "7", status: "completed", task: { prompt: "token bucket" } },
  { id: "8", status: "running", task: { prompt: "wire limiter" } },
];

/** The app viewing s1 on w1, keeping `preferences`, the browser with `webgl`, 3D faked. */
function viewing(preferences = new FakePreferences(), webgl: WebGLSupport = "available") {
  const fakes = fakeDeps();
  const fake = makeFakeThree();
  const start = () =>
    startLink({ url: "wss://cp/", version: "1.2" }, "ws://localhost/ws", fakes.deps, () => "h1");
  render(
    <App
      startLink={start}
      clock={fakes.clock}
      newId={() => "c1"}
      preferences={preferences}
      webgl={webgl}
      three={fake.three}
    />,
  );
  const receive = (payload: object, session: string | null = "s1") => {
    seq += 1;
    act(() => fakes.sockets.last.receive({ seq, session, workspace: session && "w1", payload }));
  };
  act(() => fakes.sockets.last.open());
  receive({ type: "welcome", command_id: "h1", server_version: "1.2" }, null);
  receive(
    {
      type: "catalog",
      agents: [],
      lanes: [],
      triggers: [],
      workspaces: [
        {
          id: "w1",
          label: "mine",
          sessions: [{ id: "s1", name: "today", active: true }],
          agents: WORKSPACE_ROLES,
        },
      ],
    },
    null,
  );
  fireEvent.keyDown(document.body, { key: "Enter" });
  fireEvent.keyDown(document.body, { key: "Enter" });
  receive({ type: "snapshot", session: { id: "s1", name: "today" }, tasks: TASKS });
  return { ...fake, preferences };
}

/** Press `key` on the page, `alt` held if `alt`. */
function press(key: string, alt = false): void {
  fireEvent.keyDown(document.body, { key, code: `Key${key.toUpperCase()}`, altKey: alt });
}

/** Settle the loading of Three.js through `load` and the stage opening. */
async function settle(load: () => Promise<unknown>): Promise<void> {
  await act(async () => {
    await load();
  });
}

/** Metro's tunnel in 3D, if it shows. */
function findScene(): HTMLElement | null {
  return screen.queryByRole("figure", { name: "Metro in 3D" });
}

/** The tool row's button `name`. */
function findSwitch(name: "2D" | "3D"): HTMLButtonElement {
  return screen.getByRole("button", { name }) as HTMLButtonElement;
}

test("v toggles Metro to 3D and back, keeping each choice, the canvas drawn once loaded", async () => {
  const { three, renderers, imports, preferences } = viewing();
  press("v", true);

  press("v");
  await settle(three.load);

  expect(findScene()?.querySelector("canvas")).toBe(renderers[0]?.domElement);
  expect(findSwitch("3D").getAttribute("aria-pressed")).toBe("true");
  expect(findSwitch("3D").title).toBe("3D (v)");
  expect(preferences.read(FLOW_3D_KEY)).toBe("3d");
  press("v");
  expect(findScene()).toBeNull();
  expect(renderers[0]?.disposed).toBe(true);
  expect(preferences.read(FLOW_3D_KEY)).toBe("2d");
  press("v");
  await settle(three.load);
  expect(imports.count).toBe(1);
});

test("the switch's buttons pick 2D and 3D", async () => {
  const { three } = viewing();
  press("v", true);

  fireEvent.click(findSwitch("3D"));
  await settle(three.load);
  expect(findScene()).not.toBeNull();
  fireEvent.click(findSwitch("2D"));

  expect(findScene()).toBeNull();
});

test("reloading with 3d kept opens Metro in 3D, with its legend and a #7 label", async () => {
  const { three } = viewing(new FakePreferences({ [FLOW_3D_KEY]: "3d" }));

  press("v", true);
  await settle(three.load);

  const scene = findScene() as HTMLElement;
  expect(scene.textContent).toContain("Time runs left to right");
  expect(scene.querySelector('[data-task="7"]')?.textContent).toBe("#7 token bucket");
});

test("without WebGL, 3D is disabled saying why, v changes nothing and a kept 3d shows 2D", () => {
  const preferences = new FakePreferences({ [FLOW_3D_KEY]: "3d" });
  viewing(preferences, "missing");
  press("v", true);

  press("v");

  expect(findSwitch("3D").disabled).toBe(true);
  expect(findSwitch("3D").title).toBe("3D needs WebGL");
  expect(findSwitch("2D").getAttribute("aria-pressed")).toBe("true");
  expect(findScene()).toBeNull();
  expect(screen.getByRole("img", { name: "Metro" })).not.toBeNull();
  expect(preferences.read(FLOW_3D_KEY)).toBe("3d");
});

test("WebGL lost shows 2D and a toast, the choice still kept as 3d", async () => {
  const { three, renderers, preferences } = viewing();
  press("v", true);
  press("v");
  await settle(three.load);

  act(() => {
    renderers[0]?.domElement.dispatchEvent(new Event("webglcontextlost", { cancelable: true }));
  });

  expect(findScene()).toBeNull();
  expect(screen.getByRole("img", { name: "Metro" })).not.toBeNull();
  expect(
    screen.getByRole("button", { name: "3D stopped: the browser lost WebGL." }),
  ).not.toBeNull();
  expect(preferences.read(FLOW_3D_KEY)).toBe("3d");
});

test("Orbital and Trace stay drawn in 2D while 3D is chosen", async () => {
  const { three } = viewing(new FakePreferences({ [FLOW_3D_KEY]: "3d" }));
  press("v", true);
  await settle(three.load);

  press("1");

  expect(findScene()).toBeNull();
  expect(screen.getByRole("img", { name: "Orbital" })).not.toBeNull();
});
