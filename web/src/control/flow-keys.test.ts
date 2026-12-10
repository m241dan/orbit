/** The Flow view's controller, apart from the app. */

import { type AppEvent, type AppState, INITIAL_STATE } from "../state/app";
import { FLOW_3D_KEY, FLOW_WINDOW_KEY, NO_FLOW } from "../state/flow";
import { NOWHERE } from "../state/place";
import { FakePreferences } from "../testing/fakes";
import { FlowControl, SWITCH_VIEW_KEY } from "./flow-keys";

/** A controller recording what it dispatches, keeping its preferences in `preferences`. */
function control(preferences = new FakePreferences()): {
  flow: FlowControl;
  events: AppEvent[];
} {
  const events: AppEvent[] = [];
  return {
    flow: new FlowControl({ dispatch: (event) => events.push(event), preferences }),
    events,
  };
}

const VIEWING: AppState = {
  ...INITIAL_STATE,
  place: { ...NOWHERE, workspace: "w1", session: "s1" },
};

const IN_FLOW: AppState = { ...VIEWING, selected: "flow", flow: { ...NO_FLOW, view: "flow" } };

/** The keys `flow` binds in `state`. */
function keysIn(flow: FlowControl, state: AppState): string[] {
  return flow.keys(state).map(({ key }) => key);
}

/** Run the binding of `key` that `flow` binds in `state`. */
function press(flow: FlowControl, state: AppState, key: string): void {
  flow
    .keys(state)
    .find((binding) => binding.key === key)
    ?.run();
}

test("showing the conversation, only alt+v is bound, switching to Flow, not while typing", () => {
  const { flow, events } = control();

  expect(keysIn(flow, VIEWING)).toEqual([SWITCH_VIEW_KEY]);
  expect(flow.keys(VIEWING)[0]?.whileTyping).toBeUndefined();
  press(flow, VIEWING, "alt+v");

  expect(events).toEqual([{ kind: "centreShown", view: "flow" }]);
});

test("showing Flow with another window selected, only alt+v is bound", () => {
  const { flow } = control();

  expect(keysIn(flow, { ...IN_FLOW, selected: "tasks" })).toEqual([SWITCH_VIEW_KEY]);
});

test("with Flow selected, 1, 2 and 3 pick its tabs, j/k step, enter shows, alt+v switches back", () => {
  const { flow, events } = control();

  expect(keysIn(flow, IN_FLOW)).toEqual(["1", "2", "3", "j", "k", "enter", "alt+v"]);
  for (const key of ["3", "1", "2", "j", "k", "enter", "alt+v"]) {
    press(flow, IN_FLOW, key);
  }

  expect(events).toEqual([
    { kind: "flowTabShown", tab: "trace" },
    { kind: "flowTabShown", tab: "orbital" },
    { kind: "flowTabShown", tab: "metro" },
    { kind: "flowMoved", by: 1 },
    { kind: "flowMoved", by: -1 },
    { kind: "flowEntered" },
    { kind: "centreShown", view: "conversation" },
  ]);
});

test("the tool row's clicks pick the tab, the filter, a task and Flow itself", () => {
  const { flow, events } = control();

  flow.pickTab("trace");
  flow.filter("attention");
  flow.selectTask("8");
  flow.selectWindow();
  flow.show("conversation");

  expect(events).toEqual([
    { kind: "flowTabShown", tab: "trace" },
    { kind: "flowFiltered", filter: "attention" },
    { kind: "flowSelected", id: "8" },
    { kind: "windowSelected", window: "flow" },
    { kind: "centreShown", view: "conversation" },
  ]);
});

const WITH_WEBGL: AppState = { ...IN_FLOW, flow: { ...IN_FLOW.flow, webgl: "available" } };

test("with WebGL, v is bound before alt+v, switching to 3D and keeping the choice", () => {
  const preferences = new FakePreferences();
  const { flow, events } = control(preferences);

  expect(keysIn(flow, WITH_WEBGL)).toEqual(["1", "2", "3", "j", "k", "enter", "v", "alt+v"]);
  press(flow, WITH_WEBGL, "v");

  expect(events).toEqual([{ kind: "flowDimensionChosen", dimension: "3d" }]);
  expect(preferences.read(FLOW_3D_KEY)).toBe("3d");
});

test("in 3D, v switches back to 2D, keeping that choice", () => {
  const preferences = new FakePreferences({ [FLOW_3D_KEY]: "3d" });
  const { flow, events } = control(preferences);
  const in3d: AppState = { ...WITH_WEBGL, flow: { ...WITH_WEBGL.flow, dimension: "3d" } };

  press(flow, in3d, "v");

  expect(events).toEqual([{ kind: "flowDimensionChosen", dimension: "2d" }]);
  expect(preferences.read(FLOW_3D_KEY)).toBe("2d");
});

test("WebGL lost draws Flow in 2D, leaving the choice kept", () => {
  const preferences = new FakePreferences({ [FLOW_3D_KEY]: "3d" });
  const { flow, events } = control(preferences);

  flow.loseWebgl();

  expect(events).toEqual([{ kind: "flowWebglLost" }]);
  expect(preferences.read(FLOW_3D_KEY)).toBe("3d");
});

test("choosing Session keeps the choice and shows it, with no key bound for it", () => {
  const preferences = new FakePreferences();
  const { flow, events } = control(preferences);

  flow.chooseWindow("session");

  expect(events).toEqual([{ kind: "flowWindowChosen", window: "session" }]);
  expect(preferences.read(FLOW_WINDOW_KEY)).toBe("session");
  expect(keysIn(flow, WITH_WEBGL)).toEqual(["1", "2", "3", "j", "k", "enter", "v", "alt+v"]);
});
