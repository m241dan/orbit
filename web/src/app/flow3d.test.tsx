/** Flow in 3D in the app: the switch and `v`, the choice kept, WebGL missing and lost. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import type { WebGLSupport } from "../link/webgl";
import type { TaskState } from "../protocol";
import { FLOW_3D_KEY } from "../state/flow";
import { FakePreferences, fakeDeps } from "../testing/fakes";
import { WORKSPACE_ROLES } from "../testing/tabs";
import { listMeshColours, makeFakeThree } from "../testing/three";
import { App } from "./App";
import { startLink } from "./connect";

let seq = 0;

const TASKS: TaskState[] = [
  { id: "7", status: "completed", task: { prompt: "token bucket" } },
  { id: "8", status: "running", task: { prompt: "wire limiter" } },
];

/**
 * The app viewing s1 on w1, keeping `preferences`, the browser with `webgl`, 3D faked, its colours
 * read through `readToken`.
 */
function viewing(
  preferences = new FakePreferences(),
  webgl: WebGLSupport = "available",
  readToken?: (name: string) => string,
) {
  const fakes = fakeDeps();
  const fake = makeFakeThree(readToken);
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
  return { ...fake, preferences, receive };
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

/** Every colour as the page's `data-theme` selects it: one for dark, another for the rest. */
function readThemedToken(): string {
  return document.documentElement.dataset.theme === "dark" ? "#112233" : "#445566";
}

test("changing the theme redraws Metro in 3D in the colours the new theme selects", async () => {
  const preferences = new FakePreferences({ [FLOW_3D_KEY]: "3d", "orbit.theme": "light" });
  const { three, renderers } = viewing(preferences, "available", readThemedToken);
  press("v", true);
  await settle(three.load);
  expect(listMeshColours(renderers[0])).toContain("445566");

  act(() => {
    fireEvent.click(
      within(screen.getByRole("navigation", { name: "Workspaces and sessions" })).getByRole(
        "button",
        { name: /^Theme/ },
      ),
    );
  });

  expect(listMeshColours(renderers[0])).toContain("112233");
  expect(listMeshColours(renderers[0])).not.toContain("445566");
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

test("Orbital stays drawn in 2D while 3D is chosen", async () => {
  const { three } = viewing(new FakePreferences({ [FLOW_3D_KEY]: "3d" }));
  press("v", true);
  await settle(three.load);

  press("1");

  expect(findScene()).toBeNull();
  expect(screen.getByRole("img", { name: "Orbital" })).not.toBeNull();
});

/** #7 without times, and #8 running since the epoch, on the path while it waits to merge. */
const TIMED: TaskState[] = [
  TASKS[0] as TaskState,
  {
    id: "8",
    status: "running",
    task: { prompt: "wire limiter" },
    started_at: "1970-01-01T00:00:00Z",
    usage: { input_tokens: 600_000 },
  },
];

/** The app on Trace in 3D over `tasks`, merges held on #8 if `held`, Three.js loaded. */
async function openTrace3d(held: boolean, tasks: TaskState[] = TIMED) {
  const view = viewing(new FakePreferences({ [FLOW_3D_KEY]: "3d" }));
  view.receive({ type: "snapshot", session: { id: "s1", name: "today" }, tasks });
  if (held) {
    view.receive({
      type: "session_state_changed",
      session: "s1",
      active: true,
      state: "idle",
      viewers: 1,
      merge_holds: [{ set: "stress", commit: "1a2b3c4d5e", reason: "stress failed" }],
      waiting_to_merge: ["8"],
    });
  }
  press("v", true);
  press("3");
  await settle(view.three.load);
  return { ...view, scene: screen.getByRole("figure", { name: "Trace in 3D" }) };
}

test("Trace in 3D draws its skyline with where the tokens went and the untimed note", async () => {
  const { scene, renderers } = await openTrace3d(false);

  expect(scene.querySelector("canvas")).toBe(renderers[0]?.domElement);
  expect(scene.textContent).toContain("Where the tokens went");
  expect(scene.textContent).toContain("Height is tokens, length is wall time.");
  expect(scene.textContent).toContain("code 100%");
  expect(scene.textContent).toContain("1 earlier task has no times and isn't shown.");
  expect(scene.querySelector('[data-task="8"]')?.textContent).toBe("#8");
  expect(scene.textContent).not.toContain("merges held");
});

test("under a hold, Trace in 3D marks the waiting task merges held", async () => {
  const { scene } = await openTrace3d(true, TIMED.slice(1));

  expect(scene.textContent).toContain("merges held");
  expect(scene.textContent).not.toContain("no times");
});

test("double-clicking a block in Trace's skyline selects its task", async () => {
  const { scene, renderers } = await openTrace3d(false);
  expect(scene.querySelector('[data-task="8"]')?.classList.contains("sel")).toBe(false);

  act(() => {
    renderers[0]?.domElement.dispatchEvent(
      new MouseEvent("dblclick", { clientX: 480, clientY: 270 }),
    );
  });

  expect(scene.querySelector('[data-task="8"]')?.classList.contains("sel")).toBe(true);
});
