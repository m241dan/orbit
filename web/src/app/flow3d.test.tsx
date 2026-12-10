/** Flow in 3D in the app: the switch and `v`, the choice kept, WebGL missing and lost. */

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import type { WebGLSupport } from "../link/webgl";
import type { TaskState } from "../protocol";
import { FLOW_3D_KEY, FLOW_WINDOW_KEY, type FlowWindow } from "../state/flow";
import { type FakeClock, FakePreferences, fakeDeps } from "../testing/fakes";
import { WORKSPACE_ROLES } from "../testing/tabs";
import {
  type FakeRenderer,
  listMeshColours,
  makeFakeThree,
  readCameraAngle,
  readCameraPosition,
  turnByDrag,
} from "../testing/three";
import { type Tab3d, VIEW_ANGLES } from "../view/flow/framing";
import { MAX_METRO_LINES } from "../view/flow/metro";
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
  return { ...fake, preferences, receive, clock: fakes.clock };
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

test("past Metro's limit its tunnel draws only the latest lines, with the note on those left out", async () => {
  const many: TaskState[] = Array.from({ length: MAX_METRO_LINES + 5 }, (_, n) => ({
    id: `${n + 1}`,
    status: "running",
    task: { prompt: `Task ${n + 1}` },
  }));
  const view = viewing(new FakePreferences({ [FLOW_3D_KEY]: "3d" }));
  view.receive({ type: "snapshot", session: { id: "s1", name: "today" }, tasks: many });

  press("v", true);
  await settle(view.three.load);

  const scene = findScene() as HTMLElement;
  expect(scene.querySelectorAll(".l3[data-task]")).toHaveLength(MAX_METRO_LINES);
  expect(scene.querySelector('.l3[data-task="5"]')).toBeNull();
  expect(scene.querySelector('.l3[data-task="6"]')).not.toBeNull();
  expect(scene.querySelector(".flow-note")?.textContent).toBe(
    `5 earlier tasks aren't shown; Metro keeps the latest ${MAX_METRO_LINES}.`,
  );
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

/** #7 reviewed by its fit and security lenses, the security one blocking, and #8 running. */
const REVIEWED: TaskState[] = [
  TASKS[0] as TaskState,
  TASKS[1] as TaskState,
  {
    id: "20",
    status: "completed",
    queued_as: "review",
    reviewed: ["7"],
    task: { prompt: "Review", role: "fit-reviewer" },
  },
  {
    id: "21",
    status: "completed",
    queued_as: "review",
    reviewed: ["7"],
    task: { prompt: "Review", role: "security-reviewer" },
    findings: [{ id: "F1", lens: "security", title: "Leak", blocking: true, outcome: "filed" }],
  },
];

/** The app on Orbital in 3D over `tasks`, Three.js loaded. */
async function openOrbital3d(tasks: TaskState[] = REVIEWED) {
  const view = viewing(new FakePreferences({ [FLOW_3D_KEY]: "3d" }));
  view.receive({ type: "snapshot", session: { id: "s1", name: "today" }, tasks });
  press("v", true);
  press("1");
  await settle(view.three.load);
  return { ...view, scene: screen.getByRole("figure", { name: "Orbital in 3D" }) };
}

test("Orbital in 3D draws its orrery, the core's label, a spoke label and the legend", async () => {
  const { scene, renderers } = await openOrbital3d();

  expect(scene.querySelector("canvas")).toBe(renderers[0]?.domElement);
  expect(scene.querySelector(".l3.core")?.textContent).toBe("Plan · 2 tasks");
  expect(scene.querySelector('[data-task="7"]')?.textContent).toBe("#7 token bucket");
  expect([...scene.querySelectorAll(".flow-states li")].map((item) => item.textContent)).toEqual([
    "running, pulsing",
    "landed",
    "failed a gate",
    "held by a finding",
  ]);
  expect(screen.queryByRole("img", { name: "Orbital" })).toBeNull();
});

test("selecting #7 in Orbital's 3D shows its card with its state and its strip", async () => {
  const { scene } = await openOrbital3d();
  expect(screen.queryByRole("complementary", { name: "#7 token bucket" })).toBeNull();

  press("j");

  const card = within(scene).getByRole("complementary", { name: "#7 token bucket" });
  expect(card.textContent).toContain("held");
  expect(card.textContent).toContain("Lens tower, bottom to top");
  expect(within(card).getByRole("img", { name: "Fit: clean" })).not.toBeNull();
  expect(within(card).getByRole("img", { name: "Security: blocking" })).not.toBeNull();
  press("j");
  const next = within(scene).getByRole("complementary", { name: "#8 wire limiter" });
  expect(next.textContent).toContain("running");
  expect(next.textContent).not.toContain("Lens tower");
});

test("enter on Orbital's landed spoke in 3D opens the Landed card", async () => {
  const tasks: TaskState[] = Array.from({ length: 18 }, (_, at) => ({
    id: String(at + 1),
    status: at < 10 ? "completed" : "running",
    task: { prompt: `Task ${at + 1}` },
  }));
  const { scene } = await openOrbital3d(tasks);
  expect(scene.querySelector('[data-task="landed"]')?.textContent).toBe("10 landed");

  press("j");
  fireEvent.keyDown(document.body, { key: "Enter" });

  const card = screen.getByRole("region", { name: "Landed" });
  expect(within(card).getAllByRole("button")).toHaveLength(10);
  expect(within(scene).queryByRole("complementary", { name: /landed/ })).toBeNull();
});

/**
 * #7 without times, and #8 running since an hour before the epoch, so its block spans Live's whole
 * window, on the path while it waits to merge.
 */
const TIMED: TaskState[] = [
  TASKS[0] as TaskState,
  {
    id: "8",
    status: "running",
    task: { prompt: "wire limiter" },
    started_at: "1969-12-31T23:00:00Z",
    usage: { input_tokens: 600_000 },
  },
];

/** The app on Trace in 3D over `tasks` in `window`, merges held on #8 if `held`, Three.js loaded. */
async function openTrace3d(held: boolean, tasks: TaskState[] = TIMED, window: FlowWindow = "live") {
  const view = viewing(new FakePreferences({ [FLOW_3D_KEY]: "3d", [FLOW_WINDOW_KEY]: window }));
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
  const landing = { ...(TIMED[1] as TaskState), status: "completed" as const };
  const { scene } = await openTrace3d(true, [landing]);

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

/** The app on Metro in 3D over the timed tasks in `window`, Three.js loaded. */
async function openMetro3d(window: FlowWindow) {
  const view = viewing(new FakePreferences({ [FLOW_3D_KEY]: "3d", [FLOW_WINDOW_KEY]: window }));
  view.receive({ type: "snapshot", session: { id: "s1", name: "today" }, tasks: TIMED });
  press("v", true);
  await settle(view.three.load);
  return view;
}

/** Run Flow's clock on a minute, its ticks redrawing the scene as they fall due. */
function runOn(clock: FakeClock): void {
  act(() => clock.advance(60_000));
}

test("in Session, Metro's 3D camera stays put as the clock runs on", async () => {
  const { renderers, clock } = await openMetro3d("session");
  const before = readCameraPosition(renderers[0]);
  const renders = renderers[0]?.renders ?? 0;

  runOn(clock);

  expect(renderers[0]?.renders).toBeGreaterThan(renders);
  expect(readCameraPosition(renderers[0]).equals(before)).toBe(true);
});

/**
 * #9 running since ten minutes past the epoch, inside Live's window, on few tokens: a lane more
 * moves Trace's `now` plane back half a lane, too little to fit the skyline again on its own.
 */
const LATER: TaskState = {
  id: "9",
  status: "running",
  task: { prompt: "count tokens" },
  started_at: "1970-01-01T00:10:00Z",
  usage: { input_tokens: 1_000 },
};

/** Show #9 starting beside the timed tasks, on Trace in 3D in `window`, Three.js loaded. */
async function startLater(window: FlowWindow) {
  const view = await openTrace3d(false, TIMED, window);
  const before = readCameraPosition(view.renderers[0]);
  const renders = view.renderers[0]?.renders ?? 0;
  view.receive({
    type: "snapshot",
    session: { id: "s1", name: "today" },
    tasks: [...TIMED, LATER],
  });
  expect(view.renderers[0]?.renders).toBeGreaterThan(renders);
  return { before, after: readCameraPosition(view.renderers[0]) };
}

test("in Live, Trace's 3D camera follows its now plane as a lane joins", async () => {
  const { before, after } = await startLater("live");

  expect(after.equals(before)).toBe(false);
});

test("in Session, Trace's 3D camera stays put as a lane joins", async () => {
  const { before, after } = await startLater("session");

  expect(after.equals(before)).toBe(true);
});

/**
 * Turn the camera of `renderer`, on `tab`, by a drag from its own angle, then switch the window
 * to Live.
 */
function turnThenGoLive(renderer: FakeRenderer | undefined, tab: Tab3d): void {
  act(() => turnByDrag(renderer));
  expect(readCameraAngle(renderer).azimuth).not.toBeCloseTo(VIEW_ANGLES[tab].azimuth, 0);
  fireEvent.click(
    within(screen.getByRole("group", { name: "Window" })).getByRole("button", { name: "Live" }),
  );
}

test("switching to Live after turning Metro's 3D camera in Session fits it again", async () => {
  const { renderers } = await openMetro3d("session");

  turnThenGoLive(renderers[0], "metro");

  expect(readCameraAngle(renderers[0])).toEqual({
    azimuth: expect.closeTo(VIEW_ANGLES.metro.azimuth),
    elevation: expect.closeTo(VIEW_ANGLES.metro.elevation),
  });
});

test("switching to Live after turning Trace's 3D camera in Session fits it again", async () => {
  const view = await openTrace3d(false, TIMED, "session");

  turnThenGoLive(view.renderers[0], "trace");

  expect(readCameraAngle(view.renderers[0])).toEqual({
    azimuth: expect.closeTo(VIEW_ANGLES.trace.azimuth),
    elevation: expect.closeTo(VIEW_ANGLES.trace.elevation),
  });
});
